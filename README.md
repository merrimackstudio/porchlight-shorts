# Porchlight Shorts

A local Python studio for original, Roblox-inspired town stories. A pizza courier arrives at an empty plot. Her instructions say to knock twice. The pilot, **The Tip**, builds its town, characters and camera moves from code, speaks the script, times each word and produces a 9:16 MP4 for review.

The series is **Lantern Lane**. All 3D geometry is original. This is an independent animation project with no Roblox assets, game capture or affiliation. English is the supported narration language.

**What works locally** includes a queue, two writing modes, CPU narration, forced alignment, a headless 3D renderer, caption compositing, sound effects, technical checks, cost records and a review dashboard. Live upload and reporting require your own Google authorization. There is no background upload. A generation worker stops at review.

## Run the pilot

Use Linux or WSL2 with Python 3.12, FFmpeg with libx264, libvpx-vp9 and libopus, EGL and Mesa. Allow several GB for the Python environment and CPU model. The renderer can use software OpenGL. Start in the checkout root so the relative paths resolve.

~~~bash
git clone https://github.com/merrimackstudio/porchlight-shorts.git
cd porchlight-shorts
sudo apt-get update
sudo apt-get install -y ffmpeg libegl1 libegl-mesa0 libgl1-mesa-dri libportaudio2 python3.12-venv build-essential cmake
python3.12 -m venv .venv
. .venv/bin/activate
python -m pip install --upgrade pip
python -m pip install --index-url https://download.pytorch.org/whl/cpu torch==2.16.0
python -m pip install -e '.[voice,test]'
porchlight run --dry-run
python -m porchlight.cache
HF_HUB_OFFLINE=1 porchlight run --seed the-tip
porchlight serve
~~~

Open [the local review desk](http://127.0.0.1:8787). The first run of the cache helper verifies about 225 MB of public, non-cloning English assets. Subsequent runs can stay offline with the editor and local trends. If a PyTorch CPU wheel is unavailable for your machine, use the [official installer](https://pytorch.org/get-started/locally/) for your platform. The tested host was Linux x86-64.

The player uses the master MP4 when supported and a 540 × 960 WebM review copy otherwise. Select a story beat to jump to that line. Only the master is eligible for upload.

The dashboard's **New** button enqueues work. Run `porchlight worker` in a second terminal for queued jobs. A standalone `porchlight run` includes its own worker. Use only one worker per state directory. For a private server, connect through an SSH port forward to the loopback port. There is no public login system.

### Docker

~~~bash
docker compose up --build -d
docker compose exec worker python -m porchlight.cache
docker compose exec dashboard porchlight run --dry-run
docker compose exec dashboard porchlight enqueue --seed the-tip
docker compose logs -f worker
~~~

The dashboard and worker share named volumes. Both run as a non-root user. The default container dashboard binds the host port to loopback and has no credentials. To export the MP4, use the dashboard download link. Use the native setup for OAuth and for a local Ollama server. Docker Engine and Compose suffice.

## Make a new episode

1. Add a JSON brief under **stories/**. Copy the structure of **02-window.json** for generated scripts, or include an edited story as in **01-tip.json**. Choose a unique slug and idea. Keep the facts and rights notes current. Each declared real-world claim must be matched verbatim by a source's supports list. A human should check the actual source. Fiction is labeled in the evidence record.
2. Edit **stories/trends.txt** to suggest topics, one line per theme. To compare with recent public titles, enable the YouTube Data API in your own project and select **youtube** for trends in **porchlight.toml**. Provide YOUTUBE_API_KEY through your environment. This uses a US short-duration search sample from the last two weeks. It cannot establish an authoritative ranking of Shorts. Titles stay in memory and never go to the writer.
3. Keep **editor** for a fully art-directed cut. For automatic original scripts from short briefs, run [Ollama](https://ollama.com/) locally, pull **qwen3:4b** and set **script_engine** to **ollama**. The model must return a structured script using the available actions. Read **docs/DESIGN.md** before adding new plots. A model can invent an action or write awkward dialogue. Check the finished cut against the brief.
4. Queue the next eligible episode. Slugs, near-duplicate ideas, reused hooks and duplicate shot orders are checked. The bundled editorial pilot is deliberately used once. Exhausting the brief list stops production. A failed job is resumable and continues to reserve its topic.
5. Review the MP4, word timings, sources, shot list and estimated costs. The **Release** tab can simulate an upload. See [YouTube setup](docs/YOUTUBE.md) for live scheduling. After publication use **Next cut** for the channel's reports. Save your own topic priority, hook direction, lighting and staging notes for the next job. A saved direction applies to newly queued jobs. Edited scripts keep their text.

~~~bash
porchlight list
porchlight enqueue
porchlight worker --once
porchlight resume JOB_ID
porchlight check JOB_ID
~~~

The one-shot worker drains pending jobs and retries before exiting. Run the enqueue command from a scheduler if desired. No repeating schedule is installed. Planned runs with the dry-run flag make no API calls, generate no video and reserve no topic.

### Story Lab: plan before rendering

Develop an original narrative using [Story Lab](docs/STORY_LAB.md). Validate the first
two seconds, causal escalation, character dialogue and physical actions, continuity,
paired-episode payoff, runtime and potential duplicates against your private script slate.
The timed animatic work order is review-only; it is not a rendered asset or release approval.

~~~bash
python -m porchlight.story_lab check docs/story-plan-example.json
python -m porchlight.story_lab animatic docs/story-plan-example.json
~~~

For optional per-character Rhubarb lip cue interchange and actual-cut review, see
[Editorial interchange](docs/EDITORIAL_INTEROP.md). These tools do not change the
existing renderer or publish content.

## Design and architecture

| Stage | Replaceable module | Main output |
| --- | --- | --- |
| 1 | topics | Original seed selected by priority, theme match and novelty |
| 2 | research | Cast, prior related plots, source notes and claim coverage |
| 3 | writing | Edited or locally generated story with short opening line |
| 4 | voice | Pocket TTS audio, PocketSphinx acoustic timings and word SRT |
| 5 | storyboard | Timed shots with staging, dialogue and camera direction |
| 6 | render and art | 1080 × 1920 H.264/AAC, animated text, foley and layout log |
| 7 | quality | FFprobe measurements, decoded-frame checks and review digest |
| 8 | youtube | Owner-authorized resumable transfer, privacy and optional release time |
| 9 | analytics | On-demand reports and creator-directed notes for the next episode |

The first seven steps have a common context and an ordered registry in **queue.py**. Replace a step by passing a new Step tuple to Queue. Each step declares its output files. The last two modules are separate on purpose because they operate on a real channel. Mocked requests test them without connecting to Google.

SQLite records work, attempt counts and time. Kernel locks prevent simultaneous workers on one Linux host. Stage receipts validate completed files before a retry. An interrupted render starts again at the render stage. Do not share the database over network storage. Logs omit request URLs and tokens. Job artifacts live in **state/jobs/**, which is excluded from Git and Docker.

The default metered service spend is $0. Compute, hosting, bandwidth and electricity still have costs. Set **cpu_hour_usd** to a machine-hour rate and **budget_usd** to an estimated monthly ceiling. At a positive rate the queue checks the current UTC month's recorded costs before accepting another job. A running or already queued job can cross the estimate. Costs use elapsed execution time including retries and exclude model installation, idle time and time spent reviewing.

## Tests

~~~bash
python -m pip install -e '.[test]'
ruff check porchlight tests
ruff format --check porchlight tests
python -m unittest discover -v
node --check porchlight/ui/app.js
~~~

CI uses software rendering and a short silent fixture to test encoding without model downloads. It does not use live credentials or publish videos. The [pilot test record](docs/VERIFICATION.md) distinguishes end-to-end work from simulated services.

## Rights and privacy

Original code and story materials use the [MIT license](LICENSE). Font licenses are included. Model weights, voice references, external executables and services have independent terms. Keep the offered narration credit or provide equivalent attribution. See [component licenses](docs/LICENSES.md), [privacy](docs/PRIVACY.md) and [publishing rules](docs/YOUTUBE.md). No pre-existing music, commercial footage or platform game assets ship with this project.

### Animation engine
The reusable `motion_v2` engine adds prop-space grip locks and motion-synchronized Foley to the V1 planned footfalls, articulated limbs, layered acting and mobile framing checks. New projects use it in the provided configuration; classic source and outputs remain supported. See [Animation architecture and Blender bridge](docs/ANIMATION.md).

### Per-frame physical-interaction QA

For authored shots, `porchlight.art.collision` captures real evaluated box and
native-mesh primitives via `geometry_group(stage, name)`. Use separate group
names for separately moving characters and props, then pass their combined
solids to `audit_frame` or build them afresh for every output frame with
`audit_sequence`. The oriented-bounds SAT test includes object rotation, scale
and actual mesh bounds. Explicit `ContactAllowance` rules name the specific
pair, inclusive frame interval and maximum intended contact depth; avoid
global collision exemptions. Results are candidate collisions, not a guarantee
of perfect mesh-level clearance. Inspect silhouettes, finger contact and prop
motion visually before release. No upload is triggered by an audit.

`porchlight.art.physical_props` supplies reusable rounded native meshes with
outward-facing triangles, and flexible two-section straps whose endpoints
follow the prop rim and the actual hand position. Stable names are required
for interval-specific collision rules; author separate geometry groups for
parts that are created or removed during the shot.

### Optional original prop kit, camera QA and VFX

See [the integration guide](docs/ORIGINAL_PROPS_CAMERA_VFX.md). These modules are opt-in, do not replace existing story engines, and export only when requested.

- [Action-timed effects: grounded contact marks, particles and charged visual cues](docs/ACTION_TIMED_EFFECTS.md)

### Optional distributed creator operations

See [the operations suite](docs/OPS_SUITE.md) for private worker coordination, source-separated analytics, media QA, a rights-reviewed asset catalog, release receipts, and review-only repurposing. These modules are additive and do not change the existing upload authorization workflow.

See [the growth and quality suite](docs/OPS_GROWTH_SUITE.md) for story scoring, motion evidence review, retention and audience themes, cover candidates, optional subtitle localization, and recovery/finance review.

The [filmmaking suite](docs/OPS_FILMMAKING_SUITE.md) adds native motion rig recipes, metric set layout, dialogue and Foley mixing, measured render planning, and exact frame assembly; an opt-in dispatcher extension accepts append-only queue changes.

See the [advanced animation pipeline](docs/OPS_ADVANCED_PIPELINE.md) for timed facial performance, subtitles, geometry-aware cinematography, grounded effects and versioned archive integrity.

See the [authenticated operator cockpit](docs/OPS_CONTROL_COCKPIT.md) for opt-in live dispatch controls and review requests.

See the [studio production suite](docs/OPS_STUDIO_SUITE.md) for storyboard and editorial animatics, versioned shot reviews, reusable character performances, motivated lighting and color, procedural environment casting, and deterministic simulation caches.

See the [production presets](docs/OPS_PRODUCTION_PRESETS.md) for deterministic review bundles combining approved private assets with explicit delivery contracts and sampled analytic character-performance contact sheets (not rendered footage).
