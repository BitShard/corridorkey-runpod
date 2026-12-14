"""Discover shots without passing companion files to the plate reader."""
from dataclasses import dataclass
from functools import lru_cache
import hashlib
import json
from pathlib import Path
import re

from . import ENGINE, VERSION, WEIGHTS
from .config import FILE, overlay, read, validate

IMAGES = {".exr", ".png", ".jpg", ".jpeg"}
VIDEOS = {".mov", ".mp4", ".m4v", ".mkv", ".avi", ".webm", ".mxf", ".mpg", ".mpeg", ".mts", ".m2ts", ".wmv"}
HINT = re.compile(r"^(?:(.*?)[._ -]?(?:alpha[ _-]?hint|frame[ _-]?hint)|(.+?)[._ -](?:alpha|matte|mask|hint)|(?:alpha|matte|mask|hint))$", re.I)


def companion(name):
    """None means source. An empty string denotes a generic companion."""
    match = HINT.fullmatch(name)
    return (match[1] or match[2] or "").casefold() if match else None


def visible(directory):
    if directory.is_symlink():
        raise ValueError(f"Refusing symlinked folder {directory}")
    if not directory.exists():
        return []
    return sorted((p for p in directory.iterdir() if not p.name.startswith(".")
                   and not p.is_symlink() and (p.is_dir() or p.is_file())), key=lambda p: p.name)


def images(entries, plate=True):
    return tuple(p for p in entries if p.suffix.lower() in IMAGES and p.is_file()
                 and (not plate or companion(p.stem) is None))


@dataclass(frozen=True)
class Asset:
    path: Path
    frames: tuple = ()

    def digest(self, root):
        h = hashlib.sha256(self.path.relative_to(root).as_posix().encode())
        for p in self.frames or (self.path,):
            st = p.stat()
            h.update(json.dumps([p.name, st.st_size, st.st_mtime_ns]).encode())
        return h.hexdigest()

    def verify(self, root, previous, plate):
        if self.frames and images(visible(self.path), plate) != self.frames:
            raise ValueError(f"Frame list changed: {self.path}")
        if self.digest(root) != previous:
            raise ValueError(f"Asset changed during processing: {self.path}")


@dataclass
class Job:
    source: Asset
    hint: Asset | None
    mode: str
    config: dict
    name: str
    target: Path
    fingerprint: str
    signature: tuple
    ready: bool


def choose_hint(src, peers, mirrors, single, listing):
    stem = (src.path.name if src.frames else src.path.stem).casefold()
    candidates = []
    for remote, entries in ((False, peers), (True, mirrors)):
        for p in entries:
            directory = p.is_dir()
            ext = p.suffix.lower() if not directory else ""
            if not directory and ext not in VIDEOS | IMAGES:
                continue
            label = p.name if directory else p.stem
            match = companion(label)
            named = match == stem or (remote and label.casefold() == stem)
            if directory and not src.frames and (named or match == ""):
                # AlphaHint/shot.mp4 can identify a specific plate even in a
                # multi-shot folder. Never apply another shot's video by guess.
                videos = [v for v in listing(p) if v.is_file() and v.suffix.lower() in VIDEOS
                          and v.stem.casefold() == stem]
                if videos:
                    candidates.extend(((0, 0), v) for v in videos)
                    continue
            if not named and not (single and match == ""):
                continue
            # Prefer temporal guidance, then a shot-specific name.
            rank = (0 if ext in VIDEOS else 1 if directory else 2, 0 if named else 1)
            candidates.append((rank, p))
    if not candidates:
        return None
    rank = min(x[0] for x in candidates)
    best = {p for r, p in candidates if r == rank}
    if len(best) > 1:
        raise ValueError("Ambiguous mattes: " + ", ".join(map(str, sorted(best))))
    p = best.pop()
    if p.is_dir():
        frames = images(listing(p), plate=False)
        if not frames:
            raise ValueError(f"Expected matte frames or a video matching {src.path.name} in {p}")
        return Asset(p, frames)
    return Asset(p)


def discover(root, cfg):
    worker = cfg["worker"]
    inbox = root / worker["input_dir"]
    mirrors = root / worker["hints_dir"]
    out = root / worker["output_dir"]
    jobs, errors = [], []
    listing = lru_cache(maxsize=128)(visible)

    def visit(directory, inherited, siblings=(), sibling_count=0):
        rel = directory.relative_to(inbox)
        try:
            entries = listing(directory)
            local = validate(overlay(inherited, read(directory / FILE), folder=True), root)
            subdirs = [p for p in entries if p.is_dir() and companion(p.name) is None]
            movies = [p for p in entries if p.suffix.lower() in VIDEOS and p.is_file()
                      and companion(p.stem) is None]
            frames = images(entries)
        except (OSError, ValueError) as e:
            errors.append(f"{rel}: {e}")
            return
        sources = [Asset(p) for p in movies]
        if frames:
            sources.append(Asset(directory, frames))
        for src in sources:
            path = src.path
            is_seq = bool(src.frames)
            label = (rel / ("@frames" if is_seq else path.name)).as_posix()
            try:
                h = local["hints"]
                hint = None
                if h["enabled"]:
                    if is_seq:
                        # The shot's own AlphaHint/ and its sibling <shot>_AlphaHint/
                        # are both allowed. A plain sibling AlphaHint/ binds only
                        # to a single source directory, e.g. Input/ + AlphaHint/.
                        peer = [p for p in siblings if sibling_count == 1 or
                                companion(p.name if p.is_dir() else p.stem) != ""]
                        if len(sources) == 1:
                            peer += [p for p in entries if companion(p.name if p.is_dir() else p.stem) == ""]
                        other = listing(mirrors / rel.parent) if directory != inbox else []
                        hint = choose_hint(src, peer, other, True, listing)
                    else:
                        hint = choose_hint(src, entries, listing(mirrors / rel), len(sources) == 1, listing)
                if hint:
                    mode = "full" if hint.frames or hint.path.suffix.lower() in VIDEOS else "first"
                else:
                    mode = h["missing"] if h["enabled"] else "native"
                ready_file = (path / ".ready" if is_seq else path.with_name(path.name + ".ready"))
                ready = not worker["require_ready"] or ready_file.is_file()
                if mode == "require" and ready:
                    raise ValueError("Missing required matte")
                key = local["key"]
                if (mode != "native" and key["num_frames"] > 0 and key["start_mode"] != "begin"):
                    raise ValueError("Use start_mode = 'begin' with hints to preserve frame alignment")
                sig = (src.digest(root), hint.digest(root) if hint else None)
                identity = [VERSION, ENGINE, WEIGHTS, sig, mode, local["key"], local["video"],
                            local["hints"], local["animation"], worker["revision"]]
                fp = hashlib.sha256(json.dumps(identity, sort_keys=True).encode()).hexdigest()[:20]
                jobs.append(Job(src, hint, mode, local, label, out / label, fp, sig, ready))
            except (OSError, ValueError) as e:
                errors.append(f"{label}: {e}")
        for child in subdirs:
            visit(child, local, entries, len(subdirs) + len(sources))

    visit(inbox, cfg)
    return jobs, errors
