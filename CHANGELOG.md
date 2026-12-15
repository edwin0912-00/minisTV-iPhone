# Integrated edition

## Engine changes

- Fixed `Range` parsing in `rolling/session_source.js` (the regex matched literal `\d` instead of digits, causing 416 errors on keep and seek requests).
- `keep` mode no longer requires 2x free disk space: the piece ring is capacity-bounded and completed files are copied once.
- Series pack matching: recognizes `S01E02`, `1x02`, `Season 2/03.mkv`, and `Сезон 1/Серія 05`; ambiguous packs prompt for explicit file selection.
- External audio tracks align at stream start (`-ss` + `adelay`, AAC) instead of stream-copy `-itsoffset`. Added pure-Python offset estimation (`app_core/audio_sync.py`) and SQLite-persisted manual nudge offsets.
- Added `preflight.py`: probes container headers with `ffprobe` for Dolby Vision profile 5, bitrate > 36 Mbit/s, and audio/subtitle tracks requiring transcode.
- Unified film identity (`identity.py`, SQLite v2): watch history and Resume work for P2P sources even without a catalog page.


The phone UI, session manager, local search and compatibility evidence are included together. Media files and private runtime settings are excluded.
