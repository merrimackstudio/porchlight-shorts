import unittest

from porchlight.art.prop_stage import ramp, reveal


class RevealTests(unittest.TestCase):
    def test_latch_precedes_lid(self):
        self.assertEqual(reveal(3.38).press, 0)
        self.assertEqual(reveal(3.69).press, 1)
        self.assertEqual(reveal(3.69).lid_angle, 0)

    def test_lid_clearance_before_toy(self):
        self.assertEqual(reveal(4.24).rise, 0)
        self.assertGreater(reveal(4.25).lid_angle, 1.8)

    def test_reaction_follows_reveal(self):
        self.assertEqual(reveal(4.24).reaction, 0)
        self.assertGreater(reveal(4.54).reaction, 0.9)

    def test_end_settled(self):
        p = reveal(6.5)
        self.assertEqual((p.press, p.release, p.rise, p.wobble), (0, 1, 1, 0))

    def test_continuous(self):
        prev = reveal(0)
        for i in range(1, 6501):
            nxt = reveal(i / 1000)
            for a, b in zip(prev.__dict__.values(), nxt.__dict__.values()):
                self.assertLess(abs(a - b), 0.03)
            prev = nxt

    def test_invalid_ramp(self):
        with self.assertRaises(ValueError):
            ramp(0, 1, 1)
