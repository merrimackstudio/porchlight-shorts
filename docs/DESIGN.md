# Directing Lantern Lane

**The Tip** starts on Mira's startled face and pizza box. Her delivery takes her to a bare lot. A receipt requests two knocks. A solitary door appears. The second knock brings up the whole house. Her younger brother steps out. A cut to his bike explains why he built her a home.

## Three lighting directions

| Direction | Palette | Best for |
| --- | --- | --- |
| Lantern dusk, the pilot | Indigo #3F3B93, apricot #FFB099, yellow #FFE351 | A small mystery ending in a warm reveal |
| Bright afternoon | Sky #4CA6FB, cream #FFF4CC, mint #38EEC5 | Fast neighborhood comedy |
| Neon twilight | Midnight #100C47, pink #EC6DBA, violet #7B609A | Quiet clues, a missed signal or a late shift |

Set style to lantern, sunny or neon. The mark is a little porch in the upper left. Space Grotesk is the brand face. Barlow Condensed carries the speech and DM Mono prints the order. The active word briefly lifts in yellow. Captions stay inside the house bounds x 85–898 and y 174–1440 in the 1080 × 1920 reference frame. These margins are design choices. Verify the actual phone interface, text scaling and feed overlays before release.

## Camera and movement

The scene uses true 3D perspective, faceted bevels, a shadow map and atmospheric depth. Mira walks with opposing legs, a bobbing delivery box, changing gaze and brief blinks. The door swings on its own hinge. The porch, walls, roof and lights assemble with staggered ease curves. Two percussive knocks follow the hand. The bicycle insert uses a low moving camera. The last shot pulls back to show what the gift means. Music would mask the second knock, so the episode uses narration and original effects only.

Write a first line of three to five words. The quality gate measures the end of the last word in the actual recording. Aim for a change of angle or focus every one to three seconds. A story beat has a shot key, a spoken line and optional trailing silence in seconds. Use contractions from the English dictionary and spell out numbers. PocketSphinx aligns the known script and stops on unknown words. It cannot prove that a speech model pronounced every word correctly.

## Extending the kit

The shot keys and physical action descriptions live in storyboard.py. The stage constructor in art/director.py controls the performances. For a new location, add the geometry to art/town.py. Register a shot in models.Shot and storyboard.SHOTS, add a matching camera and action, and exercise it in tests/test_media.py. The receipt text comes from story.note. The hook, ending, movements and composition should change with the idea. A palette swap alone is insufficient.

The renderer uses ModernGL and EGL to keep camera timing and animation in Python. Mesa supports headless machines. This avoids a separate JavaScript build and can run without dedicated graphics. It also means the shot library needs code for every new action, and the art is deliberately stylized. There is no dependency on Roblox Studio, proprietary avatar rigs or game recordings. The generator cannot animate arbitrary prompts outside the supported sets and movements.

## Optional licensed material

The built-in cut uses none. Before introducing footage, sounds or music through a replacement render step, record the author, source, license version, territory, commercial synchronization and editing rights, attribution, receipt and any expiry. Add the record to research and make it part of release review. Do not treat public availability or a platform's in-app track picker as permission to embed the work in an externally rendered upload.
