# Private content repurposing

Use a rights-cleared source that belongs to the creator or is authorized for editing; this tool does not retrieve external music or footage. Select actual story beat boundaries and context, rather than automatically chopping every long video into duplicates. A plan is an explicit private editorial work order.

```json
{"schema":1,"rights":"original","source_sha256":"<actual SHA-256>",
 "clips":[{"id":"reveal-teaser","kind":"teaser","start_s":11.0,"end_s":23.0,
 "title":"The reveal","editorial_reason":"Complete hook and surprise; no spoiler of finale",
 "framing":"fit","cover_s":3.0}]}
```

```bash
python -m porchlight.ops.repurpose check plan.json local-master.mp4
python -m porchlight.ops.repurpose render plan.json local-master.mp4 --out private-clips
```

The default vertical fit preserves the whole image. If a horizontal master needs a full-height reframing, supply `framing: crop`, `crop: [x,y,width,height]` in source pixels, and `caption_safe: true` after checking the actual framing. The clip is encoded and fully decoded, then its real cover frame and hash-based private receipt are saved. Clips, covers and metadata require separate creative/technical review and publishing authorization; nothing is automatically uploaded. No source music is retrieved or added.

Limits: the render does not automatically identify emotional hooks, guarantee safe crop, maintain lip-sync after dialogue changes, or establish rights. Use exact editorial beats; retain Part 1/2 continuity and the real next post time in platform metadata. Keep private media out of public Git commits.
