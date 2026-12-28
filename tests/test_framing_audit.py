import unittest
from types import SimpleNamespace

import numpy as np

from porchlight.art.framing_audit import actor_box, project, sample_stage, summarize


def instance(x=0, y=1, z=0, dim=(0.7, 2, 0.35)):
    m = np.eye(4)
    m[:3, 3] = (x, y, z)
    return (*m[:3].flat, *dim)


def stage(camera, actors):
    return SimpleNamespace(camera=camera, headframes={a: None for a, _ in actors}, audit_groups=actors)


class FramingAuditTests(unittest.TestCase):
    def test_projection_center(self):
        xy = project(((0, 1, 5), (0, 1, 0), 45), np.array([[0, 1, 0]]))
        np.testing.assert_allclose(xy[0, :2], [0.5, 0.5])

    def test_depth(self):
        self.assertIsNone(project(((0, 1, 5), (0, 1, 0), 45), np.array([[0, 1, 6]])))

    def test_full_body(self):
        s = stage(((0, 1, 6), (0, 1, 0), 45), [("a", [instance()])])
        r = sample_stage(s)
        self.assertEqual(r["label"], "full_body")
        self.assertEqual(r["full_body_count"], 1)

    def test_ensemble(self):
        s = stage(((0, 1, 8), (0, 1, 0), 45), [("a", [instance(-0.9)]), ("b", [instance(0.9)])])
        self.assertEqual(sample_stage(s)["label"], "ensemble_wide")

    def test_tight(self):
        s = stage(((0, 1.7, 2), (0, 1.7, 0), 45), [("a", [instance()])])
        self.assertEqual(sample_stage(s)["label"], "tight")

    def test_time_weight(self):
        self.assertEqual(
            summarize([{"label": "tight", "weight": 2}, {"label": "full_body", "weight": 6}])[
                "full_body"
            ],
            0.75,
        )

    def test_offscreen(self):
        self.assertIsNone(actor_box(((0, 1, 5), (0, 1, 0), 45), [instance(x=10)]))


if __name__ == "__main__":
    unittest.main()


class FramingInputTests(unittest.TestCase):
    def test_invalid_and_overhead_camera(self):
        self.assertIsNone(project(((0, 0, 0), (0, 0, 0), 45), np.array([[0, 1, 0]])))
        self.assertIsNone(project(((0, 1, 5), (0, 1, 0), 0), np.array([[0, 1, 0]])))
        self.assertIsNone(project(((0, 1, 5), (0, 1, 0), 45), np.array([[np.nan, 1, 0]])))
        self.assertIsNotNone(project(((0, 5, 0), (0, 0, 0), 45), np.array([[0, 1, 0]])))
        with self.assertRaises(ValueError):
            summarize([{"label": "tight", "weight": -1}])
