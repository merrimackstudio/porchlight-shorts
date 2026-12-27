"""Read a dated editorial slate and print a ranked, traceable plan. Offline only."""

import argparse
import json
from datetime import datetime
from pathlib import Path

from porchlight.trend_strategy import Pitch, Signal, prioritize

parser = argparse.ArgumentParser(description=__doc__)
parser.add_argument("board", type=Path)
args = parser.parse_args()
data = json.loads(args.board.read_text())
signals = [
    Signal(
        **{
            **item,
            "published": datetime.fromisoformat(item["published"]),
            "observed": datetime.fromisoformat(item["observed"]),
        }
    )
    for item in data["signals"]
]
pitches = [Pitch(**{**item, "props": tuple(item["props"])}) for item in data["pitches"]]
print(json.dumps(prioritize(pitches, signals, datetime.fromisoformat(data["observed_at"])), indent=2))
