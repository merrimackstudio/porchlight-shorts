"""Populate and check the exact non-cloning files used for the pilot."""

from pathlib import Path

from .models import sha

REPO = "kyutai/pocket-tts-without-voice-cloning"
WEIGHTS = "a7056f505a4a8ca72d8b5fb1440071d6f1a35739"
ASSETS = (
    (
        "tokenizer.json",
        "00eac05ed3d16bdc3f6b5d598874019c34a89214",
        "f498428e1eafee50492f7be13dc9bfafcfc12e508cd0eb1b01c92ecd5d8c6687",
    ),
    ("model.safetensors", WEIGHTS, "4c56cbd171c63e8a26ea61f5d48b8a0cd8f3c51f4652c0ab9a19bfcced8c931d"),
    (
        "embeddings/alba.safetensors",
        WEIGHTS,
        "5850f417028fb2bf6de31e5e395e56ee7a21ac0e52ef31aebd4a6a2847d72e9c",
    ),
)


def populate():
    from huggingface_hub import hf_hub_download

    for name, rev, expected in ASSETS:
        path = hf_hub_download(REPO, "languages/english/" + name, revision=rev, token=False)
        if sha(Path(path)) != expected:
            raise ValueError("Unexpected speech asset: " + name)
        print("Verified", name, flush=True)


if __name__ == "__main__":
    populate()
