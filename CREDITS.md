# Credits

The effects, models of behaviour and assets in this project were made by other people. The hub only adds
the launcher, the shared camera layer, the control panel, the installer and the tutorial.
If you are an author listed here and want something changed, added or removed, please open an issue.

## The four apps (original authors)

| App | Original repository | Author | Fork used by the hub |
|---|---|---|---|
| VanishCam (Normal, Naruto, Particles, Goku, Itachi) | [Nicovic17/vanish_webcam](https://github.com/Nicovic17/vanish_webcam) | [@Nicovic17](https://github.com/Nicovic17) | [fracotegato/vanish_webcam](https://github.com/fracotegato/vanish_webcam) |
| Webcam Memes (Memes, Gojo, Sukuna) | [Nicovic17/webcam_memes](https://github.com/Nicovic17/webcam_memes) | [@Nicovic17](https://github.com/Nicovic17) | [fracotegato/webcam_memes](https://github.com/fracotegato/webcam_memes) |
| GTA Webcam Effects (Wasted, Wanted, Vice) | [Nicovic17/gta_webcam_effects](https://github.com/Nicovic17/gta_webcam_effects) | [@Nicovic17](https://github.com/Nicovic17) | [fracotegato/gta_webcam_effects](https://github.com/fracotegato/gta_webcam_effects) |
| CrowVanishCam (Itachi Genjutsu) | [JeetInTech/Itachi-Genjutsu--Utakata](https://github.com/JeetInTech/Itachi-Genjutsu--Utakata) | [@JeetInTech](https://github.com/JeetInTech) | [fracotegato/Itachi-Genjutsu--Utakata](https://github.com/fracotegato/Itachi-Genjutsu--Utakata) |

All gesture logic, effects, rendering, sounds and artwork inside `apps/` are the work of those authors.
Our forks only translate messages to English and make small, documented changes (read the frame size and FPS from the
hub configuration, mode switching, an asynchronous recogniser in VanishCam, hand-seal gating in CrowVanishCam).
The history of each fork keeps the authors' original commits.

None of the four repositories ships a license file, so their code is **not** redistributed in the hub's release files:
`Setup.exe` and the portable zip contain only the hub's own code and download the apps from the forks at install time.

## Libraries and tools the apps rely on

These are installed from PyPI (or by `winget`) on your machine; nothing from them is bundled in this repository.

| Project | Used for | Link |
|---|---|---|
| Google MediaPipe | Hand, face and body landmark / segmentation models (the `.task` models in the apps come from it) | [google-ai-edge/mediapipe](https://github.com/google-ai-edge/mediapipe) |
| OpenCV | Camera capture, image processing, drawing | [opencv.org](https://opencv.org/) |
| NumPy | Frame arrays and maths | [numpy.org](https://numpy.org/) |
| pyvirtualcam | Sending frames to the virtual camera | [letmaik/pyvirtualcam](https://github.com/letmaik/pyvirtualcam) |
| OBS Studio (Virtual Camera) | The virtual camera device that Teams, Zoom and others read | [obsproject.com](https://obsproject.com/) |
| pygame / pygame-ce | Sound effects in VanishCam and Webcam Memes (we install `pygame-ce`, a drop-in fork, for Python 3.14) | [pygame-community/pygame-ce](https://github.com/pygame-community/pygame-ce) |
| Pillow | Image loading and text drawing | [python-pillow/Pillow](https://github.com/python-pillow/Pillow) |
| SciPy | Numerical routines in CrowVanishCam | [scipy.org](https://scipy.org/) |
| python-sounddevice | Sound output in CrowVanishCam | [spatialaudio/python-sounddevice](https://github.com/spatialaudio/python-sounddevice) |
| ModernGL | GPU rendering of the 3D crows in CrowVanishCam | [moderngl/moderngl](https://github.com/moderngl/moderngl) |
| PyInstaller | Builds `WebcamEffectsHub-Setup.exe` in our release workflow | [pyinstaller.org](https://pyinstaller.org/) |
| GitHub Actions and GitHub Pages | Release builds and the tutorial site | [github.com](https://github.com/) |

Each project is under its own license; read it on the project's page before redistributing it.

## Artwork and characters

The effects are fan-made and inspired by characters, games and brands that belong to their owners (Naruto, Dragon Ball,
Jujutsu Kaisen, Grand Theft Auto and others). This project is not affiliated with or endorsed by any of them.
VanishCam's README notes that its wooden-log illustration was generated with an image tool, and that the smoke is drawn
procedurally in real time.

## Hub

Hub code (`core/`, `hub.py`, installer, tests, tutorial) is by [@fracotegato](https://github.com/fracotegato), written with Claude Code.
