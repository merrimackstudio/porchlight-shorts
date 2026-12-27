from .models import Scene, Story, dump, read

SHOTS = {
    "tip": "Fast push to Mira holding a pizza outside the shop. Her eyes widen.",
    "run": "Track the courier on foot from the pizza shop, box in hand.",
    "lot": "Over her shoulder to a fenced empty plot.",
    "receipt": "Insert a printed delivery slip with the script's note.",
    "door": "A single red door pops up on the otherwise empty lot.",
    "knock": "Side angle. Mira taps the freestanding door twice.",
    "build": "Wide pullback. The house builds in sections. Lights click on.",
    "welcome": "The front door swings open and Pip waves from the house.",
    "bike": "Close arc around Pip's mint bicycle.",
    "siblings": "Mira and her little brother lean together, smiling.",
    "home": "Crane back from the siblings to their finished house.",
    "town": "High angle establishing shot of the town street.",
    "portrait": "Pensive closeup of Mira at the shop.",
    "shop": "Wide view of the pizza shop and its neon sign.",
    "key": "Pip presents a gold house key.",
    "window": "A house window flashes a light signal.",
    "mailbox_open": "Nova opens a mysterious turquoise mailbox and sees a gold ring.",
    "ring_reveal": "Insert of the ring with its distinctive scratched band.",
    "fair_arrival": "Nova and her father arrive at the colorful neighborhood fair.",
    "ring_roll": "Ground-level camera follows the ring as it rolls toward the lemonade stand.",
    "ring_rescue": "Nova crouches on planted feet, reaches and picks the ring up.",
    "ring_return": "Nova carefully returns the ring to her father, shared grip in the middle.",
    "proposal": "Father lowers himself and offers the ring to mother; she reacts.",
    "mailbox_empty": "A closing insert shows the empty open mailbox.",
    "exchange": "Mira gently passes a small wrapped box to Pip; hold the shared grip for a beat.",
}


def board(ctx):
    story = Story.model_validate(read(ctx.dir / "script.json"))
    times = read(ctx.dir / "timing.json")
    shots = [
        Scene(**beat.model_dump(), **time, direction=SHOTS[beat.shot])
        for beat, time in zip(story.beats, times, strict=True)
    ]
    dump(
        ctx.dir / "board.json",
        dict(
            style=ctx.cfg.style,
            animation_engine=ctx.cfg.animation_engine,
            note=story.note,
            series=ctx.cfg.series,
            scenes=[shot.model_dump() for shot in shots],
        ),
    )
