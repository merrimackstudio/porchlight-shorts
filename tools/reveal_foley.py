"""Original procedural Foley, synchronized with the Mystery Button scene.

No external samples or music are used. Render at 48 kHz for video editing.
"""

import math
import random
import struct
import sys
import wave

RATE = 48000
DURATION = 6.5


def render(path):
    rng = random.Random(80)
    signal = [0.0] * int(DURATION * RATE)

    def event(at, duration, gain, tone, decay, noise):
        for j in range(int(duration * RATE)):
            i = int(at * RATE) + j
            if i >= len(signal):
                break
            t = j / RATE
            env = min(1, t / 0.005) * math.exp(-decay * t) * min(1, (duration - t) / 0.02)
            freq = tone(t) if callable(tone) else tone
            signal[i] += (
                gain * env * ((1 - noise) * math.sin(math.tau * freq * t) + noise * rng.uniform(-1, 1))
            )

    # The sidewalk steps land only at the actual planted-foot contacts.
    for t in (0.9, 1.55, 2.2, 2.85):
        event(t, 0.13, 0.20, 83, 19, 0.58)
        event(t + 0.024, 0.08, 0.12, 175, 34, 0.74)
    event(3.67, 0.10, 0.31, 410, 53, 0.65)
    event(3.72, 0.18, 0.19, 133, 17, 0.62)
    event(4.24, 0.10, 0.23, 250, 31, 0.57)
    event(4.31, 0.42, 0.23, lambda t: 660 - 500 * t, 8, 0.08)
    event(4.49, 0.26, 0.12, lambda t: 295 + 140 * t, 12, 0.12)
    event(4.82, 0.13, 0.13, 185, 22, 0.46)
    # Soft fabric rustle as the actor recoils.
    event(4.46, 0.20, 0.09, 115, 14, 0.81)
    with wave.open(path, "wb") as f:
        f.setnchannels(1)
        f.setsampwidth(2)
        f.setframerate(RATE)
        f.writeframes(b"".join(struct.pack("<h", int(max(-1, min(1, x)) * 32767)) for x in signal))


if __name__ == "__main__":
    render(sys.argv[1])
