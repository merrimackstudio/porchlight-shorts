import unittest

from porchlight.art.foil_contact import FoilProfile, PeelCue


class FoilContactTests(unittest.TestCase):
    def test_sealed_lips_and_open_center(self):
        p = FoilProfile()
        for x in range(p.nx + 1):
            self.assertAlmostEqual(p.lip(x, -1, 0)[1], p.lip(x, 1, 0)[1], places=7)
        i = p.nx // 2
        self.assertAlmostEqual(p.lip(i, 1, 1)[1] - p.lip(i, -1, 1)[1], 2 * p.spread)

    def test_side_edges_stay_joined(self):
        p = FoilProfile()
        for j in range(p.nz + 1):
            for i in (0, p.nx):
                for val in (0, 0.3, 0.8, 1):
                    self.assertEqual(p.point(i, j, -1, val), p.point(i, j, 1, val))

    def test_floor_remains_planted(self):
        p = FoilProfile()
        for i in range(p.nx + 1):
            self.assertEqual(p.point(i, 0, -1, 0), p.point(i, 0, -1, 1))

    def test_grasp_before_opening(self):
        cue = PeelCue()
        self.assertEqual(cue.sample(0), (0, 0))
        self.assertEqual(cue.sample(0.20), (1, 0))
        self.assertEqual(cue.sample(0.61), (1, 1))
        seq = [cue.sample(i / 100)[1] for i in range(101)]
        self.assertEqual(seq, sorted(seq))

    def test_invalid_inputs(self):
        with self.assertRaises(ValueError):
            FoilProfile(top=0)
        with self.assertRaises(ValueError):
            PeelCue(peel_start=0.1)
        with self.assertRaises(ValueError):
            FoilProfile().point(-1, 0, 1, 0)
        with self.assertRaises(ValueError):
            FoilProfile().lip(1, 1, 2)
