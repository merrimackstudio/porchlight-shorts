"""Reusable cast identity profiles with shared articulated joint proportions."""

from dataclasses import dataclass


@dataclass(frozen=True)
class Rig:
    key: str
    scale: float
    skin: str
    jacket: str
    trim: str
    pants: str
    hair: str
    style: str
    shoe: str


RIGS = {
    "mira": Rig("mira", 1, "ffb47f", "ed3344", "ffaf35", "313264", "44203a", "courier", "ed3344"),
    "pip": Rig("pip", 0.82, "ed975e", "349dff", "6beae7", "283059", "44203a", "spikes", "349dff"),
    "nova": Rig("nova", 0.79, "a56846", "efba3d", "7745ad", "554270", "39243d", "braids", "7745ad"),
    "father": Rig("father", 1.09, "855139", "285780", "c4e4c9", "2a3048", "2c2632", "swept", "2a3048"),
    "mother": Rig("mother", 1.02, "ba8057", "277b6e", "eea6b5", "4b3a54", "4f2f37", "bun", "eea6b5"),
}


def rig_profile(key, pip=False):
    return RIGS[key if key is not None else "pip" if pip else "mira"]
