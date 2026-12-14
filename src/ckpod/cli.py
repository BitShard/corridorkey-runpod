"""Command line entry point, including a dependency-free dry run."""
import argparse
import json
import logging
import os
from pathlib import Path
import signal
import sys
import tempfile

from . import VERSION, assets, setup
from .config import load
from .discovery import discover
from .engine import Engine
from .worker import Worker, lock


def main():
    ap = argparse.ArgumentParser(prog="corridorkey", description="CorridorKey 2.0 | Runpod volume worker")
    ap.add_argument("command", choices=("run", "plan", "settings", "prefetch"), nargs="?", default="run")
    ap.add_argument("--root", type=Path, default=Path(os.environ.get("CK_ROOT", "/workspace")))
    ap.add_argument("--once", action="store_true", help="Process one snapshot and exit, even in watch mode")
    ap.add_argument("--version", action="version", version=VERSION)
    args = ap.parse_args()
    logging.basicConfig(format="%(asctime)s %(levelname)s %(message)s", level=logging.INFO)
    root = args.root.resolve()
    try:
        if not root.is_dir():
            raise ValueError(f"Volume folder does not exist: {root}")
        cfg = load(root)
        if args.command == "settings":
            print(json.dumps(cfg, indent=2))
            return 0
        if args.command == "plan":
            if not (root / cfg["worker"]["input_dir"]).is_dir():
                raise ValueError("Missing input folder. Verify CK_ROOT and worker.input_dir.")
            jobs, errors = discover(root, cfg)
            for job in jobs:
                hint = str(job.hint.path.relative_to(root)) if job.hint else "-"
                print(f"{job.name} | {job.mode} | {hint} | {job.fingerprint} | "
                      f"{'eligible' if job.ready else 'waiting for marker'}")
            for err in errors:
                print(err, file=sys.stderr)
            print(f"{len(jobs)} jobs, {len(errors)} errors")
            return int(bool(errors))
        setup.enter_environment()
        if args.command == "prefetch":
            with lock(root), tempfile.TemporaryDirectory() as code:
                assets.prepare(root / cfg["worker"]["cache_dir"], Path(code))
            return 0
        def stop(signum, frame):
            raise SystemExit(128 + signum)
        signal.signal(signal.SIGTERM, stop)
        signal.signal(signal.SIGINT, stop)
        return Worker(root, Engine()).run(args.once)
    except Exception:
        logging.exception("Worker stopped")
        return 2
