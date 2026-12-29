# Optional editorial interchange

Use the free, offline CLI after Story Lab, before approving a visual animatic and again
after a render. It does not generate voice, detect lip sync itself, infer retention, modify
the video, or publish content. The core adapters need only the existing Python runtime.

## Rhubarb Lip Sync to frame-aligned actor weights

The official [Rhubarb Lip Sync 1.14.0 release](https://github.com/DanielSWolf/rhubarb-lip-sync/releases/tag/v1.14.0)
is MIT licensed. The Linux x86_64 release was tested; no ARM64 binary is assumed or
verified. On an ARM64 render host, use a supported x86_64 workstation to produce the
small cue JSON locally and transfer only the authorized output, or retain the existing
PocketSphinx pipeline. Do not install unofficial binaries or upload private narration.

Download the matching official release, extract it and run:

~~~bash
./rhubarb --version
./rhubarb -f json -o role-line.json role-line.wav
# Optionally pass a file containing the exact original dialogue with -d:
./rhubarb -f json -d role-line.txt -o role-line.json role-line.wav
~~~

Use separate voice tracks for each role. Do not pass mixed audio or narrator tracks
to any actor. A manifest is relative to the cue files' directory; offsets and masks are
absolute seconds in the final edit, not timestamps relative to each cue. Example
for a ten-second fictional video whose cashier speaks from 2.0 to 3.2 seconds:

~~~json
{
  "fps": 24,
  "frames": 240,
  "roles": ["cashier", "visitor"],
  "tracks": [
    {
      "role": "cashier",
      "file": "role-line.json",
      "offset_seconds": 2.0,
      "speaking_windows": [[2.0, 3.2]]
    }
  ]
}
~~~

~~~bash
python -m porchlight.editorial_interop lip role-manifest.json > private-visemes.json
~~~

This validates the official A–H/X cue alphabet, finite ordered nonoverlapping intervals,
metadata duration and episode range, disjoint mask windows for each role, and explicit
on-screen cast. A role may have multiple nonoverlapping clips. Every output frame stores
nine weights in the declared alphabet order, summing to one; the weight is the portion
of the frame covered by each cue. X includes all explicit rests, masked-out audio and
 gaps. Silent roles' every frame stays X, even when another role talks. Mixed boundary
frames retain fractional rest rather than stretching short cues. There is no interpolation
across pauses and no automatic inference from amplitude or narration.

The output is an interchange contract, not an existing renderer input or a claim of
accurate pronunciation. Map A–H/X to your rig's mouth geometry using the
[Rhubarb mouth shapes reference](https://github.com/DanielSWolf/rhubarb-lip-sync#mouth-shapes).
The conversion cannot prove voice separation, phonetic correctness, expression, teeth
and tongue contact or visual synchronization. Review the original audio and rendered
mouths independently before release.

## Detected cuts, planned cuts, and optional OTIO

Install the tested optional dependencies in a **separate editorial environment** to avoid
altering the core renderer's pinned NumPy and Pillow environment:

~~~bash
python3.12 -m venv .editorial-venv
. .editorial-venv/bin/activate
python -m pip install 'scenedetect-headless==0.7.4' 'OpenTimelineIO==0.18.1'
scenedetect -i PRIVATE-VIDEO.mp4 -o private-cuts detect-content list-scenes
~~~

The [PySceneDetect](https://www.scenedetect.com/docs/latest/) detector proposes cuts;
thresholds vary by animation, lighting changes, fades and effects. Inspect actual video.
The CSV must contain Start Frame and End Frame and cover the supplied frame count; both
the optional Timecode List preamble and direct header are supported. Detector CSV
frame ranges are one-based inclusive; the adapter converts to zero-based half-open.
The planned shot file must use the latter convention, with a literal integer frame rate
and contiguous ranges spanning the actual edit. Example:

~~~json
{
  "fps": 24,
  "frames": 240,
  "shots": [
    {"id": "hook", "start_frame": 0, "end_frame": 48},
    {"id": "conflict", "start_frame": 48, "end_frame": 168},
    {"id": "payoff", "start_frame": 168, "end_frame": 240}
  ]
}
~~~

~~~bash
python -m porchlight.editorial_interop cuts private-plan.json private-cuts/PRIVATE-VIDEO-Scenes.csv
python -m porchlight.editorial_interop cuts private-plan.json private-cuts/PRIVATE-VIDEO-Scenes.csv \
  --tolerance-frames 1 --otio private-review.otio --media-name PRIVATE-VIDEO.mp4
~~~

The order-preserving one-to-one match maximizes matched cut boundaries, then
minimizes frame error. The report lists missing planned cuts, extra detected cuts,
offsets, and durations; differences are review prompts, not necessarily errors.
For example, a planned beat may encompass an intentional reaction insert. The first
frame is not counted as an edit. No media is modified or fetched, and the video is
not opened by this adapter, so independently verify FPS and frame count via ffprobe.

The [OpenTimelineIO](https://github.com/AcademySoftwareFoundation/OpenTimelineIO)
adapter optionally writes a native .otio timeline with source ranges referencing only
the local media basename; it verifies exact duration, clip count and source ranges on
round-trip. It does not copy media or expose a server URL. Put the named local master
beside the timeline when handing off to an editor. Optional dependency absence reports
a clear error; the JSON cut audit does not require OTIO. Only native integer-FPS cuts
are supported, not variable-frame-rate footage.

Keep all real script files, cue JSON, raw voice, media, scene exports and timelines
private. Do not commit content, source paths or credentials. These checks complement,
not replace, animation, story, rights and exact-release QA.

