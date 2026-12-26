# Component and media register

Direct tools checked against upstream pages and installed license metadata on 2026-12-26. Versions of the runtime packages tested are in pyproject.toml. This is a source distribution. It does not redistribute a Python runtime, model weights or a ready-built container. Check bundled libraries, codecs, model changes and regional patent requirements before distributing binaries.

| Component | Terms and project choice |
| --- | --- |
| [Python](https://docs.python.org/3/license.html) and [SQLite](https://sqlite.org/copyright.html) | PSF terms and public-domain SQLite core. One host, local queue. |
| [Pydantic](https://github.com/pydantic/pydantic/blob/main/LICENSE), [FastAPI](https://github.com/fastapi/fastapi/blob/master/LICENSE), [Uvicorn](https://github.com/Kludex/uvicorn/blob/main/LICENSE.md) | MIT, MIT and BSD-3-Clause. Typed jobs and a private web UI. |
| [NumPy](https://github.com/numpy/numpy/blob/main/LICENSE.txt) and [SciPy](https://github.com/scipy/scipy/blob/main/LICENSE.txt) | BSD terms, check bundled numerical libraries separately. |
| [ModernGL](https://github.com/moderngl/moderngl/blob/main/LICENSE) and [glcontext](https://github.com/moderngl/glcontext) | MIT. Native OpenGL and EGL required. [Mesa](https://docs.mesa3d.org/license.html) core uses MIT with component-specific exceptions. |
| [Pillow](https://github.com/python-pillow/Pillow/blob/main/LICENSE) | MIT-CMU. Runtime typography and compositing. |
| [Pocket TTS](https://github.com/kyutai-labs/pocket-tts) | MIT code. The [public English non-cloning weights](https://huggingface.co/kyutai/pocket-tts-without-voice-cloning) are CC BY 4.0. Use the pinned release and the cache verifier. |
| [Alba MacKenna voice](https://huggingface.co/kyutai/tts-voices) | The Alba recordings are [CC BY 4.0](https://creativecommons.org/licenses/by/4.0/). The output uses a precomputed voice embedding, synthesis, timing edits and loudness processing. Retain creator, source links, license and change notice. The project suggests these credits in every description. Other voices can have noncommercial limits. No endorsement is implied. |
| [PyTorch](https://github.com/pytorch/pytorch/blob/main/LICENSE) | BSD-style core with additional component notices, including Apache, ISC, MIT and zlib. Install an appropriate CPU build separately. |
| [Hugging Face Hub](https://github.com/huggingface/huggingface_hub/blob/main/LICENSE), [Tokenizers](https://github.com/huggingface/tokenizers/blob/main/LICENSE) | Apache-2.0. The pilot pins the legacy tokenizer API needed by Pocket TTS 4.0.1. |
| [PocketSphinx](https://github.com/cmusphinx/pocketsphinx/blob/main/LICENSE) | BSD-style terms. The installed US English acoustic model has separate Alpha Cephei two-clause terms. Preserve the bundled dictionary, VAD and model notices when redistributing. |
| [FFmpeg](https://ffmpeg.org/legal.html) and [x264](https://www.videolan.org/developers/x264.html) | FFmpeg licensing varies with build options. The tested Debian build enables GPL and libx264, which has GPL-2.0-or-later terms and commercial alternatives. They run as separate executables. No codec binaries are in this repository. |
| [libvpx](https://chromium.googlesource.com/webm/libvpx/+/refs/heads/main/LICENSE) and [Opus](https://opus-codec.org/license/) | BSD-3-Clause reference implementations. FFmpeg uses VP9 and Opus for the optional browser playback format. |
| [Requests](https://github.com/psf/requests/blob/main/LICENSE), [Google Auth](https://github.com/googleapis/google-auth-library-python), [OAuthlib integration](https://github.com/googleapis/google-auth-library-python-oauthlib/blob/main/LICENSE) | Apache-2.0. YouTube and Google API terms are separate. |
| [Ollama](https://github.com/ollama/ollama/blob/main/LICENSE) and [Qwen3-4B](https://huggingface.co/Qwen/Qwen3-4B) | Optional writer. MIT engine and Apache-2.0 model. Install [the local tag](https://ollama.com/library/qwen3:4b) separately. |
| [Docker Engine](https://github.com/moby/moby/blob/master/LICENSE), [Compose](https://github.com/docker/compose/blob/main/LICENSE) | Apache-2.0 core projects with third-party notices. [Docker Desktop](https://docs.docker.com/subscription/desktop-license/) has separate subscription conditions. |
| [Setuptools](https://github.com/pypa/setuptools/blob/main/LICENSE), [Ruff](https://github.com/astral-sh/ruff/blob/main/LICENSE), [HTTPX](https://github.com/encode/httpx/blob/master/LICENSE.md) | MIT, MIT and BSD-3-Clause for build and testing. |
| [GitHub checkout](https://github.com/actions/checkout/blob/main/LICENSE), [setup-python](https://github.com/actions/setup-python/blob/main/LICENSE) and [Node.js](https://github.com/nodejs/node/blob/main/LICENSE) | MIT with applicable bundled notices. CI syntax checks use the hosted runner's Node installation. [Actions limits](https://docs.github.com/en/billing/concepts/product-billing/github-actions) depend on the runner and account. |

### Included assets

The original Lantern Lane stories, model construction and foley logic are covered by the root MIT license. Fonts are redistributed unchanged under SIL Open Font License 1.1. See the complete notices in [Barlow Condensed](../porchlight/fonts/barlow-condensed-OFL.txt), [Space Grotesk](../porchlight/fonts/space-grotesk-OFL.txt) and [DM Mono](../porchlight/fonts/dm-mono-OFL.txt). Keep each notice with its font. No third-party soundtrack, gameplay footage or logos are included. Review [Roblox branding guidelines](https://en.help.roblox.com/hc/en-us/articles/115001708126-Roblox-Name-and-Logo-Guidelines) before advertising a series.

The register covers the named tools and assets. It is not a complete legal audit of transitive packages or compiled images.
