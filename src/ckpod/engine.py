"""Thin adapter to the pinned CorridorKey inference API."""
from dataclasses import replace
import gc
import os
from pathlib import Path
import subprocess
import sys
import tempfile

from . import assets


def options(cfg):
    key = cfg["key"].copy()
    key["outputs"] = set(key["outputs"])
    key["auto_vram"] = not key["hann_chunk"] and not key["low_vram"]
    key["hann_chunk"] = key["hann_chunk"] or (8 if key["low_vram"] else 80)
    key["hann_stride"] = key["hann_stride"] or max(1, key["hann_chunk"] // 2)
    video = cfg["video"].copy()
    # These options control the optional export after upstream finishes.
    del video["webm"], video["webm_crf"]
    video["bitrate"] = video["bitrate"] or None
    return key, video


def view(asset, tmp, name):
    if not asset.frames:
        return str(asset.path)
    # Upstream globs a directory by lowercase suffix. Index only selected
    # frames with symlinks on local disk, preserving the sorted order.
    folder = tmp / name
    folder.mkdir()
    for index, src in enumerate(asset.frames):
        (folder / f"{index:09}{src.suffix.lower()}").symlink_to(src)
    return str(folder)


def check_media(directory, config, expected):
    import cv2
    from collections import Counter
    found = Counter()
    for p in directory.iterdir():
        if p.is_dir() and p.name.endswith("_exr"):
            frames = sorted(p.glob("*.exr"))
            if len(frames) != expected or any(f.stat().st_size == 0 for f in frames):
                raise RuntimeError(f"{p}: expected {expected} EXRs")
            found["exr"] += 1
        elif p.suffix.lower() in {".mov", ".mp4"}:
            cap = cv2.VideoCapture(str(p))
            try:
                if not cap.isOpened() or int(cap.get(cv2.CAP_PROP_FRAME_COUNT)) != expected:
                    raise RuntimeError(f"{p}: expected {expected} encoded frames")
            finally:
                cap.release()
            found["video"] += 1
    if found[config.output_format] != len(config.outputs):
        raise RuntimeError(f"Missing output in {directory}")


def ffmpeg_run(binary, *args):
    result = subprocess.run([binary, "-nostdin", "-hide_banner", "-loglevel", "error", "-xerror",
                             *args], capture_output=True, text=True, errors="replace")
    if result.returncode:
        raise RuntimeError(f"FFmpeg failed ({result.returncode}): {result.stderr.strip()[-1500:]}")
    return result.stdout


def check_alpha(binary, path):
    # The native VP9 decoder can silently ignore the separate alpha stream.
    decoder = ["-c:v", "libvpx-vp9"] if path.suffix == ".webm" else []
    # Disable implicit format conversion so an opaque RGB file cannot pass
    # via a synthesized alpha plane. Fully opaque *frames* are legitimate.
    ffmpeg_run(binary, "-noauto_conversion_filters", "-abort_on", "empty_output", *decoder,
               "-i", path, "-map", "0:v:0", "-frames:v", "1", "-vf", "alphaextract", "-f", "null", "-")


def export_cutout(binary, path, video, count, animation=False):
    check_alpha(binary, path)
    if not video["webm"]:
        return
    webm = path.with_suffix(".webm")
    print("Encoding transparent VP9 WebM...", flush=True)
    stats = ffmpeg_run(binary, "-progress", "pipe:1", "-i", path, "-map", "0:v:0", "-an",
                       "-c:v", "libvpx-vp9", "-pix_fmt", "yuva420p", "-b:v", "0",
                       "-crf", str(video["webm_crf"]), "-auto-alt-ref", "0", "-row-mt", "1",
                       "-cpu-used", "1" if animation else "3", "-threads", str(video["threads"]),
                       "-fps_mode", "passthrough", webm)
    frames = dict(line.split("=", 1) for line in stats.splitlines() if "=" in line).get("frame")
    if not frames or int(frames) != count:
        raise RuntimeError(f"{webm}: expected {count} encoded frames, got {frames}")
    check_alpha(binary, webm)


class Engine:
    def __init__(self):
        self.model = None
        self.cache_dir = None
        self.code = None

    def load(self, cache_dir):
        if self.model is not None and self.cache_dir == cache_dir:
            return
        import torch
        if not torch.cuda.is_available() or torch.cuda.get_device_capability()[0] < 8:
            raise RuntimeError("Select an Ampere or newer NVIDIA GPU with a CUDA 12.8-compatible driver")
        self.reset()
        print("Using", torch.cuda.get_device_name(), flush=True)
        if self.code is None:
            self.code = tempfile.TemporaryDirectory(prefix="ck-engine-")
        home = Path(self.code.name)
        radio = home / assets.RADIO / "model.safetensors"
        if radio.is_symlink():
            radio.unlink()
        cache = assets.prepare(cache_dir, home)
        os.environ.update(HF_HUB_OFFLINE="1", TRANSFORMERS_OFFLINE="1", OPENCV_IO_ENABLE_OPENEXR="1")
        if str(home) not in sys.path:
            sys.path.insert(0, str(home))
        from corridorkey import runtime
        paths = runtime.RuntimePaths.from_package(cache)
        paths.package_root = home
        paths.cradio_dir = home / assets.RADIO
        self.runtime = runtime
        self.model = runtime.load_model(paths, device="cuda")
        self.cache_dir = cache_dir

    def reset(self):
        self.model = None
        gc.collect()
        if "torch" in sys.modules:
            sys.modules["torch"].cuda.empty_cache()

    def render(self, job, dest, scratch, cache_dir):
        self.load(cache_dir)
        import cv2
        import imageio_ffmpeg
        rt = self.runtime
        key, video = options(job.config)
        cfg = rt.InferenceConfig(temp_dir=scratch / "features", **key)
        writer = rt.WriterConfig(ffmpeg_bin=imageio_ffmpeg.get_ffmpeg_exe(), **video)
        plate = view(job.source, scratch, "plate")
        if job.source.frames:
            total = len(job.source.frames)
        else:
            cap = cv2.VideoCapture(plate)
            try:
                total = int(cap.get(cv2.CAP_PROP_FRAME_COUNT))
            finally:
                cap.release()
        if total <= 0:
            raise ValueError("Cannot decode source or determine its frame count. Use constant-rate video or frames.")
        count = min(total, cfg.num_frames) if cfg.num_frames > 0 else total
        still = full = None
        if job.mode == "first":
            still = str(job.hint.path)
        if job.mode == "full":
            if job.hint.frames and len(job.hint.frames) < count:
                raise ValueError(f"Only {len(job.hint.frames)} matte frames for {count} frames")
            full = view(job.hint, scratch, "mattes")

        def infer(target, settings, n, first=None, sequence=None):
            # Upstream low-memory mode mutates module chunk sizes. Clear them
            # before every pass so a previous job cannot tune the next one.
            rt.configure_low_vram_inference(self.model, replace(
                settings, low_vram_enc_frame_chunk=0, low_vram_mlp_chunk_tokens=0,
                low_vram_swin_window_batch=0, low_vram_full_attn_query_chunk_tokens=0))
            rt.run_inference(self.model, plate, str(target), settings, writer,
                             initial_hint_path=first, hint_video_path=sequence)
            check_media(target, settings, n)

        hints = job.config["hints"]
        if job.mode in ("generate_first", "generate_full"):
            first = job.mode == "generate_first"
            base = (dest if hints["keep_generated"] else scratch) / "generated"
            draft = replace(cfg, outputs={"alpha"}, output_format="exr", exr_dtype="half",
                            num_frames=1 if first else cfg.num_frames, start_mode="begin")
            print(f"Generating {'initial' if first else 'full'} matte...", flush=True)
            infer(base, draft, 1 if first else count)
            directory, = base.glob("*_alpha_exr")
            if first:
                still = str(next(directory.glob("*.exr")))
            else:
                full = str(directory)
            cfg.hint_quality = hints["generated_quality"]
        animation = job.config["animation"]
        if animation["enabled"] and cfg.outputs != {"fg"}:
            from .animation import animation_renderer
            print("Animation preset active. Refining the final render...", flush=True)
            with animation_renderer(rt, cfg, animation):
                infer(dest, cfg, count, still, full)
        else:
            infer(dest, cfg, count, still, full)
        if cfg.output_format == "video" and "cutout" in cfg.outputs:
            master, = dest.glob("*_cutout.mov")
            export_cutout(writer.ffmpeg_bin, master, job.config["video"], count, animation["enabled"])
        return dict(frames=count, low_vram=cfg.low_vram, hann_chunk=cfg.hann_chunk,
                    hann_stride=cfg.hann_stride, hint_quality=cfg.hint_quality)
