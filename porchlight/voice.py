"""Local English TTS and acoustic word alignment. No interpolated timestamps."""

import re
import subprocess
import wave

import numpy as np
from pocketsphinx import Decoder

from .models import Phone, Story, Word, dump, read

CREDIT = (
    "AI narration generated with Kyutai Pocket TTS using the Alba MacKenna voice reference "
    "(synthesized and edited). https://huggingface.co/kyutai/pocket-tts-without-voice-cloning "
    "and https://huggingface.co/kyutai/tts-voices • CC BY 4.0 https://creativecommons.org/licenses/by/4.0/"
)


def align(raw: np.ndarray, line: str, rate: int, decoder: Decoder, phones=None):
    tokens = line.split()
    normalized = [re.sub(r"[^a-z']", "", t.lower().replace("’", "'")).strip("'") for t in tokens]
    unknown = [
        t
        for t, w in zip(tokens, normalized)
        if not w or not decoder.lookup_word(w) or re.search(r"\d", t)
    ]
    if unknown:
        raise ValueError(
            "Use dictionary words, expand numbers and spell names phonetically: " + ", ".join(unknown)
        )
    data = subprocess.run(
        [
            "ffmpeg",
            "-v",
            "error",
            "-f",
            "s16le",
            "-ar",
            str(rate),
            "-i",
            "-",
            "-ar",
            "16000",
            "-f",
            "s16le",
            "-",
        ],
        input=raw.tobytes(),
        stdout=subprocess.PIPE,
        check=True,
    ).stdout
    decoder.set_align_text(" ".join(normalized))
    decoder.start_utt()
    decoder.process_raw(data, False, True)
    decoder.end_utt()
    segs = [s for s in (decoder.seg() or []) if not s.word.startswith(("<", "["))]
    if [s.word.split("(")[0] for s in segs] != normalized:
        raise ValueError(f"Acoustic alignment incomplete for {line!r}. Please rephrase.")
    marks = [
        Word(text=w, start=s.start_frame / 100, end=(s.end_frame + 1) / 100)
        for w, s in zip(tokens, segs)
    ]
    if phones is not None:
        decoder.set_alignment()
        decoder.start_utt()
        decoder.process_raw(data, False, True)
        decoder.end_utt()
        for word in decoder.get_alignment():
            if word.name.startswith(("<", "[")):
                continue
            for phone in word:
                if phone.duration > 0:
                    phones.append(
                        Phone(
                            phone=phone.name,
                            start=phone.start / 100,
                            end=(phone.start + phone.duration) / 100,
                        )
                    )
        if not phones:
            raise ValueError("No phone alignment for dialogue")
    return marks


def synthesize(ctx):
    import torch
    from pocket_tts import TTSModel

    torch.set_num_threads(3)
    model = TTSModel.load_model(language="english")
    speaker = model.get_state_for_audio_prompt("alba")
    rate = model.sample_rate

    def say(line, index):
        torch.manual_seed(12 + index)
        x = model.generate_audio(speaker, line).numpy().flatten()
        if not np.isfinite(x).all() or np.max(np.abs(x)) < 0.01:
            raise ValueError("Bad speech waveform")
        return np.rint(x * (25700 / np.max(np.abs(x)))).astype("<i2")

    track(ctx, rate, say)


def track(ctx, rate, say):
    story = Story.model_validate(read(ctx.dir / "script.json"))
    decoder = Decoder(lm=None, loglevel="ERROR")
    clips = []
    timing = []
    total = 0
    for i, b in enumerate(story.beats):
        samples = say(b.line, i)
        phones = [] if b.speaker != "narrator" else None
        marks = align(samples, b.line, rate, decoder, phones)
        # Keep space for breaths but remove arbitrary model padding.
        begin = max(0, round((marks[0].start - 0.075) * rate))
        end = min(len(samples), round((marks[-1].end + 0.10) * rate))
        clip = samples[begin:end].copy()
        for arr in (clip, clip[::-1]):
            arr[:120] = (arr[:120] * np.linspace(0, 1, 120)).astype("<i2")
        clip = np.pad(clip, (0, round(b.tail * rate)))
        for w in marks:
            w.start = round(w.start + (total - begin) / rate, 4)
            w.end = round(w.end + (total - begin) / rate, 4)
        cue_rows = []
        for phone in phones or []:
            start = max(total / rate, phone.start + (total - begin) / rate)
            finish = min((total + len(clip)) / rate, phone.end + (total - begin) / rate)
            if finish > start:
                cue_rows.append(
                    Phone(phone=phone.phone, start=round(start, 4), end=round(finish, 4)).model_dump()
                )
        timing.append(
            dict(
                start=total / rate,
                end=(total + len(clip)) / rate,
                words=[w.model_dump() for w in marks],
                phones=cue_rows,
            )
        )
        total += len(clip)
        clips.append(clip)
    with wave.open(str(ctx.dir / "narration.wav"), "wb") as f:
        f.setparams((1, 2, rate, 0, "NONE", "NONE"))
        f.writeframes(np.concatenate(clips).tobytes())
    dump(ctx.dir / "timing.json", timing)

    def stamp(t):
        s, ms = divmod(round(t * 1000), 1000)
        return f"{s // 3600:02}:{(s // 60) % 60:02}:{s % 60:02},{ms:03}"

    (ctx.dir / "words.srt").write_text(
        "\n".join(
            f"{i}\n{stamp(w['start'])} --> {stamp(w['end'])}\n{w['text']}\n"
            for i, w in enumerate([w for row in timing for w in row["words"]], 1)
        ),
        encoding="utf8",
    )
