# Young & You Visualizer - Run Guide

This project is an offline PNG-sequence renderer. It does not open a realtime UI.

Use this file when you want commands. For architecture and rationale, see `README.md`, `BUILD_PLAN.md`, and `DESIGN.md`.

## 1. Setup

From the repository root:

```bash
cd "/Users/amoghshet/Documents/PERSONAL/VIZ Y&Y"
python3 -m venv .venv
source .venv/bin/activate
python -m pip install --upgrade pip
python -m pip install -r requirements.txt
```

Install ffmpeg:

```bash
brew install ffmpeg
```

## 2. Expected Inputs

The default config points to these files in the repo root:

```text
YY Base Trans.png
Background Plate.png

YY Vocals.wav
YYDrums.wav
YYBass.wav
YYGuitar.wav
YYKeyboard.wav
YYStrings.wav
YY Synth.wav

mixdown.wav
```

The stems are for analysis. `mixdown.wav` is for the final audio track.

On case-sensitive filesystems, match the config spelling exactly or pass the audio path explicitly with `--audio`.

Alternate background plates can be added back to `PLATE_SEQUENCE`, but the current config uses only `Background Plate.png` and has `PLATE_TRANSITIONS = ()`.

## 3. Build Caches

Run these once before rendering.

Extract the face cloud:

```bash
python -m young_and_you_viz.extract_cloud
```

Outputs:

```text
cache/cloud.npz
cache/cloud_regions_debug.png
```

Analyze stems:

```bash
python -m young_and_you_viz.analyze
```

Outputs:

```text
cache/signals.npz
cache/signals_preview.png
```

## 4. Preview Workflow

Render a low-resolution preview segment:

```bash
python -m young_and_you_viz.preview --start 1:25 --end 1:45 --force
```

Preview frames are written to:

```text
preview_frames/frame_000000.png
preview_frames/frame_000001.png
...
```

Mux the preview with the matching audio offset:

```bash
python -m young_and_you_viz.mux \
  --frames-dir preview_frames \
  --audio mixdown.wav \
  --audio-start 1:25 \
  --output out/preview_1m25_1m45.mp4
```

Useful preview sections:

```bash
# intro / face emergence
python -m young_and_you_viz.preview --start 0:00 --end 0:30 --force

# first plate transition and drum glow
python -m young_and_you_viz.preview --start 0:55 --end 1:20 --force

# dense middle section
python -m young_and_you_viz.preview --start 1:25 --end 1:45 --force

# final plate transition / outro
python -m young_and_you_viz.preview --start 2:45 --end 3:12 --force
```

## 5. Full Render

Render the full-resolution PNG sequence:

```bash
python -m young_and_you_viz.render --force
```

Frames are written to:

```text
frames/frame_000000.png
frames/frame_000001.png
...
```

Mux final video:

```bash
python -m young_and_you_viz.mux \
  --audio mixdown.wav \
  --output out/young_and_you.mp4
```

The renderer is resumable if you omit `--force`:

```bash
python -m young_and_you_viz.render
```

Existing frames are skipped. Use `--force` when you deliberately want to overwrite.

## 6. Full-Resolution Section Tests

If preview looks good but you want to verify full-res behavior before rendering the entire video:

```bash
python -m young_and_you_viz.render --start 1:25 --end 1:45 --force
```

This writes full-resolution frames into `frames/` using their actual song frame numbers.

For a quick smoke test:

```bash
python -m young_and_you_viz.render --max-frames 12 --force
```

Render at another resolution:

```bash
python -m young_and_you_viz.render --resolution 1920x1080 --force
```

## 7. Rerun Rules

| What changed | Command to rerun |
|---|---|
| Face PNG, face size, face center, point count, region extraction | `python -m young_and_you_viz.extract_cloud` |
| Stem files, FPS, latency, envelope windows, drum transient analysis | `python -m young_and_you_viz.analyze` |
| Physics, scatter, ghost particles, brightness, bloom, plate sequence, color, grain | render/preview only |
| Mux quality, audio file path, output path | `python -m young_and_you_viz.mux` only |

## 8. Common Tuning Knobs

All are in:

```text
young_and_you_viz/config.py
```

Format:

```text
RESOLUTION
REFERENCE_RESOLUTION
FPS
SUPERSAMPLE
```

Face extraction:

```text
TARGET_POINTS
FACE_HEIGHT_FRACTION
FACE_CENTER
BRIGHTNESS_GAMMA
```

Face cohesion and motion:

```text
SCATTER_FLOOR
SCATTER_FLOOR_B
MAX_SCATTER
SPRING_K
DAMPING
SCATTER_RESPONSE
DRIFT_SCALE
CURVE_STRENGTH
HOME_SWIM_PX
REGION_SCATTER_WEIGHTS
REGION_DRIFT_WEIGHTS
REGION_CURVE_WEIGHTS
REGION_SWIM_WEIGHTS
```

Face visibility:

```text
FACE_A_BRIGHTNESS
FACE_B_BRIGHTNESS
HOME_GHOST_BRIGHTNESS
POINT_SIGMA_PX
FACE_EXPOSURE
POINT_NOISE
HOME_GHOST_NOISE
HOME_GHOST_DROPOUT
```

Edge ghosts:

```text
GHOST_SPAWN_RATE
GHOST_LIFETIME_FRAMES
GHOST_SPEED_PX
GHOST_TANGENT_SPEED_PX
GHOST_BRIGHTNESS
GHOST_EDGE_PERCENTILE
```

Ambient field particles:

```text
AMBIENT_PARTICLES
AMBIENT_BRIGHTNESS
AMBIENT_SPEED_PX
AMBIENT_DROPOUT
```

Background plates and drum glow:

```text
PLATE_SEQUENCE
PLATE_TRANSITIONS
PLATE_DARKEN
PLATE_DRUM_LIFT
PLATE_DRUM_GLOW
PLATE_DRUM_GLOW_RADIUS_FRAC
PLATE_DRUM_HILIGHT_THRESHOLD
DRUMS_PLATE_PULSE_MIX
```

Final image:

```text
BLOOM_GAIN
GRAIN_BASE
GRAIN_GAIN
BLACK_POINT
EXPOSURE
GAMMA
VIGNETTE_STRENGTH
LETTERBOX_FRACTION
```

## 9. Troubleshooting

If changes do not show up:

- use `--force`
- verify the output folder you are viewing
- confirm whether the change needs `extract_cloud` or `analyze`

If preview and full render seem different:

- render the same timestamp at full resolution with `render --start ... --end ...`
- remember preview frames are renumbered from zero, while full render frames use song frame numbers
- check that both runs are using the same `cache/cloud.npz` and `cache/signals.npz`

If muxing a preview is out of sync:

- pass the same time to preview `--start` and mux `--audio-start`

If ffmpeg is missing:

```bash
brew install ffmpeg
```

If `mixdown.wav` is missing:

```bash
python -m young_and_you_viz.mux --audio /path/to/mixdown.wav
```
