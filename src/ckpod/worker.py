"""One writer per volume. Publish only completed versions and retain previous runs."""
import contextlib
import datetime as dt
import errno
import json
import logging
from pathlib import Path
import shutil
import tempfile
import time
import uuid

from . import ENGINE, VERSION, WEIGHTS
from .config import load
from .discovery import discover


def now():
    return dt.datetime.now(dt.timezone.utc).isoformat(timespec="seconds")


def save(path, data):
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(f".{path.name}-{uuid.uuid4().hex}.tmp")
    try:
        tmp.write_text(json.dumps(data, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
        tmp.replace(path)
    finally:
        tmp.unlink(missing_ok=True)


def read_json(path):
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
        return data if isinstance(data, dict) else {}
    except (OSError, ValueError):
        return {}


@contextlib.contextmanager
def lock(root):
    import fcntl
    with open(root / ".corridorkey.lock", "a+b") as handle:
        try:
            fcntl.flock(handle, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError as e:
            raise RuntimeError("Another worker owns this volume") from e
        except OSError as e:
            if e.errno not in (errno.ENOTSUP, errno.ENOSYS, errno.ENOLCK):
                raise
            logging.warning("Storage lacks file locking. Use one worker on this volume.")
        yield


def completed(job):
    dest = job.target / job.fingerprint
    info = read_json(dest / "complete.json")
    files = info.get("files")
    if info.get("fingerprint") != job.fingerprint or not isinstance(files, dict) or not files:
        return False
    try:
        return all((dest / name).stat().st_size == size and size > 0 for name, size in files.items())
    except OSError:
        return False


def point_to(job):
    p = job.target / "latest.json"
    if read_json(p).get("version") != job.fingerprint:
        save(p, dict(version=job.fingerprint, manifest=job.fingerprint + "/complete.json",
                     source=job.name, selected_at=now()))


def process(root, job, engine):
    start = time.monotonic()
    if job.target.resolve() != job.target:
        raise ValueError(f"Refusing symlinked output: {job.target}")
    job.target.mkdir(exist_ok=True, parents=True)
    final = job.target / job.fingerprint
    stage = Path(tempfile.mkdtemp(prefix=".render-", dir=job.target))
    try:
        cache = root / job.config["worker"]["cache_dir"]
        with tempfile.TemporaryDirectory(prefix="ck-shot-") as tmp:
            details = engine.render(job, stage, Path(tmp), cache)
        job.source.verify(root, job.signature[0], True)
        if job.hint:
            job.hint.verify(root, job.signature[1], False)
        files = {p.relative_to(stage).as_posix(): p.stat().st_size for p in stage.rglob("*") if p.is_file()}
        if not files or any(size <= 0 for size in files.values()):
            raise ValueError("No output or empty file")
        save(stage / "complete.json", dict(
            worker=VERSION, engine=ENGINE, weights=WEIGHTS, fingerprint=job.fingerprint,
            source=job.source.path.relative_to(root).as_posix(),
            hint=job.hint.path.relative_to(root).as_posix() if job.hint else None,
            guidance=job.mode, finished=now(), seconds=round(time.monotonic() - start, 2),
            settings=job.config, runtime=details, files=files))
        if final.exists():
            # Keep damaged/incomplete output for inspection, including any user files.
            final.rename(job.target / f".incomplete-{job.fingerprint}-{uuid.uuid4().hex[:8]}")
        stage.rename(final)
        point_to(job)
    finally:
        if stage.exists():
            shutil.rmtree(stage)


class Worker:
    def __init__(self, root, engine):
        self.root = root
        self.engine = engine
        self.seen = {}
        self.failed = {}
        self.verified = set()
        self.last_message = None

    def scan(self, cfg, once=False):
        worker = cfg["worker"]
        inbox = self.root / worker["input_dir"]
        out = self.root / worker["output_dir"]
        if not inbox.exists() and once:
            raise FileNotFoundError(f"Missing input folder: {inbox}. Check your volume mount.")
        inbox.mkdir(parents=True, exist_ok=True)
        jobs, errors = discover(self.root, cfg)
        counts = dict(found=len(jobs), rendered=0, skipped=0, waiting=0, failed=0)
        status = out / "status.json"

        def report(state, current=None):
            save(status, dict(state=state, updated=now(), current=current, **counts, errors=errors))

        if errors:
            logging.error("Discovery errors: %s", " | ".join(errors))
        active = set()
        for job in jobs:
            key = (job.target, job.fingerprint)
            active.add(key)
            if not job.ready:
                self.seen.pop(key, None)
                counts["waiting"] += 1
                continue
            if key in self.failed:
                counts["failed"] += 1
                errors.append(self.failed[key])
                continue
            try:
                if job.target.resolve() != job.target:
                    raise ValueError(f"Refusing symlinked output: {job.target}")
                if key in self.verified:
                    if (job.target / job.fingerprint / "complete.json").is_file():
                        counts["skipped"] += 1
                        continue
                    self.verified.discard(key)
                if completed(job):
                    point_to(job)
                    self.verified.add(key)
                    counts["skipped"] += 1
                    continue
                first = self.seen.setdefault(key, time.monotonic())
                if not once and time.monotonic() - first < worker["settle_seconds"]:
                    counts["waiting"] += 1
                    continue
                report("rendering", job.name)
                logging.info("Rendering %s | guidance=%s | %s", job.name, job.mode, job.fingerprint)
                process(self.root, job, self.engine)
                counts["rendered"] += 1
                self.verified.add(key)
                logging.info("Completed %s", job.target / job.fingerprint)
            except Exception as exc:
                logging.exception("Failed %s", job.name)
                self.engine.reset()
                counts["failed"] += 1
                self.failed[key] = f"{job.name}: {exc}"
                errors.append(self.failed[key])
        self.seen = {k: t for k, t in self.seen.items() if k in active}
        self.failed = {k: e for k, e in self.failed.items() if k in active}
        self.verified.intersection_update(active)
        state = "error" if errors else "waiting" if counts["waiting"] else "complete" if once else "idle"
        report(state)
        message = f"{state} | {counts} | {len(errors)} errors"
        if message != self.last_message:
            logging.info(message)
            self.last_message = message
        return 1 if errors else 3 if counts["waiting"] else 0

    def run(self, force_once=False):
        cfg = load(self.root)
        with lock(self.root):
            while True:
                once = force_once or cfg["worker"]["mode"] == "once"
                result = self.scan(cfg, once)
                if once:
                    return result
                while True:
                    time.sleep(cfg["worker"]["poll_seconds"])
                    try:
                        cfg = load(self.root)
                        break
                    except (ValueError, OSError) as e:
                        logging.error("Paused until settings are valid: %s", e)
