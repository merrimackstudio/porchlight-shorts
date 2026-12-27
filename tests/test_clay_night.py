"""Regression tests for rounded mesh and 17 original comedy beats."""

import unittest

import numpy as np

from porchlight.art.clay_night import clay_mesh, clay_stage


class ClayTests(unittest.TestCase):
    def test_rounded_mesh(self):
        mesh = clay_mesh()
        self.assertEqual(mesh.shape[1], 9)
        self.assertGreater(len(mesh), 500)
        np.testing.assert_allclose(np.linalg.norm(mesh[:, 6:9], axis=1), 1, atol=1e-6)
        self.assertTrue(np.isfinite(mesh).all())

    def test_all_motion_frames_safe(self):
        samples = 0
        for shot in range(17):
            for u in np.linspace(0, 1, 13):
                scene, points, factor = clay_stage(shot, float(u), float(u * 4), 4)
                self.assertGreater(len(scene.objects), 50)
                self.assertTrue(np.isfinite(np.asarray(scene.objects)).all(), shot)
                self.assertTrue((points[:, 0] >= 0.08).all() and (points[:, 0] <= 0.84).all(), shot)
                self.assertTrue((points[:, 1] >= 0.24).all() and (points[:, 1] <= 0.92).all(), shot)
                self.assertLessEqual(factor, 3.5)
                samples += len(points)
        self.assertGreater(samples, 2000)

    def test_rig_clearance_and_contact(self):
        from porchlight.art.clay_night import overlaps

        arms = feet = 0
        for shot in range(17):
            for u in np.linspace(0, 1, 31):
                stage, _, _ = clay_stage(shot, float(u), float(u * 4), 4)
                self.assertFalse(overlaps(stage), (shot, u, overlaps(stage)))
                for upper, lower, error in getattr(stage, "clay_arm_audit", []):
                    self.assertAlmostEqual(upper, 0.43, places=6)
                    self.assertAlmostEqual(lower, 0.43, places=6)
                    self.assertLessEqual(error, 0.005)
                    arms += 1
                for error in getattr(stage, "clay_foot_audit", []):
                    self.assertLessEqual(error, 0.005)
                    feet += 1
        self.assertGreater(arms, 1400)
        self.assertGreater(feet, 1300)

    def test_bag_wrist_anchors_follow_foil_edges(self):
        from porchlight.art.clay_night import bag_grips, bag_lip_edge

        for opening in np.linspace(0, 1, 101):
            x, y = bag_lip_edge(float(opening))
            left, right = bag_grips((0, 0, 0), float(opening))
            np.testing.assert_allclose([left[0], right[0]], [-x - 0.09, x + 0.09], atol=1e-8)
            self.assertAlmostEqual(left[1], y, places=7)
            self.assertAlmostEqual(right[1], y, places=7)
