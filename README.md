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

## What `core/` adds
- `robust_capture.py` - replaces `cv2.VideoCapture`: frames are read on a dedicated thread and the camera
  is reopened automatically if it stalls (previously a stalled `capture.read()` froze the app forever).
- `launch.py` - runs an app's entry script unmodified with the above plus muted sound.

## Updating from the authors
`git submodule update --remote apps/<name>` (after syncing the fork), then commit the new pointer.

## Licensing
The upstream projects carry no license file. This repo contains only our own code; the apps are
referenced as submodules of forks. VanishCam's packaged EXEs use the author's online license service -
only the local Python version is used here.
