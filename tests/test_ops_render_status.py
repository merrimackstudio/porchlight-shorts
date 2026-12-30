import json
import tempfile
import unittest
from pathlib import Path

from porchlight.ops.render_status import collect, load_snapshot, snapshot


class StatusTests(unittest.TestCase):
    def test_real_status_fixture_and_no_private_extra_fields(self):
        with tempfile.TemporaryDirectory() as d:
            root = Path(d) / "jobs"
            p = root / "job-one" / "frames-0001-0003"
            p.mkdir(parents=True)
            (p / "status.json").write_text(
                json.dumps(
                    {
                        "job_id": "job-one",
                        "state": "validated",
                        "frame_start": 1,
                        "frame_end": 3,
                        "frames_present": 3,
                        "secret": "do not expose",
                    }
                )
            )
            data = snapshot(root, "ps4")
            self.assertEqual(data["validated_chunks"], 1)
            self.assertNotIn("secret", data["recent_chunks"][0])
            out = Path(d) / "status.json"
            result = collect(root, out, ["false"])
            self.assertEqual(result["nodes"][1]["online"], False)
            self.assertEqual(load_snapshot(out)["schema"], 1)
            self.assertEqual(load_snapshot(root / "missing")["state"], "unavailable")
