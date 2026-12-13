# App-flow validation snapshot

This records tests of the integrated feature branch, not a claim of production completeness.

## 2026-11-14: any-TV wizard, open providers, engine fixes (SPEC_MINISTV.md waves 1-3)

- Offline + loopback suite: **141 tests, OK** (`python3 -B -m unittest discover -s tests`, run outside the sandbox because tests bind loopback HTTP). `tests/check_release.py` PASS, `rolling/test-piece-store.js` PASS, `node --check` on all inline page scripts PASS.
- New coverage: DLNA SOAP client with discovered endpoints and RenderingControl volume; UPnP description parsing; discovery that survives blocked multicast; onboarding select/diagnose/scan/test-clip; Range parser regression (`\d` digits, suffix ranges, 416 cases); folder and localized episode names; identity merge of torrent + catalogue entries (SQLite v2 migration); preflight DV5/bitrate/track flags; numpy-free offset estimate on a synthetic constant shift; host pacing and challenge pause; Collaps/ashdi parsing; TVmaze/TMDB cards; configurable catalogue mirror; tracker diversity ranking; TV-browser receiver (register, play command, read-only LAN side); settings validation.
- **Not yet verified on devices**: real Minis/iSH run, real TV casting through the new wizard, TV-browser receiver on a real Smart TV browser, Collaps/ashdi live endpoints, offset estimate on real dubs. These need an on-device acceptance pass.

## Passed

- 45 offline tests: SQLite privacy/persistence, local search queue/cache/rate-limit, HTTP acquisition, real pause/resume of a reader, API validation, voice discovery, cancellation generations, failed Play cleanup, foreign URI protection and producer pause precedence.
- Live local TinySearch API query against two public providers returned 38 results without source errors. Repeated queries use local cache.
- Normal provider browser flow discovered 20 available voiceovers, including three Ukrainian choices. Selecting Ukrainian 1+1 returned the source of the actually selected player option. No challenge solving, cookie extraction or URL deobfuscation was used.
- Official public Sintel torrent → isolated SessionManager → actual segment buffer → progressive MPEG-TS response: readiness exceeded 12 seconds; Range returned HTTP 206 and exactly 1024 requested bytes. Selected source identity stayed unchanged.
- Resume smoke test sought the same public sample from stored second 20 and produced a new buffer. Keyframe precision is approximate, not frame-exact.
- Stream listener was tested bound to the phone's chosen Wi-Fi interface, with no TV commands.
- Full sequential keep download used bounded Range windows rather than a single large HTTP read. Retained file: 129,241,752 bytes; SHA-256 `1dc6f2ca9762dfcc7d1b1843129a3e4f351d1fe935dea2241c7b359c11ebc1d8`, matching the official sample already checked independently.
- Keep without TV does not need a mux/preview stream. Stop removes temporary caches, not the retained file. Earlier combined acquisition/buffering was also exercised on the public sample.
- Python/JavaScript syntax and release hygiene checks passed. Media, credentials, signed runtime URLs, private addresses, SQLite/history, logs and node_modules remain excluded from Git.

## Still require acceptance tests / remaining limits

- Actual casting from the NEW app UI has not been tested on the owner's TV. The earlier standalone live prototype was tested on TV; these are different verification scopes. TV control endpoints were not reachable during the latest app checks.
- Native iOS lock-screen/Control Center integration is not implemented. CLI music/player controls are not a DLNA remote-command bridge.
- Automatic content-based alignment/tempo correction is not wired into the new session pipeline. External audio is explicitly unverified; manual offset support is not a proof of lip sync.
- Keep retains the original source file. An external web voice is not guaranteed available offline and its URL may expire.
- Full catalogue/episode selection, multi-file torrent selection, precise seek and long-runtime cleanup are incomplete or not acceptance-tested.
- A fixed 1 GiB transient safety cap can stop a high-bitrate remux before the configured time window is reached; time retention is not a guarantee independent of byte budget. No full 80+ GiB remux test has been performed.
- Virtual HTTP length is a player-compatibility technique, not actual media size or allocated storage. EOF, cache-boundary seek and device-specific behavior remain experimental.
- Forced process termination, suspension and iOS background execution cannot guarantee continuous operation. Graceful API shutdown is implemented, but force-kill recovery is not equivalent to a native background service.

## Visual verification boundary

The latest headless WebKit navigation/screenshot check did not complete. A minimal `about:blank` page with plain text and no application scripts also timed out on screenshot, so the renderer failure was not isolated to minisTV code. No latest UI screenshot is claimed. The HTTP APIs were checked independently. External font downloads were removed and frontend functions were placed in a closed scope so they do not replace native `window.history`. A foreground/on-device visual check is still required.

## Original tinyTV screen port — latest checks

- Original cinema HTML/CSS/navigation and original remote were mounted over local adapters. `/` opens cinema, `/remote` opens the remote, `/?inkino=1` serves the embedded remote, and `/legacy` preserves the prior technical dashboard.
- Real UI search for `КітПес` displayed a poster card after resolving the local alias to `CatDog`. A normal card click opened the original title screen with four seasons, episode buttons, two Ukrainian voice choices and the main iPhone playback button. Screenshots and DOM checks were executed; this is stronger than only checking the JSON API.
- A visual defect was found: WebKit held the original fade animation at time zero with card opacity 0. Static visible cards now use `animation:none;opacity:1`; a screenshot confirmed the card became visible.
- New original-flow E2E with an official Sintel HTTP fixture: catalogue card → title/voice contract → real `SessionManager` → 17.833-second actual HLS buffer → same-origin phone playlist. Resume base was 20; a checkpoint at 30 updated both persisted history and the producer's playhead. No TV RPCs were sent.
- History/continue acceptance test reopens SQLite and checks the exact last second, season, episode and voice. Unopenable rows from the previous technical prototype remain in SQLite but are not shown as broken continue cards.
- Torrent sources no longer silently select the largest file in a pack. An explicit file index or unambiguous season/episode match is required. Additional source/voice mixing requires visible confirmation while automatic alignment is unverified; the selected release itself is not downgraded.
- Full physical video/audio playback in the new original UI and all device-specific TV behavior still require acceptance. Optional original discovery/recommendation and Mac-only surfaces are not fully ported; do not claim complete parity with every tinyTV feature. The unconnected recommendation tab is hidden rather than shown empty.
- No silent-audio lock-screen workaround is included. System Media Session is attached only to a real local video element, not represented as a native TV remote bridge.

## Direct wake / restart configuration correction

- The launcher now loads only whitelisted private runtime settings from `.local/runtime-env.json` (0600). Wi-Fi host/bind address is refreshed from `en0`; absent Wi-Fi uses loopback for phone playback instead of advertising a cellular address. TV casting rejects loopback explicitly.
- Original remote Power is now an idempotent wake action. When the TV's direct MQTT port is already reachable it sends no power toggle; otherwise it sends a configured MAC's Wake-on-LAN packet directly from iPhone. Packet delivery alone is not called a confirmed wake. MAC/broadcast configuration is private, not embedded in source.
- A real direct-iPhone TV run was checked after repairing missing host configuration: Mentalist S01E01 with Ukrainian provider voice reached a real increasing DLNA position. A Pause test stayed at second 56 across a later read; Play then advanced to second 90. home server was not used.
- The automation browser's local-video test is still not a physical foreground playback acceptance test: its document reported `visibilityState=hidden`, readyState 0 for both HLS and a simple local MP4. No visible phone playback success is claimed from this diagnostic.
