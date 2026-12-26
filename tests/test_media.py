import subprocess
import wave
from pathlib import Path
from types import SimpleNamespace

import numpy as np

from porchlight.art.director import stage
from porchlight.art.engine import Renderer
from porchlight.art.type import SAFE
from porchlight.models import Seed, Settings, dump, read
from porchlight.render import draw, render
from porchlight.storyboard import SHOTS, board

from .test_queue import Scratch


class Media(Scratch):
    def setUp(self):
        super().setUp()
        self.ctx = SimpleNamespace(
            cfg=Settings(width=270, height=480, fps=12), dir=self.cfg.state, progress=lambda i, n: None
        )
        self.story = Seed.model_validate(read(Path("stories/01-tip.json"))).story
        dump(self.ctx.dir / "script.json", self.story)
        times = []
        for i, b in enumerate(self.story.beats):
            tokens = b.line.split()
            times.append(
                {
                    "start": i,
                    "end": i + 1,
                    "words": [
                        {"text": token, "start": i + j / len(tokens), "end": i + (j + 1) / len(tokens)}
                        for j, token in enumerate(tokens)
                    ],
                }
            )
        dump(self.ctx.dir / "timing.json", times)
        board(self.ctx)

    def test_all_directions_construct(self):
        for kind in SHOTS:
            with self.subTest(kind=kind):
                s = stage(kind, 0.6, 1.0, 2.0)
                self.assertGreater(len(s.objects), 100)
                self.assertTrue(np.isfinite(np.asarray(s.objects)).all())

    def test_visuals(self):
        eng = Renderer(270, 480)
        self.addCleanup(eng.close)
        b = read(self.ctx.dir / "board.json")
        left, top, right, bottom = SAFE
        signatures = []
        for i in range(len(self.story.beats)):
            image, boxes = draw(eng, b, i + 0.47)
            self.assertTrue(boxes)
            for x, y, u, v in boxes:
                self.assertTrue(left <= x < u <= right and top <= y < v <= bottom)
            self.assertGreater(np.array(image).std(), 28)
            signatures.append(image.tobytes()[:81000])
        self.assertEqual(len(set(signatures)), len(signatures))

    def test_encode_with_synthetic_silence_fixture(self):
        # Two shots, exactly two seconds. No TTS downloads or YouTube access.
        p = self.ctx.dir
        data = read(p / "board.json")
        data["scenes"] = data["scenes"][:2]
        dump(p / "board.json", data)
        with wave.open(str(p / "narration.wav"), "wb") as f:
            f.setparams((1, 2, 24000, 0, "NONE", "NONE"))
            f.writeframes(bytes(96000))
        render(self.ctx)
        self.assertEqual(read(p / "layout.json")["frames"], 24)
        self.assertTrue((p / "poster.jpg").read_bytes().startswith(b"\xff\xd8"))
        subprocess.run(
            ["ffmpeg", "-v", "error", "-xerror", "-i", str(p / "preview.webm"), "-f", "null", "-"],
            check=True,
        )
        subprocess.run(
            ["ffmpeg", "-v", "error", "-xerror", "-i", str(p / "short.mp4"), "-f", "null", "-"],
            check=True,
        )
