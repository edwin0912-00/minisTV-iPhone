# minisTV integrated app panel

Implemented in `panel/api.py`, `index.html`, `style.css`, `app.js`, and `launch.py` in the integrated app.

## Flow and routes

- Search form submits `POST /api/search/jobs` and polls `GET /api/search/jobs/<id>`; source health from `GET /api/sources`. Cards preserve the chosen release object, show provider/size/seeder counts, and label index format hints as unverified (not ffprobe).
- Release sheet chooses `bounded` or `keep`, embedded or external audio. Optional provider discovery uses `GET /api/voices?url=` and resolution `POST /api/voices/resolve`. Missing `app_core.voices` reports `unsupported` (501 for resolve), never fabricates availability. Provider URL is a runtime-only request value, not app logging.
- Create/preflight via `POST /api/sessions`; session reads/actions at `GET /api/sessions/<id>` and `POST /api/sessions/<id>` with start/pause/resume/stop. `start` requires an explicit boolean `cast:true` (replace TV playback after buffering) or `cast:false` (download/buffer only); selection/preparation alone never starts. History is `GET /api/history` (also session listing at `/api/sessions`). Local preferences use allowlisted `GET/POST /api/settings`; secret keys are not readable or accepted.
- Legacy `/api/remote`, `/api/playback`, `/api/seek`, `/api/dlna`, `/api/search`, and `/api/status` retained. No CORS. App state-changing routes require loopback origin/host and JSON. Errors avoid echoing request URLs/credentials.
- Fixed bottom dock reports actual session acquisition/buffering/playback state and invokes real session pause/resume. Start confirmation separately offers TV playback or acquisition without changing the TV. The remote page preserves direct TV Play/Pause/Stop and approximate/player-dependent seek. Alignment stays `unverified` unless measured; an accepted Play RPC is not proof of visible video.

## Explicit integration limits

The selected source now connects through `SessionManager` → isolated torrent/HTTP acquisition → `ffmpeg-ish` copy-only HLS → one progressive TS URL. Actual segment durations gate readiness; TV SetURI/Play is sent only after explicit `cast:true`. Keep mode checks approximately two copies plus 512 MiB headroom; completed original files are retained with a source-identity manifest. Native iOS lock-screen/Control Center control is not implemented. Automatic content-based audio alignment is not integrated: the UI must keep it marked unverified. An external voice is resolved live from the normal player; verification challenges are handed to the user. Keep mode currently retains the original source file, not a guaranteed offline remux with an externally hosted voice. New app TV casting and long-runtime cleanup still need device acceptance testing; the original live prototype remains separate. Resume seeks to a keyframe near the stored time, not a guaranteed exact frame. Multi-file/episode selection and complete catalogue parity are not finished. The TS virtual-length workaround and EOF/cache-boundary limitations are experimental; do not present them as production-complete streaming.

## Run and verify

Launcher serves only the panel; it does not launch media services. `MINIS_TV_PANEL_PORT` defaults to 18910; use a development port such as 18910. Persistent state defaults to `.local/`, configurable through `MINIS_TV_STATE_DIR`. Do not start against the live 18910 during development. Offline `tests/test_app_api.py` uses a port-0 test server and fake store/search/session/TV boundary; it sends no TV commands and launches no download child process.
