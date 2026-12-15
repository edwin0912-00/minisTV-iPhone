<div align="center">

# minisTV

**A TV remote and media server that run on your iPhone inside Minis.**

[Setup](#run-on-iphone) · [Playback](#one-session-three-destinations) · [Checks](#verification) · [Home use](docs/SOURCES.md)

<img src="docs/media/setup.gif" width="31%" alt="Choose a screen and check Wi-Fi">
<img src="docs/media/pair.gif" width="31%" alt="See which controls the discovered TV supports">
<img src="docs/media/watch.gif" width="31%" alt="Move from the remote to the active player">

</div>

*Captured from this build’s [setup wizard](panel/tiny/setup.html) and [phone remote](panel/tiny/phone.html) with sample state, no TV. The discovery example has transport and volume but no verified wake support.*

## One session, three destinations

Open the catalog at `/`. Choose **/setup** to watch on the iPhone, pick a DLNA renderer, or connect a television browser. Open **/remote** to pause or seek without losing the current position. The standalone flow runs on the phone without an always-on computer.

| Question | How the app decides |
| --- | --- |
| Can this TV change volume? | [Compatibility](app_core/tv_compatibility.py) checks RenderingControl separately from playback. A brand name alone enables nothing. |
| Which episode will play? | [File selection](rolling/file_selection.js) checks season and episode. An ambiguous pack needs your choice. |
| Will playback fill the phone? | [Piece storage](rolling/piece-store.js) bounds the piece ring cache (256 MiB default in [session source](rolling/session_source.js)), with a 1 GiB transient stream output cap and 512 MiB keep headroom ([process backend](app_core/process_backend.py)). |
| Can I return tomorrow? | [SQLite storage](app_core/store.py) keeps history and progress in the local state directory. |

```mermaid
flowchart LR
  A[Phone panel] --> B[Local Python API]
  B --> C[Session manager]
  C --> D[Bounded P2P or HTTP input]
  D --> E[FFmpeg]
  E --> F[Phone player]
  E --> G[DLNA or TV browser]
```

## Verification

| Check | Result |
| --- | --- |
| Python discovery, API, session and playback tests | 150 passed on macOS with loopback fixtures (`python3 -B -m unittest discover -s tests`, 26 test files) |
| Node piece store | Passed capacity, LRU eviction, header retention, HTTP 410 and cleanup checks (`node rolling/test-piece-store.js`) |
| Physical TV, background playback and iOS suspension | Not verified for this release. Keep Minis active during playback. |

## Run on iPhone

Use a Minis environment with Python 3, Node, npm and FFmpeg. This is a developer project, not a signed iOS application.

```sh
apk add python3 nodejs npm ffmpeg py3-paho-mqtt
(cd rolling && npm ci --bin-links=false --no-audit --no-fund)
FFMPEG_BIN=ffmpeg python3 panel/launch.py
```

Open [the local panel](http://127.0.0.1:18910/) on that device. The launcher starts the panel without starting a stream. The setup wizard’s video test replaces current playback only when explicitly selected. See [configuration](config.example.json) for environment variables. Keep certificates, media and the local database out of Git.

```sh
python3 -B -m unittest discover -s tests
node rolling/test-piece-store.js
python3 -B tests/check_release.py
```

Free client for home use only. Intended for non-commercial viewing. [Source terms and acknowledgments](docs/SOURCES.md) · [Technical notes](docs/APP_UI.md) · [Changes](CHANGELOG.md)

## Authorship and rights

Original project code by [Edwin Novak](https://github.com/edwin0912-00). Publication grants no additional license to reuse, modify or redistribute this work. Existing licenses, contributor rights and third-party notices remain in effect. See [source adapters and terms](docs/SOURCES.md).
