"""Standard library tests. No network, GPU, registry or Runpod key needed."""
import json
from pathlib import Path
import subprocess
import sys
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

BASE = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(BASE / "src"))

from ckpod.config import DEFAULTS, load
from ckpod import VERSION
from ckpod.discovery import discover
from ckpod.engine import options
from ckpod.worker import Worker, completed, read_json


class Renderer:
    def __init__(self):
        self.calls = []
        self.fail = set()

    def render(self, job, dest, scratch, cache_dir):
        self.calls.append(job.name)
        (dest / "alpha.mp4").write_bytes(b"test")
        if job.name in self.fail:
            raise ValueError("broken media")
        return {"frames": 3}

    def reset(self):
        pass


class Tests(unittest.TestCase):
    def setUp(self):
        tmp = TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name).resolve()
        (self.root / "input").mkdir()
        self.engine = Renderer()
        self.worker = Worker(self.root, self.engine)

    def put(self, name, value="test"):
        p = self.root / name
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(value, encoding="utf-8")
        return p

    def jobs(self):
        jobs, errors = discover(self.root, load(self.root, {}))
        self.assertEqual(errors, [])
        return jobs

    def test_nested_and_companions(self):
        for path in ["s1/A.mov", "s1/A_AlphaHint.MP4", "s1/AFrameHint.png", "s1/B.mkv",
                     "s1/B_framehint.PNG", "s2/A.mov", "s2/.partial.mov", "s2/.staging/c.mp4"]:
            self.put("input/" + path)
        jobs = self.jobs()
        self.assertEqual([(j.name, j.mode) for j in jobs],
                         [("s1/A.mov", "full"), ("s1/B.mkv", "first"), ("s2/A.mov", "native")])

    def test_matching_matte_movies_in_subfolder(self):
        for path in ("vid1/Input.mp4", "vid1/AlphaHint/input.mp4", "vid2/input.mp4",
                     "vid2/AlphaHint/input.mp4", "vid2/other.mov"):
            self.put("input/" + path)
        a, b, c = self.jobs()
        for job in (a, b):
            self.assertEqual(job.mode, "full")
            self.assertEqual(job.hint.path, job.source.path.parent / "AlphaHint/input.mp4")
        self.assertEqual(c.mode, "native")
        self.put("input/vid1/input_AlphaHint.mp4")
        self.assertIn("Ambiguous", discover(self.root, load(self.root, {}))[1][0])

    def test_sequence_pair(self):
        for p in ("Input/02.EXR", "Input/01.exr", "AlphaHint/a.png", "AlphaHint/b.png"):
            self.put("input/project/" + p)
        job, = self.jobs()
        self.assertEqual(job.mode, "full")
        self.assertEqual(job.source.frames[0].name, "01.exr")
        self.assertEqual(len(job.hint.frames), 2)

    def test_mirror(self):
        self.put("input/reel/with spaces.mp4")
        self.put("hints/reel/with spaces.png")
        job, = self.jobs()
        self.assertEqual(job.mode, "first")

    def test_config_priority(self):
        self.put("corridorkey.toml", "[key]\nhint_quality=0.85\n")
        self.put("input/one/corridorkey.toml", "[key]\nhint_quality=0.75\n")
        self.put("input/one/A.mp4")
        self.put("input/two/B.mp4")
        cfg = load(self.root, {"CK_KEY_HINT_QUALITY": "0.4", "CK_KEY_OUTPUTS": "fg,cutout",
                               "CK_KEY_LOW_VRAM": "true"})
        jobs, errors = discover(self.root, cfg)
        self.assertFalse(errors)
        self.assertEqual([j.config["key"]["hint_quality"] for j in jobs], [0.75, 0.85])
        key, video = options(cfg)
        self.assertTrue(key["low_vram"])
        self.assertEqual(key["outputs"], {"fg", "cutout"})
        self.assertEqual((key["hann_chunk"], key["hann_stride"]), (8, 4))
        self.assertIsNone(video["bitrate"])
        self.assertTrue(options(DEFAULTS)[0]["auto_vram"])

    def test_animation_profile(self):
        data = (BASE / "presets/animation/corridorkey.toml").read_text(encoding="utf-8")
        self.put("corridorkey.toml", data)
        cfg = load(self.root, {"CK_ANIMATION_ENABLED": "false", "CK_VIDEO_WEBM": "false"})
        self.assertTrue(cfg["animation"]["enabled"])
        self.assertTrue(cfg["video"]["webm"])
        self.assertEqual(cfg["video"]["webm_crf"], 12)
        self.assertEqual(set(cfg["key"]["outputs"]), {"fg", "alpha", "cutout", "checker"})
        self.put("input/clip/a.mov")
        first, = self.jobs()
        self.put("input/clip/corridorkey.toml", "[animation]\nglow_strength = 0")
        second, = self.jobs()
        self.assertNotEqual(first.fingerprint, second.fingerprint)
        self.assertEqual(second.config["animation"]["glow_strength"], 0)
        self.assertTrue(second.config["animation"]["enabled"])
        self.put("input/clip/corridorkey.toml", "[animation]\nenabled = false")
        third, = self.jobs()
        self.assertFalse(third.config["animation"]["enabled"])
        self.assertNotEqual(first.fingerprint, third.fingerprint)

    def test_animation_environment(self):
        cfg = load(self.root, {"CK_ANIMATION_ENABLED": "true", "CK_ANIMATION_GLOW_SIZE": "32"})
        self.assertEqual(cfg["animation"]["glow_size"], 32)
        self.assertTrue(cfg["animation"]["enabled"])
        self.assertFalse(DEFAULTS["animation"]["enabled"])

    def test_validation(self):
        for bad in ('[key]\ncarry_hint="false"', '[key]\nunknown=5', '[key]\nhint_quality=1.2',
                    '[worker]\ninput_dir="../up"', '[worker]\noutput_dir="input/renders"',
                    '[key]\nhann_chunk=4\nhann_stride=5', '[key]\nmodel_scale=nan',
                    '[key]\noutputs=[]', '[key]\noutputs=["wrong"]', '[video]\nwebm_crf=64',
                    '[animation]\nglow_size=0', '[animation]\nglow_size=257',
                    '[animation]\ntemporal_strength=1.01', '[animation]\nedge_strength=-0.1',
                    '[animation]\nenabled="true"', '[animation]\nglow_strength=nan',
                    '[video]\nwebm=true\n[key]\noutputs=["alpha"]',
                    '[video]\nwebm=true\n[key]\ncutout_linear=true',
                    '[video]\nwebm=true\n[key]\noutput_format="exr"'):
            self.put("corridorkey.toml", bad)
            with self.subTest(bad=bad), self.assertRaises(ValueError):
                load(self.root, {})

    def test_settings_example(self):
        lines = (BASE / "volume/corridorkey.toml").read_text(encoding="utf-8").splitlines()
        self.put("corridorkey.toml", "\n".join(line[2:] if " = " in line and line.startswith("# ") else line
                                              for line in lines))
        self.assertEqual(load(self.root, {}), DEFAULTS)

    def test_ambiguous_or_missing_matte(self):
        self.put("input/a.mov")
        self.put("corridorkey.toml", '[hints]\nmissing="require"')
        self.assertIn("Missing", discover(self.root, load(self.root, {}))[1][0])
        self.put("input/a.matte.mov")
        self.put("input/a_alpha.mp4")
        self.assertIn("Ambiguous", discover(self.root, load(self.root, {}))[1][0])

    def test_failed_shot_does_not_block_others(self):
        self.put("input/A.mp4")
        self.put("input/B.mp4")
        self.engine.fail.add("A.mp4")
        with self.assertLogs(level="ERROR"):
            self.assertEqual(self.worker.scan(load(self.root, {}), True), 1)
        a, b = self.jobs()
        self.assertFalse(completed(a))
        self.assertTrue(completed(b))
        self.assertEqual(list(a.target.iterdir()), [])
        self.engine.fail.clear()
        self.assertEqual(Worker(self.root, self.engine).scan(load(self.root, {}), True), 0)
        self.assertEqual(self.engine.calls, ["A.mp4", "B.mp4", "A.mp4"])

    def test_versions_and_resume(self):
        self.put("input/clip.mp4")
        cfg = load(self.root, {})
        self.worker.scan(cfg, True)
        first, = self.jobs()
        self.worker.scan(cfg, True)
        self.assertEqual(len(self.engine.calls), 1)
        self.put("input/clip_AlphaHint.mp4")
        second, = self.jobs()
        self.worker.scan(cfg, True)
        self.assertNotEqual(first.fingerprint, second.fingerprint)
        self.assertTrue(completed(first) and completed(second))
        self.assertEqual(read_json(first.target / "latest.json")["version"], second.fingerprint)
        (second.target / second.fingerprint / "alpha.mp4").unlink()
        self.assertFalse(completed(second))
        Worker(self.root, self.engine).scan(cfg, True)
        self.assertTrue(completed(second))
        self.assertEqual(len(self.engine.calls), 3)

    def test_watch_settle_and_ready(self):
        self.put("input/t.mov")
        self.put("corridorkey.toml", "[worker]\nrequire_ready=true\nsettle_seconds=30")
        cfg = load(self.root, {})
        self.assertEqual(self.worker.scan(cfg, True), 3)
        self.put("input/t.mov.ready")
        with patch("ckpod.worker.time.monotonic", return_value=1):
            self.assertEqual(self.worker.scan(cfg), 3)
        with patch("ckpod.worker.time.monotonic", return_value=10):
            self.put("input/t.mov", "changed")
            self.assertEqual(self.worker.scan(cfg), 3)
        with patch("ckpod.worker.time.monotonic", return_value=35):
            self.assertEqual(self.worker.scan(cfg), 3)
        with patch("ckpod.worker.time.monotonic", return_value=45):
            self.assertEqual(self.worker.scan(cfg), 0)
        self.assertEqual(self.engine.calls, ["t.mov"])

    def test_public_template(self):
        tool = [sys.executable, str(BASE / "tools/runpod.py")]
        public = json.loads(subprocess.check_output(tool + ["publish"]))
        self.assertEqual(public, json.loads((BASE / "runpod-template.json").read_text()))
        self.assertTrue(public["public"])
        self.assertFalse(public["serverless"])
        self.assertFalse(public["ports"])
        self.assertNotIn("mounts", public)
        self.assertNotIn("registry", public)
        self.assertFalse(json.loads(subprocess.check_output(tool + ["template"]))["public"])
        self.assertEqual(public["env"]["CK_ROOT"], "/workspace")
        self.assertTrue(public["image"].endswith(":" + VERSION))
        self.assertEqual(load(self.root, public["env"]), DEFAULTS)
        self.assertEqual(DEFAULTS["key"]["outputs"], ["cutout", "checker"])
        self.assertEqual(DEFAULTS["key"]["despill_strength"], 0.67)
        self.assertFalse(DEFAULTS["video"]["webm"])
        cfg = load(self.root, {"CK_VIDEO_WEBM": "true", "CK_VIDEO_WEBM_CRF": "20"})
        self.assertTrue(cfg["video"]["webm"])
        self.assertEqual(cfg["video"]["webm_crf"], 20)
        self.assertNotIn("webm", options(cfg)[1])
        self.assertNotIn("webm_crf", options(cfg)[1])
        self.assertIn("12.8", public["allowedCudaVersions"])

    def test_runpod_request(self):
        raw = subprocess.check_output([sys.executable, str(BASE / "tools/runpod.py"), "batch",
                                       "--volume", "test-volume", "--hours", "2"])
        payload = json.loads(raw)
        self.assertEqual(payload["mounts"]["network"], [{"volumeId": "test-volume", "path": "/workspace"}])
        self.assertEqual(payload["restarts"]["policy"], "NEVER")
        self.assertIn("--once", payload["cmd"])
        self.assertNotIn("RUNPOD_API_KEY", payload["env"])
        self.assertNotIn("category", payload)
        self.assertNotIn("allowedCudaVersions", payload)
        self.assertEqual(payload["gpu"]["minCudaVersion"], "12.8")
        self.assertIn("stopAt", payload)
