# tinyTV parity: playback, voices, sync, local memory

Read-only source extraction (runtime tests of original tinyTV were not performed). Line numbers refer to the checked-in local reference tree; no credentials, signed URLs, IPs, or personal viewing records are reproduced.

## Product flow (observed)

1. Discover/search a title, inspect candidate sources, choose a result. `search/mcp.py:246-259,276-294,319-336` models `get` and `watch`; `search/searchd.py:12-17` documents jobs and P2P download actions. Kino's link resolution also consults history/favorites: `kino.html:701-728`.
2. Open a source detail view. The selector is for **voiceover/translator**, not a generic language filter: available translators are UA-first sorted; a selected short list appears as inline buttons, longer lists open a numbered/list sheet. `kino.html:718-766` (especially 750 onward).
3. Choose episode/quality/voice. Existing user choice is preferred; otherwise a Ukrainian-named translator is selected by default for non-series when available, else source default. On translator change, series episodes are reloaded for that translator. `kino.html:718-720,750-766,778+`.
4. Start or continue: if same media is already on TV, opening details does not restart it; switching voice on that title seeks from current TV position. Otherwise resume stored position only after >30 seconds and if not marked seen; offer “from beginning”. `kino.html:724-747,739-763`.
5. Playback controls: cast state has position/duration/playing; seek -10/+30 and scrub; audio track dropdown posts selected track index (`phone.html:588,591,603-605`). Pause/resume/stop are explicit. Stop offers an undo snapshot (`phone.html:595-596`). Lock-screen/Watch controls synchronize to cast position, correcting drift when >3 seconds; actions relay play/pause/seek to core API (`np.js:29-45,60-75`).
6. On completion/return, history card shows progress or “watched”; selecting it resumes via `?resume` (`kino.html:500,624-642`). Search recents are a separate concept (`searchd.py:393-407`; `mcp.py:90`).

## Voice, timing and media session model

- Voice/source identity: title/source URL, translator ID and display name, season/episode, quality, poster; observed state snapshot keys in stop undo include `kino.id,url,title,poster,season,episode,quality,translator,translatorName` (`phone.html:595-596`). A source can expose multiple audio tracks; user selection submits numeric track index (`phone.html:588`). Keep source translator choice distinct from in-file audio track choice.
- Resume position: title/source/episode + position; resume threshold >30s, seen-state suppresses resume (`kino.html:739-747`). Active cast reports title, duration, position, playing (`np.js:60-75`).
- Alignment: dub-to-picture model is `s = ratio*t + c` (source audio second as function of video second), with piecewise segments `{t,c}` for cuts/reel joins. `audiosync.py:4-11,103-140`. It searches audio correlation, uses 20–30s windows and quality threshold 12; records `ratio`, segments; verify samples across film (`audiosync.py:86-140,147+`). Alignment worker status JSON has `state=sync|ready|done|error`, `until` rendered video second, ratio, segments (`audiosync.py:4-8`).
- Switch planning/keeper copy chosen voice ahead of playback and ultimately muxes it with video when complete: `switchplan.py:3,110,215`; `keeper.py:93-106,163`. This is not just UI track switching; source may be distinct and need synchronization.

## Persistence/recovery rules observed

- Browser-local persistent keys: `tinytv.out` stores an output selection object, JSON parse/stringify with try/catch (`kino.html:536-537`); `tinytv.screen` stores a screen identifier (`screen.html:29,37`); `npOff` toggles Now Playing (`np.js:9,87-88`). These do **not** establish that playback history itself is local.
- Kino home/history, favorites/bookmarks, recent links are obtained from `/api/kino/home` and rendered (`kino.html:596,624,706`); persistence backend is not proven by these UI lines. Search recent jobs similarly come from search service (`searchd.py:393-407`). Do not claim these are device-local without backend implementation evidence.
- P2P actions distinguish remove (files remain) from remove_data (delete data only on explicit user request); keep moves TV engine source into the configured downloader (`mcp.py:53-55,309+`; `trclient.py:42-46`). Pause/resume are supported (`searchd.py:313-330`).
- Stop is reversible briefly via UI undo snapshot (`phone.html:595-596`); resume state is per-media position/history; do not conflate active session snapshot, saved watch history, search recents, and downloaded-file inventory.

## Download/play semantics and portability

Original supports two different intents: immediate playback/watch and acquisition via `get`/download; season selection limits wanted files, and download status includes progress, speed, ETA, free disk (`mcp.py:33-55,297-304`; `searchd.py:12-17`). A streaming/rolling buffer and a persistent completed file are different product modes. Keep both as explicit options pending product decision; enforce quota/free-space checks, bounded buffer retention, cancel cleanup policy, and clear “remove metadata vs delete data” confirmation. No source evidence justifies choosing one.

Mac-only/dependency-bound parts: `search/trclient.py` wraps Transmission RPC and credentials from config (lines 16-18,25+); `keeper.py` uses local filesystem, subprocess/ffmpeg and AC3 mux; `audiosync.py` invokes bundled ffmpeg and NumPy (`audiosync.py:13-17,22-41`). Those are not directly portable to iPhone. Port interfaces, not implementation: `MediaSourceProvider` (URL/manifest/metadata), `DownloadEngine` (bounded vs persistent storage, pause/resume/cancel/quota), `AudioTrackProvider`, `AlignmentEngine` (platform-native audio processing or server worker), `PlaybackEngine` (AVPlayer/seek/track selection), and `LocalLibraryStore` (SQLite/Core Data with atomic position checkpoints). Persist source identity, voice/track ID, alignment map/version, playback position, duration, completion/seen flag, download mode/state, byte budget and last-updated timestamp locally; restore interrupted playback and downloads only when source is still resolvable.

## Prototype parity (release tree)

- **Partial/confirmed:** release has title search and voice metadata extraction (`tsearch.py:103-106,132`), server/panel and rolling buffer components (`server.py`, `rolling/buffer_controller.py`, `rolling/piece-store.js`). These establish source discovery/rolling-stream experiments, not a full user history/resume feature.
- **Missing/not evidenced in release:** source's rich translator chooser and selected voice/episode workflow; source-specific saved resume/seen history and local library; robust end-to-end voice alignment map + verify + final mux; user-facing cancel/keep/delete policies and durable completed-download management. Do not infer functionality from files in the active prototype outside release tree.
- **Runtime:** original app was not launched or tested; this report is source inspection only.

## Porting checklist / state machine

`idle → searching → sourceChosen → voiceChosen → preparing (buffering/downloading/alignment) → playing ↔ paused → completed`; allow `cancelled` from preparing/downloading and `stopped` from playback. On restart, recover only durable download/session records; offer resume from saved position (and “from start”), retain voice choice if valid, surface missing source/alignment failure. Keep local entities separate: `Title`, `Source`, `Voice/AudioTrack`, `AlignmentMap`, `PlaybackSession`, `DownloadJob`, `WatchHistory`, `SearchJob`. Write periodic position checkpoints and completion/seen separately; deletion of downloaded bytes must be explicit and must not silently erase watch history.
