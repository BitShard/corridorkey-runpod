"""Shot-local finishing for stylized line art and small isolated lights."""
from contextlib import contextmanager

import cv2
import numpy as np


def ramp(x, low, high):
    return np.clip((x - low) / (high - low), 0.0, 1.0)


def lights(alpha, luma, span, radius):
    """Score small, bright islands using their cores, then include soft skirts."""
    support = (alpha >= 0.30).astype(np.uint8)
    n, labels, stats, _ = cv2.connectedComponentsWithStats(support, connectivity=8)
    if n == 1:
        return np.zeros_like(alpha)
    length = np.maximum(stats[:, cv2.CC_STAT_WIDTH], stats[:, cv2.CC_STAT_HEIGHT])
    width = np.minimum(stats[:, cv2.CC_STAT_WIDTH], stats[:, cv2.CC_STAT_HEIGHT])
    # Fade the size cutoff to avoid popping when two stars briefly touch.
    score = 1.0 - ramp(length, span * 0.60, span)
    score *= ramp(width / np.maximum(length, 1), 0.10, 0.32)
    score[stats[:, cv2.CC_STAT_AREA] < 2] = 0
    score[0] = 0
    # A dark ink stroke or a small isolated hand should not turn into a light.
    score = score.astype(np.float32)
    active = score[labels] > 0
    if not active.any():
        return np.zeros_like(alpha)
    ids = labels[active]
    weight = alpha[active] ** 2
    sums = np.bincount(ids, weights=weight, minlength=n)
    value = np.bincount(ids, weights=weight * luma[active], minlength=n)
    score *= ramp(value / np.maximum(sums, 1e-6), 0.47, 0.63)
    mask = score[labels]
    # Feather the low-opacity halo so a dilation boundary cannot draw a ring.
    side = 2 * radius + 1
    soft = cv2.dilate(mask, np.ones((side, side), np.uint8))
    soft = cv2.GaussianBlur(soft, (side, side), radius * 0.6)
    return np.where(support, mask, soft)


class Finish:
    """One instance per shot. Keep only previous raw alpha and luminance."""

    def __init__(self, settings, linear=False):
        self.settings = settings
        self.linear = linear
        self.previous = None

    def apply(self, frame):
        """Refine a float32 straight BGRA frame in place, before encoding."""
        opts = self.settings
        scale = min(frame.shape[:2]) / 720
        radius = max(1, min(4, round(scale)))
        kernel = np.ones((2 * radius + 1,) * 2, np.uint8)
        alpha = frame[..., 3].copy()
        color = frame[..., :3]
        luma = cv2.cvtColor(color, cv2.COLOR_BGR2GRAY)
        if self.linear:
            # Use perceptual thresholds even on scene-linear / HDR input.
            luma = np.maximum(luma, 0) ** (1 / 2.2)
        glow = np.zeros_like(alpha)
        if opts["glow_strength"]:
            glow = lights(alpha, luma, max(3, opts["glow_size"] * scale), 3 * radius)
            glow *= opts["glow_strength"]

        if opts["temporal_strength"]:
            if self.previous is not None:
                prev, prev_luma = self.previous
                # Suppress small matte fluctuations only at stable boundaries.
                # Motion, cuts, fully clear pixels and solid interiors bypass this.
                change = np.abs(alpha - prev)
                still = 1 - ramp(cv2.blur(change, (3, 3)), 0.025, 0.11)
                still *= 1 - ramp(change, 0.04, 0.14)
                still *= 1 - ramp(np.abs(luma - prev_luma), 0.035, 0.12)
                still *= ramp(np.minimum(alpha, 1 - alpha), 0.01, 0.12)
                still *= ramp(cv2.dilate(alpha, kernel) - cv2.erode(alpha, kernel), 0.05, 0.25)
                frame[..., 3] += (prev - alpha) * (opts["temporal_strength"] * still * (1 - glow))
            self.previous = (alpha, luma)

        if opts["edge_strength"]:
            # Look for a deeper ink color immediately inside a neutral gray rim.
            # Only adjust color, never shrink the silhouette or blur the line.
            ink = cv2.erode(np.where(alpha > 0.64, luma, np.float32(1)), kernel)
            edge = ramp(cv2.dilate(alpha, kernel) - alpha, 0.025, 0.18)
            edge *= (1 - ramp(ink, 0.19, 0.36)) * (1 - ramp(luma, 0.36, 0.59))
            edge *= ramp(luma - ink, 0.025, 0.10) * (1 - glow)
            eligible = (edge > 0) & (alpha > 0)
            chroma = np.ptp(color[eligible], axis=1)
            ratio = ink[eligible] / np.maximum(luma[eligible], 1e-6)
            if self.linear:
                ratio = ratio ** 2.2
            neutral = 1 - ramp(chroma, 0.05, 0.17)
            factor = 1 - opts["edge_strength"] * edge[eligible] * neutral * (1 - ratio)
            color[eligible] *= factor[:, None]
            del edge, ink, eligible

        if opts["glow_strength"]:
            # Keep premultiplied energy constant in the working color space:
            # lighten straight RGB and reduce opacity by the reciprocal amount.
            # Do not normalize saturated colors, ink, negatives or HDR highlights.
            eligible = (glow > 0) & (alpha > 0)
            pixels = color[eligible]
            peak = pixels.max(axis=1)
            amount = glow[eligible] * ramp(luma[eligible], 0.25, 0.50)
            amount *= pixels.min(axis=1) >= 0
            factor = 1 - amount * (1 - np.clip(peak, 0.01, 1.0))
            color[eligible] = pixels / factor[:, None]
            frame[..., 3][eligible] *= factor

        if opts["edge_strength"] and not self.linear:
            # Supply edge colors to invisible neighbors for chroma subsampling.
            # Straight RGB in clear pixels must not tint the visible VP9 outline.
            weight = cv2.blur(alpha, (3, 3))
            pad = (alpha == 0) & (weight > 0.01)
            if pad.any():
                nearby = cv2.blur(color * alpha[..., None], (3, 3))
                color[pad] = nearby[pad] / weight[pad, None]
        return frame


def to_u16(x):
    return np.rint(np.clip(x, 0, 1) * 65535).astype(np.uint16)


@contextmanager
def animation_renderer(rt, cfg, settings):
    """Wrap just the final pass of the pinned, single-job runtime, including low VRAM."""
    exr = cfg.output_format == "exr"
    linear = exr or cfg.cutout_linear
    name = "_render_predictions_exr_torch" if exr else "_render_predictions_torch"
    original = getattr(rt, name)
    finish = Finish(settings, linear)
    background = None
    # Two small LUTs keep the video checker composite in linear light.
    if "checker" in cfg.outputs and not exr:
        values = np.linspace(0, 1, 65536, dtype=np.float32)
        decode = rt.cu.srgb_to_linear(values)
        encode = to_u16(rt.cu.linear_to_srgb(values))

    def render(meta, outputs, checker, logits):
        nonlocal background
        data = original(meta, {"cutout"} | (outputs & {"fg"}), checker, logits)
        batch = data.pop("cutout")
        if "alpha" in outputs:
            shape = (*batch.shape[:-1], 1 if exr else 3)
            data["alpha"] = np.empty(shape, batch.dtype)
        if "checker" in outputs:
            data["checker"] = np.empty((*batch.shape[:-1], 3), batch.dtype)
            if background is None:
                # The pinned runtime supplies a neutral CHW checkerboard.
                background = rt.cu.srgb_to_linear(checker[0].cpu().numpy())[..., None]
        for i, bgra in enumerate(batch):
            frame = bgra if exr else bgra.astype(np.float32) / 65535
            finish.apply(frame)
            if not exr:
                bgra[:] = to_u16(frame)
            if "alpha" in outputs:
                data["alpha"][i] = bgra[..., 3:4]
            if "checker" in outputs:
                a = frame[..., 3:4]
                rgb = frame[..., :3] if linear else decode[bgra[..., :3]]
                comp = rgb * a + background * (1 - a)
                data["checker"][i] = comp if exr else encode[to_u16(comp)]
        if "cutout" in outputs:
            data["cutout"] = batch
        return data

    # Only one model runs in this process. Always restore the runtime, including
    # after a failed write, so subsequent shots and generated hints stay isolated.
    setattr(rt, name, render)
    try:
        yield
    finally:
        setattr(rt, name, original)
