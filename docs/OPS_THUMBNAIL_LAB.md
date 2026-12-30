# PlotRoar Thumbnail Lab

A local, private tool for making review-only static cover candidates from exact original or user-authorized videos. Never downloads music or footage, invokes a paid model, predicts CTR or uploads to any platform. Still images preserve the original event/characters; graphics use only optional operator-approved wording.

## Requirements

Python 3.10+, FFmpeg and FFprobe in PATH, Pillow 10.1+ (scalable bundled font). The default attempts local DejaVu Sans Condensed Bold and falls back to Pillow’s bundled font; optionally supply a trusted local TrueType font. No network needed at runtime.

```sh
python -m porchlight.ops.thumbnail_lab \
  --source /private/approved-original.mp4 \
  --output /private/covers/episode-a-v1 \
  --profile youtube-shorts --approved-timecode 4.5 \
  --rights-confirmed --subject-box .35 .18 .65 .69 \
  --cover-text 'EXPOSED AT DINNER' --text-confirmed
```

Replace the sample inputs with verified source, actual creator-approved times and words. The timecodes and right/word confirmation flags are assertions by the operator, not automatic rights/creator approval checks. Omit cover-text for text-free variants. Repeat one to twelve distinct `--approved-timecode` flags for additional candidate frames; subject-box is a manually measured normalized x0, y0, x1, y1 in source frame coordinates, shared by selected frames, so use separate calls when the subject moves materially. If no box is available, safe-zone subject measurements stay unknown instead of pretending to locate faces.

Profiles explicitly select intended review dimensions: `youtube-long` 1280×720; `youtube-shorts` and `tiktok` 1080×1920. These are editing targets, not platform ability/acceptance guarantees. YouTube Shorts generally uses frame selection rather than arbitrary custom uploads; use suitable video opening frames as appropriate. Platform overlays and crop vary by device and account; conservative normalized safe zones in this module are editorial assumptions, not measured official specifications. Inspect on actual device/player before release.

## Candidates and transparent scores

Three layouts by default: clean (unadorned central cover crop), ember (central cover crop with optional exact high-contrast text), and framed (contain source, preserve full subject and original context, framed in restrained orange, optional text). Use repeatable `--style` flags to choose fewer styles. The optional branded text wraps the exact approved words into two or three lines for longer hooks, with a restrained cream-to-ember hierarchy. Short hooks may remain a single line. Layout searches contiguous word partitions, selects large glyphs and balances widths, then prefers top or bottom placement with low overlap of the measured subject. Ember and framed use different placement tie-breaking. If no readable layout fits, omit the text and report an explicit warning; the review image and manifest never pretend that omitted text rendered.

The private new output directory contains JPEGs and a `report.json` with input SHA-256, chosen timecodes, dimensions, profile, output hashes and all component measurements. Existing directories are not overwritten. A changed source is flagged. Private source paths are excluded from reports. Any failed run may leave incomplete candidates without a report; treat those as invalid and use a new directory. No cover is publish-ready merely because it has a good score.

- Crop score: fraction of original source pixels retained. Framed retains all content while potentially reducing subject size.
- Safe subject score: fraction of operator-provided subject box that remains within a conservative editorial safe zone; null means unmeasured.
- Scene contrast: source tonal separation (10th to 90th percentile perceived grayscale) before brand graphics; quality heuristic saturates at spread .50. This does not evaluate semantic separation or actual readability of the source.
- Text contrast: WCAG relative luminance ratio of newly rendered text and opaque background. Text-height score uses the smallest rendered line’s actual glyph bounding height (normalized to output width); contrast reports the minimum ratio across both text colors, and the report stores the actual rendered lines; safe fraction uses the text panel. This does not OCR or validate preexisting subtitles. Legibility is null when no new text exists.
- Subject overlap: fraction of designated subject covered by text; warning threshold >10%. Human visual inspection and non-misleading wording still required.

Review at mobile size and with overlays, especially faces, evidence props, story accuracy and the first image's understanding without sound. Actual click-through performance is measurable only after approved publication, and this module neither requests publication nor measures it.

```sh
python -m unittest discover -s tests -p test_ops_thumbnail_lab.py -v
```

Includes FFmpeg extraction from synthetic local video, real JPEG generation, exact multiline word wrapping, text omission warnings, profile dimensions, provenance hash checks, rights/text/subject validation, and no-overwrite tests. Synthetic assets used in tests are not user production material.
