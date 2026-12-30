import hashlib
import json
import shutil
import subprocess
import sys
import tempfile
import unittest
import wave
from pathlib import Path

from porchlight.ops.lip_sync_lab import VISEMES, LipSyncError, compile_manifest

SR = 48000


def write_json(path, data):
    path.write_text(json.dumps(data), encoding="utf-8")
    return hashlib.sha256(path.read_bytes()).hexdigest()


def fixture(base, role, kind, offset, shape=None):
    # Silent synthetic audio bytes prove transport/time basis only, not recognition quality.
    stem = base / f"{role}.wav"
    with wave.open(str(stem), "wb") as w:
        w.setparams((1, 2, SR, SR, "NONE", "not compressed"))
        w.writeframes(b"\x00\x00" * SR)
    sha = hashlib.sha256(stem.read_bytes()).hexdigest()
    doc = (
        {
            "metadata": {"duration": 1.0},
            "mouthCues": [
                {"start": 0, "end": 0.5, "value": shape or "D"},
                {"start": 0.5, "end": 1, "value": "X"},
            ],
        }
        if kind == "rhubarb"
        else {
            "words": [
                {"text": "Hello", "type": "word", "start": 0.25, "end": 0.5},
                {"text": " ", "type": "spacing", "start": 0.5, "end": 0.6},
                {"text": "again", "type": "word", "start": 0.6, "end": 0.9},
            ]
        }
    )
    alignment = f"{role}.json"
    align_sha = write_json(base / alignment, doc)
    return dict(
        role=role,
        cue_id=f"cue-{role}",
        voice_id=f"voice-{role}",
        kind="original_speech",
        approved=True,
        approval_ref="fixture-only",
        rights_ref="synthetic-test-source",
        alignment_ref="fixture-not-recognized",
        stem_sha256=sha,
        alignment_stem_sha256=sha,
        stem_file=stem.name,
        offset_samples=offset,
        alignment_kind=kind,
        alignment_file=alignment,
        alignment_sha256=align_sha,
    )


class LipSyncLabTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.base = Path(self.temp.name)
        self.manifest = dict(
            fps=24,
            frames=48,
            sample_rate=SR,
            roles=["Maya", "Leo"],
            tracks=[
                fixture(self.base, "Maya", "rhubarb", 0),
                fixture(self.base, "Leo", "provider_words", SR),
            ],
            face_events=[
                dict(
                    role="Maya",
                    channel="blink_left",
                    start_frame=1,
                    peak_frame=2,
                    end_frame=4,
                    peak_weight=1,
                    direction_ref="blink action",
                ),
                dict(
                    role="Leo",
                    channel="brow_raise",
                    start_frame=25,
                    peak_frame=28,
                    end_frame=32,
                    peak_weight=0.7,
                    direction_ref="reaction",
                ),
            ],
        )

    def tearDown(self):
        self.temp.cleanup()

    def compile(self):
        return compile_manifest(self.manifest, self.base)

    def rewrite(self, index, doc):
        t = self.manifest["tracks"][index]
        t["alignment_sha256"] = write_json(self.base / t["alignment_file"], doc)

    def test_real_cue_occupancy_and_silence(self):
        r = self.compile()
        self.assertEqual(r["format"], "porchlight-viseme-weights/1")
        self.assertEqual(r["fps"], 24)
        maya = r["role_weights"]["Maya"]
        self.assertEqual(len(maya), 48)
        self.assertEqual(maya[0][VISEMES.index("D")], 1)
        self.assertEqual(maya[12][-1], 1)
        self.assertTrue(all(abs(sum(row) - 1) < 1e-9 for row in maya))
        self.assertEqual(maya[-1][-1], 1)
        self.assertFalse(r["phoneme_timing_verified"])

    def test_word_only_does_not_invent_phonemes(self):
        r = self.compile()
        leo = r["role_weights"]["Leo"]
        self.assertTrue(all(row[-1] == 1 and sum(row[:-1]) == 0 for row in leo))
        self.assertEqual(r["word_activity"]["Leo"][30], 1)
        self.assertEqual(r["word_activity"]["Leo"][35], 1)
        self.assertEqual(r["word_activity"]["Leo"][36], 0)
        self.assertEqual(len(r["word_events"]["Leo"]), 2)
        self.assertEqual(r["word_only_tracks"], ["cue-Leo"])
        self.assertFalse(r["naturalness_verified"])
        self.assertFalse(r["publication_authorized"])

    def test_face_animation_independent(self):
        r = self.compile()
        self.assertEqual(r["face_channels"]["Maya"]["blink_left"][2], 1)
        self.assertEqual(r["role_weights"]["Maya"][2][VISEMES.index("D")], 1)
        self.assertEqual(r["face_channels"]["Leo"]["brow_raise"][28], 0.7)
        self.assertEqual(r["role_weights"]["Leo"][28][-1], 1)

    def test_fractional_boundary(self):
        self.rewrite(
            0, {"metadata": {"duration": 1}, "mouthCues": [{"start": 0.02, "end": 0.04, "value": "B"}]}
        )
        r = self.compile()
        row = r["role_weights"]["Maya"][0]
        self.assertAlmostEqual(row[VISEMES.index("B")], 0.48)
        self.assertAlmostEqual(row[-1], 0.52)

    def test_reject_unapproved_hash_or_wrong_stem_binding(self):
        t = self.manifest["tracks"][0]
        t["approved"] = False
        with self.assertRaisesRegex(LipSyncError, "approved"):
            self.compile()
        t["approved"] = True
        t["alignment_stem_sha256"] = "a" * 64
        with self.assertRaisesRegex(LipSyncError, "not bound"):
            self.compile()
        t["alignment_stem_sha256"] = t["stem_sha256"]
        t["alignment_sha256"] = "a" * 64
        with self.assertRaisesRegex(LipSyncError, "SHA-256"):
            self.compile()

    def test_reject_alignment_overlap_or_invalid_shape(self):
        self.rewrite(
            0,
            {
                "metadata": {"duration": 1},
                "mouthCues": [
                    {"start": 0, "end": 0.6, "value": "D"},
                    {"start": 0.5, "end": 0.9, "value": "A"},
                ],
            },
        )
        with self.assertRaisesRegex(LipSyncError, "nonoverlapping"):
            self.compile()
        self.rewrite(
            0, {"metadata": {"duration": 1}, "mouthCues": [{"start": 0, "end": 0.5, "value": "Z"}]}
        )
        with self.assertRaisesRegex(LipSyncError, "A–H/X"):
            self.compile()

    def test_reject_unmatched_duration(self):
        self.rewrite(
            0, {"metadata": {"duration": 0.5}, "mouthCues": [{"start": 0, "end": 0.5, "value": "D"}]}
        )
        with self.assertRaisesRegex(LipSyncError, "duration disagrees"):
            self.compile()

    def test_timeline_and_voice_rules(self):
        self.manifest["tracks"][1]["offset_samples"] = SR + 1
        with self.assertRaisesRegex(LipSyncError, "beyond"):
            self.compile()
        self.manifest["tracks"][1]["offset_samples"] = SR
        self.manifest["tracks"][1]["voice_id"] = "voice-Maya"
        with self.assertRaisesRegex(LipSyncError, "distinct voice"):
            self.compile()

    def test_cli_refuses_overwrite(self):
        mf = self.base / "manifest.json"
        write_json(mf, self.manifest)
        dst = self.base / "curves.json"
        cmd = [sys.executable, "-B", "-m", "porchlight.ops.lip_sync_lab", str(mf), "--output", str(dst)]
        result = subprocess.run(cmd, capture_output=True, text=True, check=True)
        self.assertEqual(json.loads(result.stdout)["frames"], 48)
        original = dst.read_bytes()
        result = subprocess.run(cmd, capture_output=True, text=True)
        self.assertNotEqual(result.returncode, 0)
        self.assertEqual(dst.read_bytes(), original)

    @unittest.skipUnless(shutil.which("blender"), "native Blender not installed")
    def test_native_blender_shape_key_bake(self):
        # Exercise actual Blender shape keys, evaluate keyed values and reopen saved native file.
        report = self.base / "curves.json"
        write_json(report, self.compile())
        blend = self.base / "fixture.blend"
        root = Path(__file__).resolve().parents[1]
        script = self.base / "verify_blender.py"
        script.write_text(
            f"""import sys,json,bpy\nsys.path.insert(0,{str(root)!r})\nfrom porchlight.ops.lip_sync_lab import bake_blender,VISEMES\nr=json.load(open({str(report)!r}))\nscene=bpy.context.scene\nscene.render.fps=24;scene.render.fps_base=1;scene.frame_start=1;scene.frame_end=48\nbindings={{}}\nfor role in r['role_weights']:\n    mesh=bpy.data.meshes.new(role);mesh.from_pydata([(0,0,0),(1,0,0),(0,1,0)],[],[(0,1,2)]);obj=bpy.data.objects.new(role,mesh);scene.collection.objects.link(obj)\n    obj.shape_key_add(name='Basis');vis={{v:'Viseme_'+v for v in VISEMES}};face={{'blink_left':'Blink'}} if role=='Maya' else {{'brow_raise':'Brow'}}\n    for name in list(vis.values())+list(face.values())+['WordActivity']:\n        key=obj.shape_key_add(name=name);key.data[0].co.z=0.1\n    bindings[role]={{'object':obj.name,'visemes':vis,'face':face,'word_activity':'WordActivity'}}\nresult=bake_blender(r,bindings)\nassert result['native_keyframes']=={{'Maya':528,'Leo':528}},result\nscene.frame_set(3);maya=bpy.data.objects['Maya'].data.shape_keys.key_blocks\nassert abs(maya['Viseme_D'].value-1)<1e-6 and abs(maya['Blink'].value-1)<1e-6\nscene.frame_set(31);leo=bpy.data.objects['Leo'].data.shape_keys.key_blocks\nassert abs(leo['WordActivity'].value-1)<1e-6 and abs(leo['Viseme_X'].value-1)<1e-6\nbpy.ops.wm.save_as_mainfile(filepath={str(blend)!r})\nbpy.ops.wm.open_mainfile(filepath={str(blend)!r})\nscene=bpy.context.scene;scene.frame_set(3);maya=bpy.data.objects['Maya'].data.shape_keys.key_blocks\nassert abs(maya['Viseme_D'].value-1)<1e-6 and abs(maya['Blink'].value-1)<1e-6\nprint('NATIVE_BLEND_BAKE_OK')\n"""
        )
        result = subprocess.run(
            ["blender", "-b", "--factory-startup", "--python-exit-code", "1", "--python", str(script)],
            capture_output=True,
            text=True,
            timeout=120,
        )
        self.assertEqual(result.returncode, 0, result.stdout[-2500:] + result.stderr[-2500:])
        self.assertIn("NATIVE_BLEND_BAKE_OK", result.stdout)
        self.assertTrue(blend.is_file())


if __name__ == "__main__":
    unittest.main()
