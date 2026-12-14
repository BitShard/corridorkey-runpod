"""CPU finishing checks. The worker image and CI have NumPy and OpenCV."""
import sys
import unittest
from pathlib import Path
from types import SimpleNamespace

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))
from ckpod.config import DEFAULTS

try:
    import numpy as np
    from ckpod.animation import Finish, animation_renderer
except ModuleNotFoundError as e:
    if e.name not in {"cv2", "numpy"}:
        raise
    raise unittest.SkipTest("Install NumPy and opencv-python-headless for animation tests") from e


class AnimationTests(unittest.TestCase):
    def setUp(self):
        self.cfg = dict(DEFAULTS["animation"], enabled=True)
        self.frame = np.zeros((128, 192, 4), dtype=np.float32)

    def test_sparkle_keeps_energy_and_avoids_gray(self):
        self.frame[22:25, 12:15] = [.69, .66, .64, 1]
        self.frame[20:23, 28:31] = [.09, .08, .07, 1]
        self.frame[50:100, 45:135] = [.68, .65, .70, 1]
        after = Finish(self.cfg).apply(self.frame.copy())
        self.assertLess(after[23, 13, 3], .75)
        self.assertGreater(after[23, 13, 0], .96)
        np.testing.assert_allclose(after[23, 13, :3] * after[23, 13, 3], self.frame[23, 13, :3])
        np.testing.assert_array_equal(after[21, 29], self.frame[21, 29])
        np.testing.assert_array_equal(after[50:100, 45:135], self.frame[50:100, 45:135])

    def test_ink_fringe_keeps_line_and_coverage(self):
        self.frame[:, 11] = [.31, .32, .32, .56]
        self.frame[:, 12] = [.09, .07, .06, .91]
        self.frame[:, 13] = [.6, .1, .1, .5]
        after = Finish(self.cfg).apply(self.frame.copy())
        np.testing.assert_array_equal(after[..., 3], self.frame[..., 3])
        self.assertLess(after[50, 11, 0], .2)
        np.testing.assert_array_equal(after[:, 12:14], self.frame[:, 12:14])

    def test_stable_edge_jitter_but_no_motion_trail(self):
        finish = Finish(self.cfg)
        self.frame[:, 12:, 3] = 1
        self.frame[:, 11, 3] = .50
        finish.apply(self.frame.copy())
        self.frame[:, 11, 3] = .54
        alpha = finish.apply(self.frame.copy())[50, 11, 3]
        self.assertTrue(.50 < alpha < .54)
        self.frame[:, 11:16, 3] = 0
        self.frame[:, 16, 3] = .35
        np.testing.assert_array_equal(finish.apply(self.frame.copy())[..., 3], self.frame[..., 3])
        self.assertIsNone(Finish(self.cfg).previous)

    def test_linear_hdr_and_clear_frames(self):
        fx = Finish(self.cfg, linear=True)
        self.assertFalse(fx.apply(self.frame.copy()).any())
        self.frame[6:9, 6:9] = [2.2, 1.05, -.2, 1]
        np.testing.assert_array_equal(fx.apply(self.frame.copy()), self.frame)

    def test_restore_on_failure(self):
        original = object()
        rt = SimpleNamespace(_render_predictions_torch=original)
        cfg = SimpleNamespace(output_format="video", cutout_linear=False, outputs={"cutout"})
        with self.assertRaisesRegex(RuntimeError, "abort"):
            with animation_renderer(rt, cfg, self.cfg):
                self.assertIsNot(rt._render_predictions_torch, original)
                raise RuntimeError("abort")
        self.assertIs(rt._render_predictions_torch, original)
