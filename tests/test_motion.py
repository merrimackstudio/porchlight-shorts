import unittest

import numpy as np

from porchlight.art.director import stage
from porchlight.art.motion import Gait, act, fit_camera, project_points, segment_matrix, solve_limb
from porchlight.models import Settings
from porchlight.storyboard import SHOTS


class MotionTests(unittest.TestCase):
    def test_solve_preserves_bone_lengths_and_contact(self):
        for x in np.linspace(-0.15, 0.15, 11):
            r = (x, 0.84, 0.0)
            target = (x, 0.16, 0.28)
            a = solve_limb(r, target, 0.445, 0.445, (0, 0, 1))
            self.assertAlmostEqual(np.linalg.norm(np.subtract(a.joint, r)), 0.445, places=5)
            self.assertAlmostEqual(np.linalg.norm(np.subtract(a.end, a.joint)), 0.445, places=5)
            self.assertLess(a.error, 1e-5)

    def test_unreachable_contact_reports_error(self):
        s = solve_limb((0, 0, 0), (0, 2, 0), 0.4, 0.4, (0, 0, 1))
        self.assertAlmostEqual(s.error, 1.2, places=5)
        self.assertRaises(ValueError, solve_limb, (0, 0, 0), (0, 1, 0), 0, 0.4, (0, 0, 1))

    def test_degenerate_joint_pole_and_target(self):
        for p in ((0, 0, 0), (0, -1, 0)):
            s = solve_limb((0, 0, 0), (0, 0, 0), 0.45, 0.45, p)
            self.assertTrue(np.isfinite([*s.joint, *s.end, s.error]).all())

    def test_gait_stance_lock_and_stop(self):
        for distance, duration in [(0.0, 2.0), (0.30, 1.0), (3.95, 2.4), (5.0, 3.0)]:
            clip = Gait(distance, duration)
            last = None
            for t in np.linspace(0, duration, 240):
                f = clip.sample(float(t))
                if last:
                    for now, prev in zip(f.feet, last.feet, strict=True):
                        if now.planted and prev.planted:
                            # Across a contact boundary we do not compare the previous
                            # stance and an entire swing skipped by coarse sampling.
                            self.assertLess(np.linalg.norm(np.subtract(now.world, prev.world)), 1e-7)
                for j, foot in enumerate(f.feet):
                    if foot.planted:
                        self.assertAlmostEqual(foot.world[1], clip.ankle_y)
                    hip = ((-1 if j == 0 else 1) * 0.245, 0.96 + f.pelvis_drop, 0)
                    a = solve_limb(hip, foot.local, 0.445, 0.445, (0, 0, 1))
                    self.assertLess(a.error, 0.011)
                last = f
            end = clip.sample(duration)
            self.assertTrue(all(f.planted for f in end.feet))
            self.assertAlmostEqual(end.travel, distance)
            self.assertEqual(end.arm_swing, 0)
            self.assertEqual(clip.sample(duration * 0.31), clip.sample(duration * 0.31))

    def test_action_leads_with_gaze_and_settles(self):
        early = act("react", 0.10, 1.0)
        self.assertGreater(early.gaze, 0)
        self.assertEqual(early.head_turn, 0)
        self.assertEqual(early.chest, 0)
        self.assertEqual(act("reach", 0, 0).hand, 0)
        self.assertEqual(act("reach", 1, 1).hand, 0)
        for name in ("idle", "react", "reach", "wave", "crouch"):
            for u in (0, 0.3, 1):
                self.assertTrue(np.isfinite(list(vars(act(name, u, 1.0)).values())).all())
        self.assertRaises(ValueError, act, "unknown", 0.5, 1.0)

    def test_segment_transform(self):
        m = segment_matrix((0, 0, 0), (2, 3, 4))
        self.assertTrue(np.allclose(m[:3, 3], [1, 1.5, 2]))
        self.assertTrue(np.allclose(m[:3, :3].T @ m[:3, :3], np.eye(3), atol=1e-6))

    def test_safe_camera_moves_only_when_needed(self):
        p = [(-1, 0, 0), (1, 3, 0)]
        eye, factor = fit_camera((0, 1.4, 3), (0, 1.4, 0), 48, p)
        self.assertGreater(factor, 1)
        q = project_points(eye, (0, 1.4, 0), 48, p)
        self.assertTrue((q[:, 0] >= 0.08).all() and (q[:, 0] <= 0.84).all())
        self.assertTrue((q[:, 1] >= 0.24).all() and (q[:, 1] <= 0.92).all())
        e, k = fit_camera((0, 1.4, 16), (0, 1.4, 0), 48, p)
        self.assertEqual(k, 1.0)
        self.assertEqual(e, (0, 1.4, 16))

    def test_every_storyboard_shot_works_with_both_engines(self):
        samples = 0
        for mode in ("classic", "motion_v1", "motion_v2"):
            for shot in SHOTS:
                for u in (0, 0.25, 0.5, 0.75, 0.99):
                    scene = stage(shot, u, u * 2, 2, mode)
                    self.assertGreater(len(scene.objects), 100)
                    self.assertTrue(np.isfinite(np.asarray(scene.objects)).all())
                    if hasattr(scene, "motion_audit"):
                        projected = np.asarray(scene.motion_audit["projected"])
                        self.assertTrue(
                            (projected[:, 0] >= 0.08).all() and (projected[:, 0] <= 0.84).all()
                        )
                        self.assertTrue(
                            (projected[:, 1] >= 0.24).all() and (projected[:, 1] <= 0.92).all()
                        )
                        samples += len(projected)
        self.assertGreater(samples, 100)

    def test_config_keeps_old_projects_compatible(self):
        self.assertEqual(Settings().animation_engine, "classic")
        self.assertEqual(Settings.load().animation_engine, "motion_v2")

    def test_real_motion_render_encoding_and_audit(self):
        import subprocess
        import tempfile
        import wave
        from pathlib import Path
        from types import SimpleNamespace

        from porchlight.models import dump, read
        from porchlight.render import render

        with tempfile.TemporaryDirectory() as temp:
            folder = Path(temp)
            cfg = Settings(width=270, height=480, fps=12, animation_engine="motion_v2")
            scenes = [
                {
                    "shot": "run",
                    "start": 0.0,
                    "end": 1.0,
                    "line": "Run home.",
                    "direction": "motion fixture",
                    "words": [
                        {"text": "Run", "start": 0.0, "end": 0.3},
                        {"text": "home.", "start": 0.3, "end": 0.9},
                    ],
                },
                {
                    "shot": "exchange",
                    "start": 1.0,
                    "end": 2.0,
                    "line": "Look here.",
                    "direction": "acting fixture",
                    "words": [
                        {"text": "Look", "start": 1.0, "end": 1.3},
                        {"text": "here.", "start": 1.3, "end": 1.9},
                    ],
                },
            ]
            dump(
                folder / "board.json",
                {
                    "scenes": scenes,
                    "note": "LOOK",
                    "series": "Lantern Lane",
                    "style": "lantern",
                    "animation_engine": "motion_v2",
                },
            )
            with wave.open(str(folder / "narration.wav"), "wb") as f:
                f.setparams((1, 2, 24000, 0, "NONE", "NONE"))
                f.writeframes(bytes(96000))
            render(SimpleNamespace(cfg=cfg, dir=folder, progress=lambda i, n: None))
            a = read(folder / "layout.json")["motion_audit"]
            self.assertEqual(a["sampled_frames"], 24)
            self.assertEqual(a["unsafe_frames"], 0)
            self.assertGreater(a["stance_samples"], 0)
            self.assertLessEqual(a["max_contact_error_m"], 0.011)
            self.assertGreater(a["projected_points"], 0)
            self.assertGreater(a["grip_samples"], 0)
            self.assertLessEqual(a["max_grip_error_m"], 0.011)
            subprocess.run(
                [
                    "ffmpeg",
                    "-v",
                    "error",
                    "-xerror",
                    "-i",
                    str(folder / "short.mp4"),
                    "-f",
                    "null",
                    "-",
                ],
                check=True,
            )

    def test_scene_performance_metadata_changes_pose(self):
        from pydantic import ValidationError

        from porchlight.models import Beat

        b = Beat(shot="tip", line="Look here.", motion_action="react", motion_intensity=1.15)
        a = stage(b.shot, 0.44, 1.2, 2, "motion_v1", b.motion_action, 0)
        c = stage(b.shot, 0.44, 1.2, 2, "motion_v1", b.motion_action, 1.15)
        self.assertFalse(np.array_equal(np.asarray(a.objects), np.asarray(c.objects)))
        with self.assertRaises(ValidationError):
            Beat(shot="tip", line="Hello", motion_action="bad")
        with self.assertRaises(ValidationError):
            Beat(shot="tip", line="Hello", motion_intensity=8)

    def test_portable_motion_contract(self):
        from porchlight.motion_export import export_clip

        a = export_clip(1.5, 2.5, 24, "react")
        self.assertEqual(a["schema"], "porchlight.motion.v1")
        self.assertEqual(len(a["frames"]), 60)
        self.assertEqual(a, export_clip(1.5, 2.5, 24, "react"))
        self.assertRaises(ValueError, export_clip, 1.5, 2.5, 4, "react")
