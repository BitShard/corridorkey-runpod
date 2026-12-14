"""Typed settings. Folder overrides cannot move the queue or change the worker."""
import copy
import math
import os
from pathlib import Path
import re
import tomllib

FILE = "corridorkey.toml"
DEFAULTS = {
    "worker": dict(mode="watch", poll_seconds=15, settle_seconds=30, require_ready=False,
                   input_dir="input", output_dir="output", hints_dir="hints", cache_dir=".corridorkey",
                   revision=""),
    "hints": dict(missing="native", enabled=True, generated_quality=0.75, keep_generated=True),
    "animation": dict(enabled=False, edge_strength=0.70, glow_strength=0.95,
                      glow_size=40, temporal_strength=0.35),
    "key": dict(outputs=["cutout", "checker"], output_format="video", exr_dtype="half",
                hint_quality=0.95, carry_hint_quality=0.95, carry_hint=True,
                hann_chunk=0, hann_stride=0, low_vram=False, model_scale=1.0,
                stage2_batch=1, frame_dir_linear=False, frame_dir_fps=24.0,
                cutout_linear=False, despill_strength=0.67, num_frames=-1, start_mode="begin",
                seed=0, linear_brightness=1.0, linear_contrast=1.0, linear_contrast_pivot=0.18,
                low_vram_foundation_chunk=4, low_vram_mlp_chunk_tokens=65536,
                low_vram_enc_frame_chunk=1, low_vram_swin_window_batch=16,
                low_vram_full_attn_query_chunk_tokens=2048),
    "video": dict(codec="libx264", crf=12, preset="medium", threads=2, bitrate="",
                  pix_fmt="yuv444p10le", webm=False, webm_crf=18),
}
CHOICES = dict(mode=("once", "watch"), missing=("native", "generate_first", "generate_full", "require"),
               output_format=("video", "exr"), exr_dtype=("half", "float"),
               start_mode=("begin", "middle", "random_middle"),
               codec=("libx264", "libx265"),
               preset="ultrafast superfast veryfast faster fast medium slow slower veryslow placebo".split(),
               pix_fmt="yuv420p yuv420p10le yuv422p yuv422p10le yuv444p yuv444p10le".split())
UNIT = {"hint_quality", "generated_quality", "carry_hint_quality", "despill_strength",
        "edge_strength", "glow_strength", "temporal_strength"}
ZERO_OK = {"settle_seconds", "seed", "hann_chunk", "hann_stride", "crf", "webm_crf",
           "low_vram_enc_frame_chunk", "low_vram_mlp_chunk_tokens",
           "low_vram_swin_window_batch", "low_vram_full_attn_query_chunk_tokens"}


def read(path):
    if path.is_symlink():
        raise ValueError(f"Settings cannot be a symlink: {path}")
    try:
        return tomllib.loads(path.read_text(encoding="utf-8-sig"))
    except FileNotFoundError:
        return {}
    except ValueError as error:
        raise ValueError(f"{path}: {error}") from error


def overlay(settings, data, folder=False):
    result = copy.deepcopy(settings)
    for section, values in data.items():
        if section not in DEFAULTS or (folder and section == "worker") or not isinstance(values, dict):
            raise ValueError(f"Unknown or disallowed section [{section}]")
        for name, value in values.items():
            if name not in DEFAULTS[section]:
                raise ValueError(f"Unknown setting {section}.{name}")
            result[section][name] = value
    return result


def load(root, env=None):
    env = os.environ if env is None else env
    local = read(root / FILE)
    result = copy.deepcopy(DEFAULTS)
    for section, values in DEFAULTS.items():
        for name, default in values.items():
            var = f"CK_{section}_{name}".upper()
            if var not in env or (isinstance(local.get(section), dict) and name in local[section]):
                continue
            raw = env[var].strip()
            if type(default) is str:
                value = raw
            elif isinstance(default, list):
                value = [s.strip() for s in raw.split(",")]
            else:
                try:
                    value = tomllib.loads("v = " + raw.lower())["v"]
                except ValueError as e:
                    raise ValueError(f"{var} has invalid syntax") from e
            result[section][name] = value
    return validate(overlay(result, local), root)


def validate(cfg, root):
    for section, options in cfg.items():
        for k, v in options.items():
            name = f"{section}.{k}"
            kind = type(DEFAULTS[section][k])
            if kind is float and type(v) is int:
                v = options[k] = float(v)
            if type(v) is not kind:
                raise ValueError(f"{name} must be {kind.__name__}")
            if k in CHOICES and v not in CHOICES[k]:
                raise ValueError(f"{name} must be one of {', '.join(CHOICES[k])}")
            if kind in (int, float):
                if not math.isfinite(v):
                    raise ValueError(f"{name} must be finite")
                if k in UNIT:
                    if not 0 <= v <= 1:
                        raise ValueError(f"{name} must be between 0 and 1")
                elif not (k == "num_frames" and v == -1) and (v < 0 or (v == 0 and k not in ZERO_OK)):
                    raise ValueError(f"Invalid value for {name}: {v}")
    key, video = cfg["key"], cfg["video"]
    if cfg["animation"]["glow_size"] > 256:
        raise ValueError("animation.glow_size must be between 1 and 256")
    out = key["outputs"]
    if (not out or any(x not in ("alpha", "fg", "checker", "cutout") for x in out)
            or len(out) != len(set(out))):
        raise ValueError("key.outputs needs unique items from alpha, fg, checker, cutout")
    if key["hann_stride"] > key["hann_chunk"]:
        raise ValueError("Set hann_chunk >= hann_stride, or use 0 for automatic selection")
    if video["crf"] > 51 or not re.fullmatch(r"(?:[1-9][0-9]*[kKmM]?)?", video["bitrate"]):
        raise ValueError("Use CRF 0–51 and a bitrate like '8M' or ''")
    if video["webm_crf"] > 63:
        raise ValueError("video.webm_crf must be between 0 and 63")
    if video["webm"] and ("cutout" not in out or key["output_format"] != "video" or key["cutout_linear"]):
        raise ValueError("WebM needs cutout in key.outputs, output_format='video' and cutout_linear=false")
    paths = []
    for name in ("input_dir", "hints_dir", "output_dir", "cache_dir"):
        p = Path(cfg["worker"][name])
        if p.is_absolute() or not p.parts or ".." in p.parts or "\\" in str(p.as_posix()):
            raise ValueError(f"worker.{name} must be a relative folder below the volume")
        full = root / p
        if full.resolve() != full or any(full.is_relative_to(q) or q.is_relative_to(full) for q in paths):
            raise ValueError(f"Overlapping or symlinked folder: {full}")
        paths.append(full)
    return cfg
