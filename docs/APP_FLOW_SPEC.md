# minisTV — full local app flow (approved scope)

This document describes a full local Minis version of the useful media workflow, both bounded streaming and full retained downloads, selectable available voices, timing/sync monitoring and local memory/history. TinySearch must run locally. Keep the existing live prototype untouched while developing in the integrated app.

## Main user flow

Search → asynchronous TinySearch job/results → choose release → choose embedded track or external voice → choose `bounded` / `keep` → disk and codec preflight → metadata/acquisition → alignment check (or explicitly unverified/manual offset) → buffer → explicit TV play → position, pause, seek and buffer status → resume/history → keep/delete controls.

Do not mark unmeasured audio alignment verified. Do not silently downgrade the selected release. A format hint from an index is not ffprobe evidence. A cloud API or home server is not the primary store or orchestrator.

## Local structure and contracts

`app_core/` modules are independent of the live `panel` deployment. Default persistent path is `.local/` inside this checkout, configurable by `MINIS_TV_STATE_DIR`; excluded from Git. Python standard-library SQLite, atomic private files and no third-party cloud storage. Existing active runtime is a different checkout and ports; do not alter it during tests.

### Store

`app_core/store.py`: `Store(path=None)` uses a private SQLite database (WAL, FK, transactional writes).

- `create_session(film: dict, release: dict, mode: str, audio: dict | None = None) -> dict`
- `get_session(session_id) -> dict | None`
- `list_sessions(limit=50) -> list[dict]`
- `update_session(session_id, **changes) -> dict`
- `update_progress(session_id, position, duration=None, **metrics) -> dict`
- `save_voices(film_key, voices: list[dict])`; `get_voices(film_key) -> list[dict]`
- `add_event(session_id, kind, data=None)`; `get_events(session_id, limit=100)`
- `get_setting(key, default=None)`; `set_setting(key, value)`

Session fields: id, film, release, mode (`bounded` or `keep`), audio, state, position, duration, progress, buffer, alignment, error, created_at, updated_at. State enum: idle, metadata, acquiring, aligning, buffering, playing, paused, completed, stopped, error, needs_verification, needs_space. Preserve provider identifiers and selected voice labels. Treat runtime signed URLs as private local data; never put them in repository examples/logs. JSON limits and input validation required.

### Search

`app_core/search.py`: `SearchService(state_dir=None, script=None)`.

- `submit(payload: dict) -> job dict` (nonblocking; query/original/film/sources)
- `get(job_id) -> job dict | None`
- `recent(limit=20) -> list[dict]`
- `sources() -> list[dict]`
- `close()`

Jobs: id, query, state (queued/running/done/error), created_at/updated_at, items, count, errors, cached, source statuses. Local subprocess tsearch.py, no `--job`, no remote searchd and no `tinytv` source. Cache 10 minutes, recent jobs bounded on disk, source query gap >=10s, no background crawling/challenge bypass. Results keep exact release hash/size/quality/audio hints and provider URL; metadata remains unverified until media inspection.

### Session orchestration

`app_core/session.py`: `SessionManager(store, state_dir=None)` with `prepare(payload)`, `start(session_id, cast=False)`, `pause(session_id)`, `resume(session_id)`, `stop(session_id)`, `status(session_id)`.

Media process adapters may be fake in offline tests. No new automatic TV commands while development tests run. Use new configurable ports/runtime directories, not the active live session. Selected source must persist unchanged; missing audio/space/provider permission is an explicit state, not fallback to a different release.

`bounded`: 256MiB piece cache and configured combined output cap. `keep`: preflight against full selected file + working headroom; stop with `needs_space` rather than run out of disk. Persist retained data per source/session; never erase a kept download on restart. Sequential acquisition should only select bounded forward chunks, not all pieces simultaneously. Whole-file export may require extra disk; show this honestly.

### Native controls boundary

Existing CLI apple-media controls system music; apple-player controls its own AVPlayer sessions. Neither exposes a system MPRemoteCommandCenter → DLNA event bridge. A large persistent app pause/play control with real TV polling is supported now. Lock-screen/Control Center integration is not yet an implemented capability; no silent-audio tricks or fake local playback.

## Validation and delivery

Offline tests for persistence/restart/isolation/space failures, async search cache and rate-limit, source identity and explicit state transitions; no live TV side effects. Keep code additions modular, review before starting a new app server. Commit to feature branch and publish only source/docs; never media, state, credentials, private addresses or signed stream URLs. Long-runtime rolling cleanup and precise TS seek remain known limitations until verified.
