"""Linux integration test. Real CorridorKey readers, writers and output rendering.

The foundation and GPU prediction steps are replaced with constant tensors.
Run inside the worker image using its venv. No weights or GPU required.
"""
import os
import sys
import tempfile
from pathlib import Path
from types import SimpleNamespace

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))
from ckpod.assets import source
from ckpod.config import load
from ckpod.engine import Engine
from ckpod.worker import Worker

os.environ["OPENCV_IO_ENABLE_OPENEXR"] = "1"
import cv2
import numpy as np
import torch


def test():
    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        code = source(root, root / "engine")
        sys.path.insert(0, str(code))
        sys.path.insert(0, str(code / "third_party/MoGe"))
        from corridorkey import runtime, video_io
        from moge.model.v2 import MoGeModel

        class Stage(torch.nn.Module):
            def __init__(self):
                super().__init__()
                self.p = torch.nn.Parameter(torch.zeros(1))

            def cuda(self):
                return self

            def forward(self, rgb, baton):
                return torch.full((*rgb.shape[:2], 4, *rgb.shape[-2:]), 0.5)

        def fake_stage(model, path, meta, **kwargs):
            reader = kwargs["reader_cls"](path, meta)
            hints = video_io.make_hint_reader(kwargs["full_hint_video_path"], meta)
            try:
                for t in range(meta["num_frames"]):
                    rgb = reader.window(t, t+1)[0][0]
                    if hints:
                        assert hints.window(t, t+1).shape[0] == 1
                    kwargs["on_baton_frames"]([(t, np.zeros(1), rgb)])
            finally:
                reader.close()
                if hints:
                    hints.close()

        runtime.hann_stage1_stream = fake_stage
        runtime._phase1_setup = lambda *a, **k: None
        model = torch.nn.Module()
        model.stage1 = torch.nn.Module()
        model.stage2 = Stage()
        model.foundations = SimpleNamespace(rvm=None)
        backend = Engine()
        backend.load = lambda cache: None
        backend.runtime = runtime
        backend.model = model
        worker = Worker(root, backend)
        inbox = root / "input"
        inbox.mkdir()
        (root / "corridorkey.toml").write_text(
            '[key]\nhann_chunk=8\noutputs=["alpha","fg","checker","cutout"]\n')
        frames = inbox / "shot" / "Input"
        frames.mkdir(parents=True)
        for i in range(3):
            assert cv2.imwrite(str(frames / f"{i:03}.PNG"), np.full((128, 256, 3), 95, np.uint8))
        for mode in ("native", "generate_first", "generate_full"):
            (frames / "corridorkey.toml").write_text(f'[hints]\nmissing="{mode}"\n')
            assert worker.scan(load(root), once=True) == 0
        dest = root / "output/shot/Input/@frames"
        assert len(list(dest.glob("*/complete.json"))) == 3
        (inbox / "second.mp4").write_bytes(next(dest.glob("*/*_fg.mp4")).read_bytes())
        (inbox / "second_AlphaHint.mp4").write_bytes(next(dest.glob("*/*_alpha.mp4")).read_bytes())
        (inbox / "corridorkey.toml").write_text('[key]\noutput_format="exr"\n')
        assert worker.scan(load(root), once=True) == 0
        assert len(list((root / "output/second.mp4").rglob("*.exr"))) == 12
        print("PASS | video, ProRes, EXR, frame sequences, generated and supplied hints")


if __name__ == "__main__":
    test()
