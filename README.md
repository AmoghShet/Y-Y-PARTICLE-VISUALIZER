# Young & You Visualizer

Offline generative audiovisual renderer for [`Mo - Young & You [Official Visualizer]]`](https://www.youtube.com/watch?v=evnB3F6tx_g)

This repository is a Python-based frame renderer, not a realtime visualizer. It analyzes separated audio stems, extracts a particle cloud from the album-art face, simulates that cloud against stem-derived control signals, renders a supersampled PNG sequence, and muxes the result with a stereo mixdown.

The technical goal is a deterministic, cache-driven audiovisual system that can be tuned through `young_and_you_viz/config.py` and re-rendered reproducibly. The artistic goal is a restrained, washed-out apparition: a face that coheres with the vocal, disperses into the forest-water plate when the vocal recedes, and never becomes completely clean.

## What It Does

- Extracts `YY Base Trans.png` into a 56k-point render-space particle cloud.
- Labels particles into regions: left wisp, cheek/jaw, and glasses.
- Analyzes stems into frame-rate control signals stored in `cache/signals.npz`.
- Uses vocal energy to drive face cohesion/scatter.
- Draws a delayed, fainter second face as a misregistered echo.
- Keeps a faint persistent home-face layer under the animated points.
- Emits edge-only ghost particles from the face boundary during coherent vocal moments.
- Adds a small ambient particle field across the whole frame so the face is not the only particulate texture.
- Supports slow cross-dissolves between background plate variants; the current config uses only the first plate with transitions disabled.
- Pulses plate highlight bloom from a drum transient signal, with the glow mask following the active plate variant.
- Applies supersampled splatting, bloom, chromatic offset, dither, grain, vignette, letterbox, exposure, and tonemapping.

## Pipeline

```text
source assets
  |-- YY Base Trans.png
  |-- Background Plate.png
  |-- optional Alt Background Plate *.png
  |-- WAV stems
  |-- stereo mixdown

stage 0: extract_cloud.py
  transparent face PNG -> cache/cloud.npz

stage 1: analyze.py
  stems -> cache/signals.npz

stage 2: animate.py
  cloud + signals -> per-frame RenderPayload

stage 3: render.py / preview.py
  RenderPayload + plate sequence -> PNG frames

stage 4: mux.py
  PNG frames + mixdown -> MP4
```

The stages are intentionally separated. Rendering never opens audio files. Audio analysis is done once, cached, and then indexed by frame number. That makes previews and full renders deterministic and resumable.

## Repository Layout

```text
.
|-- young_and_you_viz/
|   |-- config.py          # Main tuning surface
|   |-- extract_cloud.py   # Transparent face PNG -> cache/cloud.npz
|   |-- analyze.py         # Stems -> cache/signals.npz
|   |-- animate.py         # Particle state, scatter, ghosts, swim, glints
|   |-- render.py          # Supersampled renderer and post stack
|   |-- preview.py         # Low-resolution preview entry point
|   |-- mux.py             # ffmpeg wrapper
|   |-- audio.py           # Audio analysis helpers
|   `-- utils.py           # Shared utilities
|-- README.md              # Project overview
|-- RUN.md                 # Command guide
|-- BUILD_PLAN.md          # Technical architecture notes
|-- DESIGN.md              # Technical and artistic design rationale
|-- chat_exports/          # Exported AI collaboration transcripts
|   |-- Claude_Chat_Export_Audiovisual_visualizer_creation_project.md
|   `-- Codex_Chat_Export_Young_&_You_Viz.md
`-- requirements.txt
```

Generated folders:

```text
cache/           # cloud/signals caches and debug images
preview_frames/  # preview PNG sequences
frames/          # full-resolution PNG sequence
out/             # muxed MP4 outputs
```

## Inputs

The current config expects these project-root files:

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

The stems drive the visuals. The stereo `mixdown.wav` is only used when muxing the rendered frames into video.

The alternate background plates are optional assets. The renderer supports them, but the current `config.py` defaults to:

```python
PLATE_SEQUENCE = (
    PROJECT_ROOT / "Background Plate.png",
)

PLATE_TRANSITIONS = ()
```

## Requirements

Tested for an Apple Silicon Mac workflow.

Python:

```text
Python 3.10+
numpy
scipy
soundfile
Pillow
```

System dependency:

```text
ffmpeg
```

macOS install:

```bash
brew install ffmpeg
```

Python setup:

```bash
python3 -m venv .venv
source .venv/bin/activate
python -m pip install --upgrade pip
python -m pip install -r requirements.txt
```

## Quick Start

Build the caches once:

```bash
python -m young_and_you_viz.extract_cloud
python -m young_and_you_viz.analyze
```

Render a preview:

```bash
python -m young_and_you_viz.preview --start 1:25 --end 1:45 --force
python -m young_and_you_viz.mux \
  --frames-dir preview_frames \
  --audio mixdown.wav \
  --audio-start 1:25 \
  --output out/preview_1m25_1m45.mp4
```

Render the full video:

```bash
python -m young_and_you_viz.render --force
python -m young_and_you_viz.mux \
  --audio mixdown.wav \
  --output out/young_and_you.mp4
```

The full renderer writes `frames/frame_000000.png`, `frames/frame_000001.png`, etc. It can resume by skipping existing frames unless `--force` is used.

## Rerun Matrix

Use this to avoid rebuilding more than necessary:

| Change | Rerun |
|---|---|
| Point count, face size, face center, source face image, region extraction | `extract_cloud`, then render |
| FPS, stem files, latency, envelope windows, drum transient analysis | `analyze`, then render |
| Particle physics, ghost particles, brightness, bloom, plate transitions, color, grain, post effects | render only |
| Mux settings or audio file | `mux` only |

## Technical Design

### Cloud Extraction

`extract_cloud.py` reads the alpha channel of `YY Base Trans.png`, samples source pixels by alpha/brightness, maps those samples into render coordinates, and stores:

```text
home        (N, 2) float32
brightness  (N,)   float32
region      (N,)   uint8
source_xy   (N, 2) float32
meta_json
```

The region labels are intentionally simple and art-directed:

- `LEFT_WISP`: loose left/edge material.
- `CHEEK`: main face lattice.
- `GLASSES`: structural linework that should remain more anchored.

### Audio Analysis

`analyze.py` converts stems into frame-rate arrays. The general path uses RMS, onset, spectral centroid, slow low-pass smoothing, asymmetric attack/release shaping, and global visual latency.

The drums also get a dedicated transient path:

```text
DRUMS_RMS_WINDOW_SECONDS = 0.03
DRUMS_ATTACK_FRAMES = 1
DRUMS_RELEASE_FRAMES = 2
```

That creates `drums_pulse`, a sharper per-kick signal used by the plate glow. This is separate from the smoother drum RMS/onset paths used for grain.

### Animation

`animate.py` owns the particle simulation and returns a `RenderPayload` per frame.

The main face is a damped particle system:

- `scatter` rises when vocal energy is low.
- `scatter` falls when vocal energy is high.
- region weights let glasses stay more anchored while cheek and left-wisp material travel farther.
- drift is not just radial; it includes curved components and a low-resolution wandering swim field.
- startup settle pre-disperses the intro state so frame 0 does not show a face suddenly exploding outward.

Additional particle layers:

- **Face B:** delayed/fainter transformed copy of the same cloud.
- **Home ghost:** faint persistent rest-state face for readability.
- **Edge ghosts:** particles spawned from actual face-edge particles, drifting outward and fading.

### Rendering

`render.py` renders at `SUPERSAMPLE` resolution, then downsamples. The post stack is:

1. active plate sequence, crossfaded over time
2. plate warp and water drift
3. dark radial sink behind the face
4. drum-pulsed plate highlight lift and glow
5. face/home/ghost splats
6. ambient field particles
7. face bloom
8. chromatic aberration
9. ordered dither
10. downsample
11. tonemap
12. vignette, grain, letterbox

The renderer compensates for resolution changes with a reference-resolution density model so previews and full renders stay visually related rather than losing particle density at 1440p.

## Stem Mapping

| Stem | Technical Mapping | Visual Result |
|---|---|---|
| Vocals | inverse map to particle scatter | face coheres when the voice is present |
| Delayed vocals | delayed scatter for Face B | second face lags and misregisters |
| Guitar | bloom and trail scalars | luminous smear through the face |
| Strings | bloom width/intensity | larger back-half glow accent |
| Bass | lowband scalar | downward bias and water drift |
| Drums | onset/RMS/pulse | grain plus per-kick plate highlight glow |
| Keyboard | onset-selected glints | individual points flare briefly |
| Synth | slow low-pass RMS | background haze and plate movement |

## Plate Sequence

The renderer supports a sequence of related background plates, but the current checked-in config uses a single plate:

```text
Background Plate.png
```

With `PLATE_TRANSITIONS = ()`, no background cross-dissolves happen. The plate still receives warp, water drift, radial sink, drum highlight lift, and drum glow.

If multiple plates are re-enabled in `PLATE_SEQUENCE`, each plate receives its own highlight mask and glow source. Those masks/glows crossfade with the plates, so drum bloom follows the active image instead of staying attached to the first plate.

## Artistic Rationale

The song is treated as a present self addressing a younger self. The face is the album art given physics rather than a new generated object; it has a home, but the system keeps pulling it away from that home.

The visual grammar follows that idea:

- vocal presence becomes self-recognition
- vocal absence becomes dissolution
- Face B becomes memory/past-self lag
- edge ghosts become fragments leaving the face
- ambient particles blur the boundary between figure and environment
- the plate system can shift the world slowly instead of cutting to new scenes; the current render keeps a single background plate
- drum glow is felt as the environment breathing with the pulse, not a nightclub hit

The system intentionally avoids title cards, lyrics, big drops, hard cuts, and full face resolution. It is built to reward sustained attention rather than announce every musical event.

## How This Was Built

This project was built as an AI-assisted audiovisual programming process. That is intentional and disclosed here because it is part of what the repository demonstrates.

The goal of the project is not to present the code as if it were manually authored line-by-line in isolation. Most of the code in this repository was written with AI assistance. The human contribution was the artistic direction, technical taste, source material, stem/export preparation, iterative review, visual judgement, parameter tuning, bug identification, and final decision-making.

The build involved two main AI collaborators:

- **Claude:** used primarily during the design and planning phase, and later for light diagnosis/bugfixing during visual iteration. Claude helped translate the song concept, reference material, and desired behaviors into an initial system design and engineering plan.
- **Codex:** used as the primary implementation partner for building and modifying the Python renderer, animation system, analysis pipeline, and documentation. Codex handled most of the concrete code edits, command-line inspection, implementation passes, and verification checks under human direction.

The chat transcripts are part of the process record. They live in `chat_exports/`, including the Claude export and a placeholder for the Codex export that will be filled once this chat is exported.

The actual build process was iterative and preview-led:

1. **Concept lock:** use the existing album-art face as the physical source of the piece.
2. **Pipeline split:** separate extraction, analysis, animation, rendering, and muxing so each stage could be debugged independently.
3. **Cloud extraction:** convert the transparent face into a weighted point cloud and validate region labels with a debug overlay.
4. **Stem analysis:** generate frame-rate control signals from the stems instead of driving visuals from the mixdown.
5. **First renderer:** draw the face over the background plate with supersampled point splats and post-processing.
6. **Readability tuning:** add the home ghost, second face, exposure/noise controls, and resolution compensation.
7. **Motion tuning:** make scatter less linear with region weights, curved drift, wandering swim, and startup settle.
8. **Fragment tuning:** add edge-only ghost particles that spawn from actual face-edge particles.
9. **Environment integration:** add a subtle ambient particle field and plate-domain movement.
10. **Drum response:** replace smoothed drum glow with a dedicated transient pulse path and a true additive plate bloom.
11. **Long-form arc support:** add support for slow cross-dissolves between related background plates, with matching per-plate glow masks. The current config keeps the first plate only.
12. **Preview validation:** tune short sections repeatedly before committing to full-frame renders.

## Main Tuning Surface

Most knobs live in:

```text
young_and_you_viz/config.py
```

High-impact groups:

```text
RESOLUTION, REFERENCE_RESOLUTION, FPS, SUPERSAMPLE
TARGET_POINTS, FACE_HEIGHT_FRACTION, FACE_CENTER
SCATTER_FLOOR, MAX_SCATTER, SPRING_K, DAMPING, SCATTER_RESPONSE
DRIFT_SCALE, CURVE_STRENGTH, HOME_SWIM_PX
GHOST_SPAWN_RATE, GHOST_BRIGHTNESS, GHOST_LIFETIME_FRAMES
FACE_A_BRIGHTNESS, FACE_B_BRIGHTNESS, HOME_GHOST_BRIGHTNESS
AMBIENT_PARTICLES, AMBIENT_BRIGHTNESS
PLATE_SEQUENCE, PLATE_TRANSITIONS
PLATE_DRUM_LIFT, PLATE_DRUM_GLOW, PLATE_DRUM_GLOW_RADIUS_FRAC
BLOOM_GAIN, GRAIN_BASE, GRAIN_GAIN, EXPOSURE, GAMMA
```

## Troubleshooting

If previews do not reflect changes:

- use `--force`
- confirm you are looking at the correct output folder
- rerun `analyze` only if signal extraction changed
- rerun `extract_cloud` only if cloud extraction changed

If full render differs from preview:

- render a full-resolution short range with `young_and_you_viz.render --start ... --end ... --force`
- compare the same timestamp, not just the same frame number
- make sure the same cache files are being used

If muxing fails:

- install `ffmpeg`
- confirm `mixdown.wav` exists or pass `--audio /path/to/file`
- for preview muxes, pass the matching `--audio-start`

## Rights

This repository contains code and project documentation for the `Young & You` visualizer. Audio, artwork, stems, and reference images may have separate rights and should not be redistributed without permission.
