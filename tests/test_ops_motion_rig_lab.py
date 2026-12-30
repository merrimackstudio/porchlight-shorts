import hashlib
import json
import math
import os
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

from porchlight.ops import motion_rig_lab as m

ROOT = Path(__file__).resolve().parents[1]
BLENDER = shutil.which("blender")


class RigTests(unittest.TestCase):
    def test_all_actions_fixed_lengths_and_continuity(self):
        for action in m.ACTIONS:
            c = m.build_clip(action)
            self.assertEqual(len(c["frames"]), 37)
            self.assertEqual(c["frames"][-1]["time_s"], 1.5)
            self.assertFalse(c["release_authorized"])
            before = None
            for f in c["frames"]:
                self.assertAlmostEqual(math.dist(f["root_m"], f["joint_m"]), 0.4, places=7)
                self.assertAlmostEqual(math.dist(f["joint_m"], f["end_m"]), 0.4, places=7)
                for k, start, end in (
                    ("upper_rotation_wxyz", "root_m", "joint_m"),
                    ("lower_rotation_wxyz", "joint_m", "end_m"),
                ):
                    self.assertAlmostEqual(m.length(f[k]), 1, places=8)
                    # Rotate Blender bone-local +Y by WXYZ quaternion.
                    w, x, y, z = f[k]
                    v = (2 * (x * y - w * z), 1 - 2 * (x * x + z * z), 2 * (y * z + w * x))
                    self.assertLess(math.dist(v, m.unit(m.sub(f[end], f[start]))), 1e-7)
                    if before:
                        self.assertGreaterEqual(m.dot(f[k], before[k]), 0)
                if f["planned_contact"]:
                    self.assertLess(f["planned_contact_error_m"], 1e-5)
                before = f

    def test_unreachable_target_and_fold(self):
        p = m.solve((0, 0, 0), (10, 0, 0), 0.6, 0.3, (0, 1, 0))
        self.assertGreater(p.clamp_error_m, 9.1 - 1e-6)
        self.assertAlmostEqual(math.dist(p.root, p.joint), 0.6, places=7)
        self.assertAlmostEqual(math.dist(p.joint, p.end), 0.3, places=7)
        folded = m.solve((0, 0, 0), (0, 0, 0), 0.6, 0.3, (1, 0, 0), previous=p)
        self.assertGreaterEqual(m.length(folded.end), 0.3)
        self.assertLess(m.length(folded.end), 0.300001)

    def test_degenerate_and_reflected_pole_continuity(self):
        p = m.solve((0, 0, 0), (0, 0.5, 0), 0.4, 0.4, (1, 0, 0))
        q = m.solve((0, 0, 0), (0, 0.5, 0), 0.4, 0.4, (0, 1, 0), previous=p)
        r = m.solve((0, 0, 0), (0, 0.5, 0), 0.4, 0.4, (-1, 0, 0), previous=q)
        self.assertTrue(q.pole_fallback)
        self.assertTrue(r.hemisphere_adjusted)
        self.assertLess(math.dist(p.joint, r.joint), 1e-9)

    def test_weighted_target_not_blended_joint(self):
        p = m.solve((0, 0, 0), (0.6, 0, 0), 0.4, 0.4, (0, 0, 1), weight=0.5, neutral=(0, 0.6, 0))
        self.assertEqual(p.target, (0.3, 0.3, 0.0))
        self.assertAlmostEqual(math.dist(p.root, p.joint), 0.4)
        with self.assertRaises(ValueError):
            m.solve((0, 0, 0), (1, 0, 0), 0.4, 0.4, (0, 1, 0), weight=0.5)

    def test_planted_foot_world_locked(self):
        c = m.build_clip("footstep")
        self.assertEqual(len(c["planned_contacts"]), 2)
        for interval in c["planned_contacts"]:
            rows = c["frames"][interval["start_frame"] - 1 : interval["end_frame"]]
            anchor = rows[0]["end_m"]
            for f in rows:
                self.assertLess(math.dist(anchor, f["end_m"]), 1e-7)
        self.assertGreater(max(f["end_m"][2] for f in c["frames"]), 0.1)

    def test_cli(self):
        with tempfile.TemporaryDirectory() as td:
            dest = Path(td) / "clip.json"
            env = dict(os.environ, PYTHONPATH=str(ROOT))
            p = subprocess.run(
                [
                    sys.executable,
                    "-m",
                    "porchlight.ops.motion_rig_lab",
                    "--action",
                    "carry",
                    "--output",
                    str(dest),
                ],
                env=env,
                capture_output=True,
                text=True,
            )
            self.assertEqual(p.returncode, 0, p.stderr)
            self.assertEqual(json.loads(dest.read_text())["schema"], m.SCHEMA)

    def test_invalid_inputs(self):
        for args in ((math.nan, 0.4), (-1, 0.4), (0.4, float("inf"))):
            with self.assertRaises(ValueError):
                m.solve((0, 0, 0), (1, 0, 0), *args, (0, 1, 0))
        with self.assertRaises(ValueError):
            m.build_clip("fake")


MAKE = """
import bpy,sys
bpy.ops.wm.read_factory_settings(use_empty=True)
a=bpy.data.armatures.new("Fixture")
ob=bpy.data.objects.new("Fixture",a)
bpy.context.collection.objects.link(ob)
bpy.context.view_layer.objects.active=ob
ob.select_set(True)
bpy.ops.object.mode_set(mode='EDIT')
u=a.edit_bones.new("Upper")
u.head=(0,0,0);u.tail=(0,.4,0)
l=a.edit_bones.new("Lower")
l.head=u.tail;l.tail=(0,.8,0);l.parent=u;l.use_connect=True
bpy.ops.object.mode_set(mode='OBJECT')
bpy.ops.wm.save_as_mainfile(filepath=sys.argv[-1])
"""


@unittest.skipUnless(BLENDER, "Optional Blender absent")
class BlenderBakeTest(unittest.TestCase):
    def test_native_pose_evaluated(self):
        with tempfile.TemporaryDirectory() as td:
            d = Path(td)
            source = d / "source.blend"
            dest = d / "baked.blend"
            plan = d / "plan.json"
            report = d / "report.json"
            builder = d / "build.py"
            builder.write_text(MAKE)
            plan.write_text(json.dumps(m.build_clip("footstep", duration=0.5)))

            def run(*a):
                p = subprocess.run(
                    [
                        BLENDER,
                        "-b",
                        "--disable-autoexec",
                        "--python-exit-code",
                        "1",
                        "-t",
                        "2",
                        *map(str, a),
                    ],
                    capture_output=True,
                    text=True,
                    timeout=180,
                )
                self.assertEqual(p.returncode, 0, p.stdout + p.stderr)

            run("-P", builder, "--", source)
            sha = hashlib.sha256(source.read_bytes()).hexdigest()
            run(
                source,
                "-P",
                ROOT / "tools/blender_motion_rig_lab.py",
                "--",
                "--clip",
                plan,
                "--rig",
                "Fixture",
                "--upper",
                "Upper",
                "--lower",
                "Lower",
                "--output",
                dest,
                "--report",
                report,
            )
            r = json.loads(report.read_text())
            self.assertEqual(r["source_sha256"], sha)
            self.assertEqual(hashlib.sha256(source.read_bytes()).hexdigest(), sha)
            self.assertEqual(r["output_sha256"], hashlib.sha256(dest.read_bytes()).hexdigest())
            self.assertEqual(len(r["frames"]), 13)
            self.assertLess(r["max_pose_error_m"], 1e-4)
            self.assertLess(max(f["joint_seam_error_m"] for f in r["frames"]), 1e-5)
            self.assertLess(max(f["mapped_contact_point_error_m"] or 0 for f in r["frames"]), 1e-4)
            self.assertTrue(all(abs(f["upper_length_m"] - 0.4) < 1e-5 for f in r["frames"]))
            self.assertFalse(r["release_authorized"])


if __name__ == "__main__":
    unittest.main()
