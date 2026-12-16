# Webcam Effects Hub

One place to install and launch four webcam-effect apps, with a shared self-healing camera layer
and sound off by default.

| id | App | Upstream |
|---|---|---|
| `vanish` | VanishCam (Normal, Naruto, Particles, Goku, Itachi) | Nicovic17/vanish_webcam |
| `memes` | Webcam Memes (Memes, Gojo, Sukuna) | Nicovic17/webcam_memes |
| `gta` | GTA Webcam Effects (Wasted, Wanted, Vice) | Nicovic17/gta_webcam_effects |
| `crow` | CrowVanishCam (Itachi Genjutsu) | JeetInTech/Itachi-Genjutsu--Utakata |

The apps live in `apps/` as git submodules (forks of the upstream repos) and are **never edited**;
everything the hub adds is in `core/` and is applied at launch time.

## Setup (Windows, Python 3.13/3.14, OBS Virtual Camera)

```powershell
git clone --recurse-submodules <this repo>
cd webcam-effects-hub
python hub.py setup          # one venv per app in .venvs/
python hub.py shortcuts      # Desktop shortcuts with icons
python hub.py run vanish --mode goku
```

## One configuration for every app
`hub.config.json` (override any key in the git-ignored `hub.local.json`):

| key | default | meaning |
|---|---|---|
| `width`, `height` | 960 x 540 | size every app outputs (preview + virtual camera); must be even |
| `fps` | 30 | constant output frame rate |
| `fit` | `crop` | how other aspect ratios are fitted: `crop` (centre-crop), `letterbox` (black bars), `stretch` |
| `camera.width/height/fourcc` | 1280 x 720 MJPG | what the webcam is asked for (MJPG keeps 30 fps on UVC cameras) |
| `health.*` | see file | stall / hang timings and restart limit |
| `sound` | `false` | sound effects on or off |

Apps cannot override these: the camera is always opened with the configured mode, every frame is fitted to the
output size, and the virtual camera always runs at exactly `fps`.

## What `core/` adds
- `robust_capture.py` - replaces `cv2.VideoCapture`: frames are read on a dedicated thread, the camera is reopened
  automatically if it stalls (a stalled `capture.read()` used to freeze an app for good), and every frame is fitted
  to the configured size / aspect ratio.
- `vcam.py` - replaces `pyvirtualcam.Camera`: fixed size and FPS from a sender thread that repeats the last frame
  when an app is slower than the target, so Teams/Zoom/OBS never see a variable frame rate.
- `health.py` - hang watchdog (stack dump in `logs/hang-*.txt` and automatic restart) and a once-a-minute
  `logs/health.log` with memory, threads, FPS and repeated-frame share, to spot leaks over long sessions.
- `launch.py` - wires the above under an app and runs its entry script; sound muted unless `sound` is true.
- `profiling.py` / `launch.py` env switches for measuring a real run: `HUB_MEASURE_SECONDS=40` prints loop FPS, output FPS,
  repeated-frame share, CPU and memory every 5 s; `HUB_PROFILE=25` runs cProfile on the main loop and lists the hot spots.
  (External samplers such as py-spy distort apps with many threads: measure without them first.)
- `tests/` - `python -m unittest discover -s tests -t .`; `python -m tests.soak 60` simulates a camera that keeps hanging.

Measured on this PC (1280x720 MJPG camera, output 960x540@30): every app holds 30.0 fps; VanishCam went from
23.8 to 30.0 loop FPS in Naruto mode (CPU 101% -> 70%) and from 25-50% to 0% repeated frames.

Small changes in the forks (`VANISH_SYNC_ANALYSIS=1` restores VanishCam's original inline analysis): `webcam_memes/run3.py` and `gta_webcam_effects/gta_camera.py` read size / FPS from the
hub configuration (`try: import hub_config`), falling back to the original constants when run standalone.
`vanish_webcam/async_recognizer.py` runs the 25-100 ms MediaPipe gesture/pose analysis on a worker thread so it no longer
blocks the 33 ms video loop.

## Updating from the authors
`git submodule update --remote apps/<name>` (after syncing the fork), then commit the new pointer.

## Licensing
The upstream projects carry no license file. This repo contains only our own code; the apps are
referenced as submodules of forks. VanishCam's packaged EXEs use the author's online license service -
only the local Python version is used here.
