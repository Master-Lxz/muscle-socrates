import io
import math
from types import SimpleNamespace
from unittest.mock import patch

from coach_fixture import Sandbox
import pose_analysis as pose
import pose_setup
import reports


class PoseTests(Sandbox):
    def test_geometry(self):
        self.assertAlmostEqual(pose.angle((2, 0), (1, 0), (1, 1)), 90)
        self.assertIsNone(pose.angle((1, 1), (1, 1), (2, 2)))
        points = [
            SimpleNamespace(x=x, y=y, visibility=1, presence=1)
            for x, y in [(0.75, 0.5), (0.5, 0.5), (0.75, 1)]
        ]
        self.assertEqual(pose.inspect_side(points, (0, 1, 2), 200, 100)["angle"], 45)
        points[-1].visibility = 0.2
        self.assertIsNone(pose.inspect_side(points, (0, 1, 2), 200, 100))

    def test_model_margin_excluded(self):
        pts = [
            SimpleNamespace(x=x, y=y, visibility=1, presence=1)
            for x, y in [(0.75, 0.5), (0.5, 0.5), (0.5, 0.75)]
        ]
        row = pose.inspect_side(pts, (0, 1, 2), 100, 100, 10)
        self.assertEqual(row["points"][0], [0.8, 0.5])
        self.assertEqual(row["angle"], 90)
        pts[0].x = 0.01
        self.assertIsNone(pose.inspect_side(pts, (0, 1, 2), 100, 100, 10))

    def samples(self, flexed=False):
        frames = []
        for i in range(81):
            t = i / 20
            angle = 120 + 55 * math.cos(t * math.pi) * (-1 if flexed else 1)
            frames.append({"t": t, "right": {"angle": angle, "visibility": 1}, "people": 1})
        return frames

    def test_phases(self):
        for phase in ("extended", "flexed"):
            result = pose.summarize(self.samples(phase == "flexed"), "squat", "auto")
            self.assertEqual(result["start_phase"], phase)
            self.assertEqual(result["candidate_count"], 2)
            self.assertNotIn("trace", result)
            for event in result["cycles"]:
                self.assertLess(event["start_s"], event["turn_s"])
                self.assertLess(event["turn_s"], event["end_s"])

    def test_loss_and_multiple_people(self):
        frames = self.samples()
        frames[20].pop("right")
        self.assertEqual(pose.summarize(frames, "squat", "auto")["candidate_count"], 2)
        for i in range(17, 25):
            frames[i].pop("right", None)
        self.assertEqual(pose.summarize(frames, "squat", "auto")["candidate_count"], 1)
        frames[3]["people"] = 2
        result = pose.summarize(frames, "squat", "right", True)
        self.assertIsNone(result["candidate_count"])
        self.assertNotIn("trace", result)
        self.assertIsNone(pose.summarize(frames, "squat", "left")["angle_range_deg"])

    def test_no_half_count(self):
        self.assertEqual(pose.summarize(self.samples()[:22], "squat", "auto")["candidate_count"], 0)
        self.assertEqual(pose.summarize(self.samples()[:22], "squat", "left")["status"], "insufficient")
        self.cli("pose", "squat", "https://example.org/clip.mp4", rc=2)
        self.assertFalse((self.root / "data").exists())

    def test_setup_does_not_install_unknown_file(self):
        self.assertEqual(pose_setup.prepare(self.root, False)["model"], "missing")
        with patch.object(pose_setup, "urlopen", return_value=io.BytesIO(b"bad model")):
            with self.assertRaises(ValueError):
                pose_setup.prepare(self.root, True)
        self.assertFalse((self.root / ".cache").exists())

    def test_safe_angle_report(self):
        frames = self.samples()
        frames[6]["right"]["angle"] = 10
        raw = pose.summarize(frames, "squat", "right")
        self.assertTrue(raw["review_times_s"])
        page = reports.render_pose(raw, frames, self.root)
        self.assertIn("关节投影角度", page)
        self.assertIn("<svg", page)
        self.assertNotIn("<script", page)
        frames[8]["people"] = 2
        poor = reports.render_pose(pose.summarize(frames, "squat", "right"), frames, self.root)
        self.assertNotIn("<svg", poor)
        self.assertIn("待核对", poor)
