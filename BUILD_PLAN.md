# Young & You Visualizer - Technical Build Notes

This document describes the system architecture behind the `Young & You` visualizer. It is written from the point of view of an audiovisual programmer: what data exists, where it is produced, how it moves through the renderer, and why the implementation is split the way it is.

For commands, see `RUN.md`. For the combined technical/artistic rationale, see `DESIGN.md`.

## 1. Architecture

The system is an offline, deterministic, cache-driven renderer.

```text
extract_cloud.py
  face PNG -> cloud.npz

analyze.py
  stems -> signals.npz

animate.py
  cloud.npz + signals.npz -> RenderPayload(frame)

render.py / preview.py
  RenderPayload + plate sequence -> PNG frames

mux.py
  PNG frames + mixdown -> MP4
```

The key constraint is that analysis, animation, and rendering do not interleave. The render loop never touches the audio files. It reads numeric arrays that were produced ahead of time.

That gives the project three practical advantages:

- **Determinism:** the same cache and config produce the same frame sequence.
- **Fast iteration:** render-only tuning does not require stem analysis.
- **Debuggability:** each stage has a concrete artifact that can be inspected.

## 2. Environment

Primary target:

```text
Apple Silicon Mac
Python 3.10+
numpy
scipy
soundfile
Pillow
ffmpeg
```

The renderer is CPU/numpy based. That is intentional: the project is texture-heavy and iteration-heavy, and the code benefits more from transparent numeric control than from a realtime graphics API. The full render is allowed to take time because it is resumable and usually only run after preview tuning.

## 3. Data Artifacts

### `cache/cloud.npz`

Produced by `extract_cloud.py`.

```text
home        (N, 2) float32
brightness  (N,)   float32
region      (N,)   uint8
source_xy   (N, 2) float32
meta_json
```

`home` is stored in render-space pixels at the extraction resolution. The renderer later scales it into the active render resolution.

### `cache/signals.npz`

Produced by `analyze.py`.

Typical arrays:

```text
vocals_rms
vocals_onset
vocals_centroid
vocals_rms_lp
vocals_delayed_rms

drums_onset
drums_rms
drums_pulse

bass_rms
bass_lowband

guitar_rms
guitar_centroid

keys_onset
keys_rms

strings_rms
strings_rms_lp

synth_rms
synth_rms_lp

meta_json
```

All signals are sampled at the visual frame rate (`FPS`) and are normalized for use by mapping curves in `config.py`.

## 4. Stage 0 - Face Cloud Extraction

`extract_cloud.py` reads `YY Base Trans.png` as an RGBA image.

Process:

1. Read alpha and RGB brightness.
2. Threshold alpha to determine eligible face pixels.
3. Sample `TARGET_POINTS` pixels, weighted by brightness.
4. Label each sample as `LEFT_WISP`, `CHEEK`, or `GLASSES`.
5. Map source coordinates into the configured render frame.
6. Write `cloud.npz` and a region debug PNG.

The point cloud is not a generic particle field. It is the face. Every later motion is an offset away from or back toward these sampled home positions.

## 5. Stage 1 - Audio Analysis

`analyze.py` converts stems into frame-rate control signals.

Common analysis path:

- mono load/resample
- RMS envelope
- onset from envelope
- spectral centroid where useful
- asymmetric attack/release follower
- global latency shift
- slow low-pass copy for slow-moving image parameters

The global latency (`LATENCY_MS`) makes the visual response sit slightly behind the music instead of feeling like a strict scope display.

### Drum Transient Path

The drums need a separate path because the drum stem is metronomic and transient-heavy. A long RMS window or long release smears individual hits into a continuous value.

The dedicated path:

```text
DRUMS_RMS_WINDOW_SECONDS = 0.03
DRUMS_ATTACK_FRAMES = 1
DRUMS_RELEASE_FRAMES = 2
```

This produces `drums_pulse`, which drives the plate highlight glow. The smoother `drums_onset`/`drums_rms` still exist for grain and body.

## 6. Stage 2 - Animation

`animate.py` is the stateful particle simulation. It loads `cloud.npz` and `signals.npz`, steps from frame 0, and returns a `RenderPayload`.

### Payload

```python
RenderPayload(
    frame,
    home,
    home_bright,
    pos_a,
    bright_a,
    pos_b,
    bright_b,
    ghost_pos,
    ghost_bright,
    scalars,
)
```

The renderer only needs positions, brightness arrays, and scalar image controls.

### Face A

Face A is the primary cloud.

The main state arrays:

```text
pos_a      (N, 2)
vel_a      (N, 2)
scatter_a  (N,)
glint      (N,)
```

Vocal energy drives scatter inversely:

```text
loud vocal -> low scatter -> readable face
low vocal  -> high scatter -> dispersed face
```

Scatter is smoothed by `SCATTER_RESPONSE`, pulled by `SPRING_K`, and integrated with `DAMPING`.

### Region Behavior

Regions are not decorative; they keep the face legible while allowing motion:

- `GLASSES` are more anchored.
- `CHEEK` and `LEFT_WISP` travel farther.
- curved drift prevents all particles from simply moving along a straight ray.
- a low-resolution swim field gives the coherent face small organic motion without turning it into a sinusoidal warp.

### Startup Settle

At frame 0, the intro is already in a high-scatter state. Without a warm start, particles would begin on the face and visibly explode outward. `_settle_startup()` pre-relaxes the particle state into the intro scatter target, then zeros velocity so the first rendered frame is calm.

### Face B

Face B is a delayed, fainter transformed copy of the same cloud:

- delayed vocal signal
- higher scatter floor
- lower brightness
- small translation and rotation

It reads as a temporal echo rather than an independent second object.

### Edge Ghost Particles

The edge ghost pool is separate from the main face particles. Ghosts spawn only from actual source particles near the face boundary, excluding the glasses region unless the fallback mask is needed.

Ghost lifecycle:

1. choose source particle from weighted edge set
2. spawn at that source position with jitter
3. move outward with tangent variation
4. fade by age
5. recycle slot

This gives the face a fragment-shedding behavior during coherent vocal moments without destroying face readability.

## 7. Stage 3 - Renderer

`render.py` is a supersampled numpy renderer.

At default settings:

```text
output:      2560 x 1440
supersample: 2
working:     5120 x 2880
fps:         12
```

### Resolution Compensation

The face cloud has a fixed point count. If the renderer simply scaled coordinates to 1440p, the same points would cover proportionally less screen area than in preview.

The renderer uses:

- `REFERENCE_RESOLUTION`
- `density_comp`
- `res_scale`

to keep point coverage and brightness related between preview and full render.

### Plate Sequence

The renderer loads the configured background plate sequence. The current default is a single plate:

```text
Background Plate.png
```

The code still supports multi-plate sequences. If additional plate paths are added to `PLATE_SEQUENCE`, `PLATE_TRANSITIONS` defines smoothstep cross-dissolves between them. With the current `PLATE_TRANSITIONS = ()`, no cross-dissolves occur.

Each configured plate receives its own highlight mask and glow source. If multiple plates are enabled, those masks are crossfaded with the plates, so drum glow follows the active image.

### Plate Pass

The plate pass includes:

- cover-resize
- sequence blend
- subtle plate shift/domain-style warp
- water-region drift
- radial sink behind the face
- drum-driven highlight lift
- drum-driven additive highlight glow

The drum glow has two components:

- `PLATE_DRUM_LIFT`: multiplicative pop on light pixels
- `PLATE_DRUM_GLOW`: blurred additive halo from those pixels

### Point Pass

The point buffer draws:

1. persistent home ghost
2. edge ghost particles
3. Face B
4. Face A

Each layer is splatted into a single-channel accumulation buffer with per-frame noise and dropout. The buffer is blurred into soft point sprites, exposure-compensated, and optionally trailed by guitar centroid.

### Ambient Particle Pass

The ambient particles are renderer-owned and not part of the face simulation. They are sampled from the base plate luminance and drift across the whole frame with very low brightness.

Purpose:

- soften the boundary between face particles and environment
- add subtle particulate texture outside the face center
- avoid making the center the only active granular area

### Post Stack

Final order:

1. plate
2. ambient particles
3. face particles
4. face bloom
5. chromatic aberration
6. ordered dither
7. supersample downsample
8. tonemap
9. vignette
10. animated grain
11. letterbox

The order matters. Plate glow happens before face particles; face bloom is driven from the point image, not the entire plate.

## 8. Preview Driver

`preview.py` calls the same render pipeline at a lower resolution and renumbers output frames from zero. It is not a separate look.

Important distinction:

- preview frames are `preview_frames/frame_000000.png` for the start of the preview segment
- full render frames are `frames/frame_00xxxx.png` for the actual song frame

The animation still steps from frame 0 internally so stateful elements are correct at the preview timestamp.

## 9. Muxing

`mux.py` wraps ffmpeg:

```text
PNG sequence + stereo mixdown -> H.264 MP4
```

Default output uses:

```text
libx264
crf 16
yuv420p
AAC 320k
```

Preview muxes require `--audio-start` so the rendered segment matches the same song timestamp.

## 10. Performance Notes

Main costs:

- supersampled plate buffers
- gaussian filters
- point accumulation
- full-resolution PNG writing

The full render is expected to be slow. The project is designed around short preview loops and a final unattended render.

Potential future acceleration targets:

- point splatting
- gaussian blur passes
- plate warp

The pipeline boundary between `animate.py` and `render.py` makes it possible to replace the renderer with a GPU backend later without rewriting analysis or animation.

## 11. Build Process

The system was built incrementally:

1. **Define the source geometry:** use the album-art face as the actual point cloud rest state.
2. **Split the pipeline:** make extraction, analysis, animation, rendering, and muxing independent.
3. **Extract and validate points:** sample the transparent face and inspect region overlays.
4. **Build audio cache:** analyze stems into frame-rate arrays rather than using realtime audio.
5. **Render first static cloud:** prove the point cloud reconstructs the face.
6. **Add vocal scatter:** use vocal energy to make the face cohere and dissolve.
7. **Tune readability:** add Face B, home ghost, brightness/noise, and full-res density compensation.
8. **Improve motion:** replace purely radial movement with region weights, curved drift, swim, and startup settle.
9. **Add edge behavior:** spawn ghost particles from actual face-edge points.
10. **Integrate environment:** add ambient particles, plate movement, water drift, and exposure/noise texture.
11. **Make drums physical:** add a transient drum path and true additive plate glow.
12. **Add optional long-form background arc:** support crossfading plate variants over the song and make bloom masks follow those variants. The current config keeps one plate active.
13. **Document tuning:** surface the meaningful creative controls in `config.py` and the docs.

This process kept the renderer artist-directable: each addition was previewed in short segments before becoming part of the full system.

## 12. Risk Areas

| Risk | Mitigation |
|---|---|
| Preview and full render do not match | use shared render path, reference density compensation, full-res section tests |
| Face disappears into plate | home ghost, sink, brightness controls, point density compensation |
| Motion looks too procedural | wandering swim field, edge ghosts, random phase fields, dropout/noise |
| Drum glow attaches to wrong plate | per-plate glow masks crossfaded with plate sequence |
| Full render is interrupted | resumable frame rendering |
| Generated media bloats Git history | keep caches, frames, audio, and outputs out of Git or use Git LFS |

## 13. Current Milestone State

Implemented:

- point cloud extraction
- stem analysis
- drum transient path
- stateful face animation
- delayed Face B
- home ghost
- edge ghost particles
- ambient field particles
- multi-plate background sequence
- per-plate drum glow masks
- supersampled renderer
- preview and full render entry points
- ffmpeg mux wrapper

The current remaining work is aesthetic tuning, not architecture completion.
