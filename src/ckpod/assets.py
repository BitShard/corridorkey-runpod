"""Download the pinned engine privately at runtime. No upstream source in the image."""
import base64
import hashlib
import io
import json
import os
from pathlib import Path
import pkgutil
import subprocess
import sys
import tarfile
import time
import urllib.request

from . import ENGINE, WEIGHTS

ARCHIVE = f"https://codeload.github.com/nikopueringer/CorridorKey2.0/tar.gz/{ENGINE}"
SHA = "f55fe73b9d2ab28f16efa6ba9de9ecdf18f7644b192000b06489b159bc30d2e0"
RADIO = "vfms/cradio/C-RADIOv4-SO400M/"
HASHES = {
    "weights/corridorkey_v2.safetensors": "c43596de98cc8866d577c8a9f9ea239acdf3f7a130ff24e25db4375a50590436",
    "weights/foundation_stats.safetensors": "924783ceddd293fd470126332ce328166faea6c4c8d2f36402d5b95187166af3",
    RADIO + "model.safetensors": "23e0c117de49d4ce909150fe6658d470829e6639647c7a5b035ce82e0d5b763c",
    "vfms/moge/model.pt": "16b8110e86d5dc5a849db120ca96ef3a223fd30b0c9146d1d81db504073da5f6",
    "vfms/rvm/pretrain_rvm_small16_256_204031069.npz": base64.b64decode("ZJb6kj8+tasiJbVeplXu7Q==").hex(),
}


def retry(fn):
    for wait in (3, 12, None):
        try:
            return fn()
        except (OSError, subprocess.CalledProcessError) as exc:
            if wait is None:
                raise
            print(f"Download failed ({exc}). Retrying in {wait}s...", flush=True)
            time.sleep(wait)


def source(cache, dest):
    archive = cache / "engine.tar.gz"
    if not archive.exists() or hashlib.sha256(archive.read_bytes()).hexdigest() != SHA:
        print(f"Fetching CorridorKey 2.0 source at {ENGINE[:12]}", flush=True)

        def fetch():
            with urllib.request.urlopen(ARCHIVE, timeout=60) as response:
                data = response.read(8 << 20)
            if hashlib.sha256(data).hexdigest() != SHA:
                raise OSError("Unexpected CorridorKey source digest. Check upstream before changing the pin.")
            partial = archive.with_suffix(".part")
            partial.write_bytes(data)
            partial.replace(archive)
        retry(fetch)
    data = archive.read_bytes()
    if hashlib.sha256(data).hexdigest() != SHA:
        raise ValueError("Invalid source archive")
    with tarfile.open(fileobj=io.BytesIO(data), mode="r:gz") as tar:
        for member in tar:
            if not member.isfile():
                continue
            dst = dest.joinpath(*Path(member.name).parts[1:])
            if not dst.resolve().is_relative_to(dest.resolve()):
                raise ValueError("Invalid archive path")
            dst.parent.mkdir(parents=True, exist_ok=True)
            dst.write_bytes(tar.extractfile(member).read())
    return dest


def prepare(cache_dir, engine_dir):
    cache = cache_dir / f"models-{ENGINE[:10]}-{WEIGHTS[:10]}"
    cache.mkdir(parents=True, exist_ok=True)
    source(cache, engine_dir)
    blobs = json.loads(pkgutil.get_data("ckpod", "cradio.json"))
    required = [cache / f for f in HASHES] + [cache / RADIO / f for f in blobs]
    if any(not f.is_file() for f in required):
        print(f"Downloading CorridorKey and foundation models to {cache}", flush=True)
        env = dict(os.environ, HF_HUB_OFFLINE="0", TRANSFORMERS_OFFLINE="0")
        env.setdefault("HF_HUB_DISABLE_XET", "1")
        env.setdefault("HF_HUB_DOWNLOAD_TIMEOUT", "120")
        retry(lambda: subprocess.run(
            [sys.executable, "-I", "-u", str(engine_dir / "scripts/download_weights.py"),
             "--package_root", str(cache), "--corridorkey_revision", WEIGHTS],
            cwd=engine_dir, env=env, check=True))
    marker = cache / "verified.json"
    try:
        old = json.loads(marker.read_text())
    except (OSError, ValueError):
        old = {}
    checked = {}
    for name, expected in HASHES.items():
        p = cache / name
        info = p.stat()
        entry = [info.st_size, info.st_mtime_ns, expected]
        if not isinstance(old, dict) or old.get(name) != entry:
            print(f"Checking {name}", flush=True)
            with p.open("rb") as stream:
                digest = hashlib.file_digest(stream, "sha256" if len(expected) == 64 else "md5")
            if digest.hexdigest() != expected:
                raise ValueError(f"Checksum mismatch. Move {p} aside and retry.")
        checked[name] = entry
    # The C-RADIO snapshot includes Python. Copy only the pinned Git blobs to
    # the ephemeral engine folder, keeping any unrelated cache files out.
    radio = engine_dir / RADIO
    radio.mkdir(parents=True, exist_ok=True)
    for name, expected in blobs.items():
        data = (cache / RADIO / name).read_bytes()
        digest = hashlib.sha1(f"blob {len(data)}\0".encode() + data).hexdigest()
        if digest != expected:
            raise ValueError(f"Unexpected C-RADIO file. Check {cache / RADIO / name}")
        (radio / name).write_bytes(data)
    (radio / "model.safetensors").symlink_to(cache / RADIO / "model.safetensors")
    tmp = marker.with_suffix(".tmp")
    tmp.write_text(json.dumps(checked))
    tmp.replace(marker)
    return cache
