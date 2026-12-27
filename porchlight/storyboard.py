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
    "bus_stop": "Nova arrives at the original neighborhood bus shelter, looking concerned.",
    "town_search": "Nova scans the street with her hand lifted to shade her eyes.",
    "town_ask": "Nova asks Mira a question; Mira watches and listens before answering.",
    "town_point": "Mira gestures toward a clue; Nova follows her lead with her eyes.",
    "town_reunion": "Nova walks toward Pip as both react with relief.",
    "vip_hook": "Pip reveals the VIP desk at a public bus stop as Nova approaches.",
    "vip_price": "Close framing on the price sign and gleeful cashier; the price changes.",
    "vip_objection": "Nova protests the absurd fee and Pip listens.",
    "vip_pitch": "Pip points toward his exclusive bench; Nova gives him a skeptical look.",
    "vip_pizza": "Mira approaches with a pizza delivery and Pip explains his fee.",
    "vip_water": "Pip sells bottled water from a stand beside the fountain.",
    "vip_queue": "The business attracts a line of bewildered customers.",
    "vip_arrival": "An original yellow bus rolls in and its doors part.",
    "vip_departure": "The bus closes its doors and pulls away as Pip and Nova react.",
    "vip_stranded": "Nova and Pip watch the bus disappear, stranded.",
    "vip_phone": "Pip points at his phone beside another outrageous price.",
    "vip_payoff": "Nova demands her money back as her brother recoils.",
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
