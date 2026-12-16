# Webcam Effects Hub

**Tutorial with a live demo: https://fracotegato.github.io/webcam-effects-hub/**

One place to install and launch four webcam-effect apps, with a shared self-healing camera layer
and sound off by default.

| id | App | Original author and repository |
|---|---|---|
| `vanish` | VanishCam (Normal, Naruto, Particles, Goku, Itachi) | [Nicovic17/vanish_webcam](https://github.com/Nicovic17/vanish_webcam) |
| `memes` | Webcam Memes (Memes, Gojo, Sukuna) | [Nicovic17/webcam_memes](https://github.com/Nicovic17/webcam_memes) |
| `gta` | GTA Webcam Effects (Wasted, Wanted, Vice) | [Nicovic17/gta_webcam_effects](https://github.com/Nicovic17/gta_webcam_effects) |
| `crow` | CrowVanishCam (Itachi Genjutsu) | [JeetInTech/Itachi-Genjutsu--Utakata](https://github.com/JeetInTech/Itachi-Genjutsu--Utakata) |

All the effects are the work of those authors; this hub only launches and hardens them. Full credits, including the libraries they use: [CREDITS.md](CREDITS.md).

The apps live in `apps/` as git submodules (forks of the upstream repos) and are **never edited**;
everything the hub adds is in `core/` and is applied at launch time.

## Install (Windows 10/11)

**Easiest - one line in PowerShell** (works with or without git; installs Python 3.14 and OBS's virtual camera if missing, then everything else):

```powershell
irm https://raw.githubusercontent.com/fracotegato/webcam-effects-hub/main/install.ps1 | iex
```

**Or by hand:** `git clone --recurse-submodules https://github.com/fracotegato/webcam-effects-hub`, **or** "Code > Download ZIP" and unzip, then
**double-click `setup.bat`**. The first run takes several minutes (about 1.7 GB of Python libraries, one environment per app).
It installs Python 3.14 and OBS Studio with `winget` when they are missing (Windows may ask for permission), downloads the four apps
(no git needed), creates the environments, adds the **Webcam Effects Hub** shortcut on the Desktop and ends with a health check
(`python hub.py doctor`, add `--camera` to test the webcam too). Run `setup.bat` again at any time to repair or update.

Then open **Webcam Effects Hub** on the Desktop (or `start.bat`), pick an effect, and choose **OBS Virtual Camera** as the camera in
Teams/Zoom/OBS. Stop OBS's own Virtual Camera first; only one program can feed it. Uninstall: delete the folder and the shortcut.

Manual steps if you prefer: `python hub.py fetch` (sources), `python hub.py setup` (environments), `python hub.py shortcuts`,
`python hub.py run vanish --mode goku`. Python 3.14 is what was tested; 3.13 is accepted.

Why not an `.exe`? The four apps need four different sets of pinned libraries (so four environments, about 1.7 GB with MediaPipe),
and the upstream projects ship no license file, so their code is not ours to redistribute in a prebuilt package. The hub therefore ships only
its own code and fetches the apps from the forks at install time.

## One configuration for every app
`hub.config.json` (override any key in the git-ignored `hub.local.json`):

| key | default | meaning |
|---|---|---|
| `width`, `height` | 1920 x 1080 | size every app outputs (preview + virtual camera); must be even |
| `fps` | 30 | constant output frame rate |
| `fit` | `crop` | how other aspect ratios are fitted: `crop` (centre-crop), `letterbox` (black bars), `stretch` |
| `camera.width/height/fourcc` | 1920 x 1080 MJPG | what the webcam is asked for (MJPG keeps 30 fps on UVC cameras) |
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

Measured on this PC (integrated 1920x1080 MJPG webcam, output 1920x1080@30, panel + all 4 apps): output stays at 30.0 fps, longest gap 38 ms, no gap above 100 ms across 7 effect/app switches. Standalone CPU per app, share of one core, 540p -> 1080p: VanishCam 70 -> 104 %, Memes 84 -> 113 %, GTA 47 -> 91 %, CrowVanishCam 133 -> 189 %; all keep 30 fps. Lower `width`/`height` in `hub.local.json` for a weaker PC. Before the async analysis, VanishCam Naruto ran at 23.8 loop FPS with 52% repeated frames; now 30.0 and 0%.

Small changes in the forks (`VANISH_SYNC_ANALYSIS=1` restores VanishCam's original inline analysis): `webcam_memes/run3.py` and `gta_webcam_effects/gta_camera.py` read size / FPS from the
hub configuration (`try: import hub_config`), falling back to the original constants when run standalone.
`vanish_webcam/async_recognizer.py` runs the 25-100 ms MediaPipe gesture/pose analysis on a worker thread so it no longer
blocks the 33 ms video loop.

## One shortcut, one always-open panel
`python hub.py setup` then `python hub.py shortcuts` creates a single Desktop shortcut, **Webcam Effects Hub**
(`core/hub_main.py`). It opens a small **panel that stays open** and owns the real webcam and the real OBS Virtual
Camera. The apps never touch either of them: they read camera frames from, and write their output frames to, shared
memory, and the panel sends one frame at a fixed FPS to OBS. So Teams/Zoom/OBS keep getting a picture while you switch,
**including when you switch to an effect of another app**: the old effect keeps showing until the new app delivers its
first frame, then the panel hands over and closes the old one. If an app crashes or hangs (no frames for
`health.hang_seconds`) the panel shows the plain camera, restarts it up to `health.max_restarts` times, then gives up
with a message instead of freezing the picture.

The panel shows `A mostrar: <app> - <effect>` (and `a iniciar: ...` while a new one starts), has one card per effect
(click, or press the key on the card), `0` = plain camera (no effect), and **`P` = preview ON/OFF**: OFF hides the app
windows (the apps keep running and keep feeding OBS) so you do not need the preview while in a call. `SPACE`/`V`/`R`/`M`/`F`/`L`
are forwarded to the active effect (also usable with the preview hidden), `Q`/`Esc` quits everything. Switching between
effects of the *same* app is instant (keys are injected, nothing is reopened); starting another app takes about 2.5-3 s
(VanishCam about 7 s: its 4 s background capture), during which the previous effect stays on screen.
`python hub.py shortcuts --all` still creates one shortcut per effect (standalone mode, with the old behaviour: `H`
returns to the `python hub.py menu` launcher), and `hub.config.json` has `camera.index` and `preview`.
Measured on the real webcam with all 4 apps switched in one session: 3631 output frames, longest gap 45 ms, none above 100 ms.

## Switching mode without closing the app
Inside the preview window of **VanishCam**, **GTA Webcam** and **Webcam Memes**: `N` next mode, `B` previous mode, `1`-`9` pick a mode
directly (VanishCam: 1=normal, 2=naruto, 3=particles, 4=goku, 5=itachi; GTA: 1=wasted, 2=wanted, 3=vice, 4=vice_local,
Memes: 1=meme, 2=gojo, 3=sukuna; GTA only the ones that are ready - VICE AI needs an OpenAI key, VICE Local its GPU runtime; in VICE Local the digits stay
the strength keys, use `N`/`B` there). The webcam, the OBS virtual camera and (VanishCam) the captured background and the
fullscreen choice are kept, so the feed to Teams/Zoom/OBS never drops; only the effect's models are rebuilt, which
pauses the picture for about 0.2-1 s (the last frame is repeated meanwhile). Implemented in the forks:
`vanish_webcam/vanish_cam.py` (`next_mode_for_key`, a session shared by `run()` and `run_camera()`) and
`gta_webcam_effects/mode_switch.py`, `webcam_memes/mode_switch.py`.

CrowVanishCam: the hand-seal worker (`AsyncHandSeal`) no longer analyses a still, handless scene back to back (it was
about one core); on a recorded 25 s clip it dropped from 103% to 57% of a core with identical results.

## Detection resolution (optional, off by default)
`core/detect_scale.py` can run MediaPipe on a shrunk copy of each frame (`"detection": {"max_side": 640}` in `hub.local.json`, or `HUB_DETECT_MAX_SIDE=640` for one run). Landmarks stay correct (they are normalised; the face detector's pixel boxes are scaled back; masks are resized by the apps). Per call, on its own, the models use clearly less CPU (segmentation 17 -> 5 ms, face detector 7 -> 2 ms, gesture 28 -> 17 ms) and the results match closely (face box within 4 px, landmarks 3 px on average, person mask 98.5% overlap). But in live runs at 1080p the whole app did **not** show a consistent CPU saving (VanishCam normal: 125/131/134% with it off vs 135/133/131% on, three alternating runs; other apps were noisy or worse in a first single-run comparison), so it stays off until it is proven. The Crow app already shrinks its own frames.

## Updating from the authors
`git submodule update --remote apps/<name>` (after syncing the fork), then commit the new pointer.

## Credits
The effects were written by [@Nicovic17](https://github.com/Nicovic17) (VanishCam, Webcam Memes, GTA Webcam Effects) and [@JeetInTech](https://github.com/JeetInTech) (CrowVanishCam). See [CREDITS.md](CREDITS.md) for the repositories, the libraries (MediaPipe, OpenCV, NumPy, pyvirtualcam, OBS Studio, pygame-ce, ...) and the notes on artwork.

## Licensing
The upstream projects carry no license file. This repo contains only our own code; the apps are
referenced as submodules of forks. VanishCam's packaged EXEs use the author's online license service -
only the local Python version is used here.

## Language
Console output, logs, error messages, on-screen text in the apps and the docs are in English (the forks translate the Italian of the originals; 
on-screen text is plain ASCII because OpenCV fonts have no accents). The panel of the hub is in Portuguese. Left as the authors wrote them: the fake notification cards of the Gojo effect and the Italian WASTED captions (effect content), file names such as `AVVIA_GTA.bat`, and code comments.
