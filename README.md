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

## One shortcut for everything
`python hub.py setup` then `python hub.py shortcuts` creates a single Desktop shortcut, **Webcam Effects Hub**
(`core/hub_main.py`): a menu with all 11 effects of the 4 apps (click or press the key on the card). Inside an app:
`N`/`B`/`1-9` switch effect within the app (seamless, see below) and **`H` returns to the menu** to pick an effect of
any other app. The four apps can not share one process (their pinned library versions differ), so changing *app*
closes the webcam and the OBS output and reopens them (a few seconds, plus VanishCam's 4 s background capture);
changing *effect* inside an app does not. `Q`/`Esc` in an app quits everything; a crash returns to the menu with a
message. `python hub.py shortcuts --all` still creates one shortcut per effect, `python hub.py menu` opens the menu
from a terminal.

## Switching mode without closing the app
Inside the preview window of **VanishCam**, **GTA Webcam** and **Webcam Memes**: `N` next mode, `B` previous mode, `1`-`9` pick a mode
directly (VanishCam: 1=normal, 2=naruto, 3=particles, 4=goku, 5=itachi; GTA: 1=wasted, 2=wanted, 3=vice, 4=vice_local,
Memes: 1=meme, 2=gojo, 3=sukuna; GTA only the ones that are ready - VICE AI needs an OpenAI key, VICE Locale its GPU runtime; in VICE Locale the digits stay
the strength keys, use `N`/`B` there). The webcam, the OBS virtual camera and (VanishCam) the captured background and the
fullscreen choice are kept, so the feed to Teams/Zoom/OBS never drops; only the effect's models are rebuilt, which
pauses the picture for about 0.2-1 s (the last frame is repeated meanwhile). Implemented in the forks:
`vanish_webcam/vanish_cam.py` (`next_mode_for_key`, a session shared by `run()` and `run_camera()`) and
`gta_webcam_effects/mode_switch.py`, `webcam_memes/mode_switch.py`.

CrowVanishCam: the hand-seal worker (`AsyncHandSeal`) no longer analyses a still, handless scene back to back (it was
about one core); on a recorded 25 s clip it dropped from 103% to 57% of a core with identical results.

## Updating from the authors
`git submodule update --remote apps/<name>` (after syncing the fork), then commit the new pointer.

## Licensing
The upstream projects carry no license file. This repo contains only our own code; the apps are
referenced as submodules of forks. VanishCam's packaged EXEs use the author's online license service -
only the local Python version is used here.
