# Deep Tree Echo video tracks

Per-frame Cubism parameter tracks (30 fps) extracted from her reference
videos by `../extract-video-tracks.py`. They use MediaPipe's face landmarker
(blendshapes plus the facial transformation matrix) and pose landmarker.
`../deep-tree-echo-motions.py` calibrates slices of these tracks into her
motions: idle, thinking, talking, and the smile in her nod.

| File                | Source clip                     | Used for                                  |
| ------------------- | ------------------------------- | ----------------------------------------- |
| `talk-close-a.json` | close-up, talking               | talking (10–16 s), idle (13–19 s, looped) |
| `talk-close-b.json` | close-up, talking               | (spare)                                   |
| `talk-laugh.json`   | close-up, smiling and laughing  | nod smile (5–6.6 s)                       |
| `awe.json`          | half-body, looking up in wonder | thinking (2–8 s)                          |
| `walk.json`         | full-body walk                  | (spare: body sway)                        |

Each track is relative to the clip's own median head pose, so camera
framing cancels out. The motion script then centres gaze and brows per clip,
rescales the eyes so her blinks fully close, and scales the jaw.
