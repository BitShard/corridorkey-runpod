"""Install the worker's Python packages separately from the base CUDA stack."""
import hashlib
import importlib.metadata
import os
from pathlib import Path
import pkgutil
import subprocess
import sys
import venv


def environment():
    if sys.platform != "linux" or not ((3, 11) <= sys.version_info[:2] <= (3, 12)):
        raise RuntimeError("Use the supplied Linux PyTorch image for inference. Planning works on Python 3.11+.")
    for package, expected in [("torch", "2.9.1"), ("torchvision", "0.24.1")]:
        if importlib.metadata.version(package).split("+")[0] != expected:
            raise RuntimeError(f"Expected {package} {expected} in the base image")
    req = pkgutil.get_data("ckpod", "requirements.txt")
    dest = Path("/opt/ckpod/env-" + hashlib.sha256(req).hexdigest()[:12])
    exe = dest / "bin/python"
    if not (dest / ".installed").exists():
        print("Installing the CorridorKey Python environment on the Pod disk...", flush=True)
        venv.EnvBuilder(system_site_packages=True, with_pip=True).create(dest)
        (dest / "requirements.txt").write_bytes(req)
        subprocess.run([str(exe), "-I", "-m", "pip", "install", "--disable-pip-version-check",
                        "--no-cache-dir", "--retries", "4", "--timeout", "90",
                        "-r", str(dest / "requirements.txt")], check=True, cwd=dest)
        subprocess.run([str(exe), "-I", "-c",
                        "import cv2, torch, torchvision, transformers, utils3d, timm, imageio_ffmpeg;"
                        "print('FFmpeg', imageio_ffmpeg.get_ffmpeg_version())"], check=True, cwd=dest)
        (dest / ".installed").touch()
    return exe


def enter_environment():
    exe = environment()
    if Path(sys.prefix) != exe.parent.parent:
        os.execv(exe, [str(exe), "-I", "-u", *sys.argv])
