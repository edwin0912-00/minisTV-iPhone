# minisTV Spec-Driven Architecture & Mega-Plan (v2 Portable Core)

Target runtime: **iPhone Minis** (Alpine/iSH userland on iOS: `python3`, `nodejs`, `npm`, `ffmpeg` -> `ffmpeg-ish`, optional `py3-paho-mqtt`, `minis-open`, `minis-browser-use`) and standard Linux/macOS shells for open-source portability.

Repository rule: **100% Open-Source Safe & Maximum User Freedom**. Zero private IPs, MACs, Tailscale URLs, cookies, client certificates, keys, or media fixtures in Git. Zero CAPTCHA/Cloudflare/Anubis bypasses. Zero `VideoToolbox`, `WKWebView`, `ScreenCaptureKit`, `Transmission`, `numpy`, or sparse-file requirements. Do NOT impose artificial client/UI lock-ins: users can configure any public catalog mirror, any DLNA/TV endpoint, custom TinySearch servers, direct magnets/HTTP streams, buffer/cap/mode limits, UI language (`uk`/`en`), and audio/subtitle/sync choices freely while keeping local filesystem/path-traversal/SSRF/CSRF safety intact.

---

## 1. Confirmed Architectural Decisions & Scope

1. **Core Base**: Evolve `minisTV` (`app_core/` + `rolling/` + `panel/tiny/`) as a modular, dependency-light engine (`Python 3.9+` stdlib + `torrent-stream` + `ffmpeg-ish`).
2. **Open Provider Boundary (`app_core/providers/`)**: Keep core neutral and add configurable adapters for `TinySearch` (5 public trackers + optional remote TinySearch URL), `altsrc` (`ashdi`, `Collaps` with desktop Safari UA + keyframe landing), configurable catalog mirror (`hdrezka.la` / `rezka.ag` via settings, optional `minis-browser-use`), and metadata (`TVmaze` unauthenticated + optional `TMDB` when user supplies an API key).
3. **Any-TV Connection & Wizard (`/setup` + `/screen`)**:
   - Combined iOS-safe TV discovery: best-effort UDP SSDP `M-SEARCH`, concurrent non-blocking TCP `/24` port sweep (`38400, 49152-49155, 9197, 8001, 8002, 3000, 3001, 8060, 8008, 52323, 36669, 1925, 7676`), UPnP XML description parser (`AVTransport:1` + `RenderingControl:1` `controlURL`s), brand REST info inspection (Samsung/Sony/Roku friendlyName & optional MAC without needing `arp`), and manual IP/URL fallback.
   - 4-step Onboarding Wizard (`/setup`) with interactive diagnostic questionnaire (`on_wifi`, `tv_on`, `allow_popup`, `vpn_or_ap_isolation`, target preference) and 5-second local test-clip verification cast.
   - Generic DLNA works out of the box with zero PIN/cert (`SetAVTransportURI`, `Play`, `Pause`, `Stop`, `Seek`, `GetPositionInfo`, `GetTransportInfo`, `RenderingControl:GetVolume/SetVolume/SetMute`). Brand remotes (Hisense MQTT, etc.) remain optional enhancements never gating DLNA status.
   - Fallback TV Browser Receiver (`/screen`) for smart TVs, Chromecast/Android TV browsers, or hotel AP-isolated Wi-Fi, plus iPhone Safari HLS / AirPlay (`/api/sessions/<id>/phone.m3u8`).
4. **Audio Alignment Without `numpy`**:
   - Dual-playlist HLS (`Collaps`): exact `#EXTINF` keyframe boundary math (`AVStart`).
   - Cross-source dubs (`audio_sync.py`): pure-Python `array('h')` 100 Hz RMS envelope cross-correlation across two short 45s windows (<2 MB RAM), detecting offset & flagging PAL/cut mismatches + persisted `±0.1s` manual nudge in SQLite.
   - Server-side `-ss` restart on `cast/seek` and `phone/seek`.

---

## 2. Canonical Contracts Between Modules (Strict Wave Interfaces)

### A. Discovery, DLNA & Runtime Config (Lane 1A -> Waves 2 & 3)
- `app_core/runtime_config.py`:
  - `detect_wifi_network()` -> `{'ip': str, 'subnet': str | None, 'on_wifi': bool, 'interface': str}` (parses `ip addr show en0` first, falls back cleanly to `ifconfig en0`, defaults to `127.0.0.1` with `on_wifi=False` off Wi-Fi).
  - `load_runtime_env()` / `save_runtime_env(updates)`: whitelisted keys including `MINIS_TV_IP`, `MINIS_TV_HOST_IP`, `MINIS_TV_PANEL_PORT`, `MINIS_TV_MODE`, `MINIS_TV_CONTROL_URL`, `MINIS_TV_RENDERING_URL`, `MINIS_TV_NAME`, `MINIS_TV_WAKE_MAC`, `MINIS_TV_CATALOG_BASE`, `MINIS_TV_TMDB_KEY`, `MINIS_TV_TINYSEARCH_URL`. Atomic `0600` writes.
- `app_core/dlna_client.py`:
  - `DlnaClient(host='', control_url='', rendering_url='', timeout=5)`:
    - `call(service_kind, action, body='', read=False)` where `service_kind` in `('av', 'rc')`. Uses dynamic `control_url` / `rendering_url` (only falls back to `http://{host}:38400/upnp/control/mingusavtr` when `host` is set and `control_url` is empty).
    - Helper methods: `set_av_transport_uri(uri, title='minisTV', mime='video/mp2ts', dlna_flags=...)`, `play()`, `pause()`, `stop()`, `seek(seconds)`, `get_position_info()`, `get_transport_info()`, `get_volume()`, `set_volume(level)`, `get_mute()`, `set_mute(muted)`.
- `app_core/tv_discovery.py`:
  - `discover_tvs(subnet=None, host_ip=None, timeout=2.5, manual_ips=None)` -> `{'devices': [{'ip', 'name', 'manufacturer', 'model', 'brand', 'protocols', 'control_url', 'rendering_url', 'mac', 'udn', 'port'}], 'ssdp_blocked': bool, 'scanned_subnet': str | None}`.
  - `inspect_tv(ip, port_hint=None)` -> device dict or `None` (fetches UPnP root/SCPD XML or brand JSON on `8001`/`8060`/`sony/system`). Never crashes on `PermissionError` or unreachable hosts.
- `app_core/onboarding.py`:
  - `OnboardingManager(store, dlna_factory=..., test_clip_builder=...)`:
    - `status()` -> `{'configured': bool, 'step': str, 'wifi': dict, 'tv': dict, 'mode': str, 'capabilities': dict}`
    - `scan(manual_ip=None)` -> discovery result + diagnostic hints
    - `diagnose(answers: dict)` -> `{'status': str, 'summary': str, 'actions': [str], 'recommended_mode': 'dlna'|'screen'|'phone'}`
    - `select_device(payload: dict)` -> persists `tv_ip`, `tv_name`, `tv_brand`, `tv_control_url`, `tv_rendering_url`, `tv_mode`, `tv_wake_mac` into SQLite settings & updates runtime env/DLNA target.
    - `send_test_clip(stream_host_ip, port=0)` -> builds a tiny 5s valid `.ts` clip locally (via `ffmpeg-ish` `lavfi` or deterministic minimal TS packet bytes when `ffmpeg-ish` absent in test), serves it momentarily on HTTP and calls DLNA `SetAVTransportURI` + `Play`. Returns `{'ok': bool, 'clip_url': str, 'message': str}`.
- `app_core/tiny_remote.py`:
  - `RemoteBridge(state_provider, status, playback, soap, tv_command, dlna_client_provider=None)`:
    - Queries DLNA `GetTransportInfo` + `GetPositionInfo` + `GetVolume` *independently* of MQTT pairing whenever TV IP / DLNA is configured (`offline=False` if either DLNA OR MQTT answers!).
    - Routes volume/mute & playback keys (`KEY_PLAY`, `KEY_PAUSE`, `KEY_STOP`, `KEY_RETURNS`, `KEY_MENU`, `KEY_LEFTMOUSEKEYS`, `KEY_POWER`, `KEY_EXIT`) to MQTT (if connected) or DLNA `AVTransport`/`RenderingControl` cleanly.
    - `cast/seek` calls `sessions.seek(sid, target)` when an active `tv` session owns playback, falling back to SOAP `Seek` only for external/unowned streams.

### B. Search, Known Servers & Open Providers (Lane 1B -> Waves 2 & 3)
- `app_core/providers/base.py`:
  - `HostPacer(state_path, page_gap=10.0, segment_gap=2.0, silent_cooldown=600.0, block_cooldown=1800.0)`: persistent JSON `0600` host throttle & cooldown tracker (`ok`, `check`, `refused`, `silent`).
  - `is_challenge(text, status=200)` detector (`captcha`, `cloudflare`, `verify you are human`, `403`, `429`, `503`).
- `app_core/providers/altsrc.py`:
  - `AltSourceProvider(pacer=None, http_fetch=None)`:
    - `find_streams(title, year='', imdb='', season=None, episode=None, lang='uk')` -> `{'voices': [{'id', 'name', 'provider', 'lang', 'quality', 'video', 'audio', 'user_agent', 'verified'}], 'providers': {...}}` supporting `ashdi` + `Collaps` (`api.nextembed.ws` / `api.ortified.ws` / `api.atomics.ws` with desktop Safari `User-Agent`).
    - `land_keyframe(video_m3u8_text_or_url, seconds, user_agent=...)` -> integer `start` second matching segment boundary for `Collaps` dual-playlist sync.
    - `has_availability(imdb)` -> `{'collaps': bool|None, 'providers': {...}}`.
- `app_core/providers/metadata.py`:
  - `MetadataProvider(pacer=None, tmdb_key='', http_fetch=None)`:
    - `discover(kind='trending', page=1, genre='', year='', query='')` -> unified cinema cards (`id`, `imdb`, `title`, `original`, `year`, `poster`, `series`, `rating`, `badges`) via TVmaze (always free/open) + optional TMDB (`tmdb_key` from user setting).
    - `title_info(query='', imdb='', tvmaze_id='')` -> posters, `original`, `year`, `seasons` episode counts, trailers search link (no `yt-dlp` requirement).
- `tsearch.py` & `app_core/search.py`:
  - Fix `'eztv'` & `'torrentscsv'` support cleanly in `tsearch.py`; isolate DoH failures cleanly; apply `10s` per-host `HostPacer` inside multi-tracker requests; attach `rank_releases(items, free_bytes=0, fav_lang='uk')` (scoring `tv_ok`, `dv5` penalty, `mbps <= 36`, `ua`, `seeds > 0`, diverse tracker interleaving).
  - `SearchService.search_sync(payload, timeout=30)`: lets `/api/search` use rate-limit + cache cleanly instead of spawning unguarded subprocesses.
- `app_core/catalog.py` & `app_core/voices.py`:
  - Configurable `catalog_base` URL (`MINISTV_CATALOG_BASE` / SQLite `catalog_base`, default `https://rezka.ag`), keeping existing SSRF `_private_host` protection and preserving all existing `Catalog` and `VoiceService` contracts (`test_catalog.py`, `test_voices.py`).

### C. Rolling Torrent Engine, SQLite Identity, Preflight & Zero-NumPy Sync (Lane 1C -> Wave 2)
- `rolling/session_source.js`:
  - Fix `/^bytes=(\d*)-(\d*)$/` regex bug on line 13!
  - Include `episodes` list in `/status` metadata (sorted video files with `{index, name, season, episode, length}`).
  - Add `--keep-cache-mb` reasonable default (`128 MiB`) in keep mode so temporary `.piece` ring never doubles storage overhead unnecessarily.
- `rolling/file_selection.js`:
  - Support folder-aware season/episode matching (`Season 2/03.mkv`, `Сезон 1/Серія 05`, `S01E02`, `1x02`, `Episode 4`, standalone `E04`) while preserving ambiguous/strict safety (never silently picking largest random file when ambiguous!).
- `app_core/store.py` (SQLite schema `user_version=2`, idempotent migration from v1):
  - New tables: `identities` (`canonical_id TEXT PRIMARY KEY`, `title`, `original`, `year`, `poster`, `series`, `data JSON`, `updated_at`), `identity_links` (`ext_key TEXT PRIMARY KEY`, `canonical_id TEXT REFERENCES identities(canonical_id) ON DELETE CASCADE`), `audio_nudges` (`nudge_key TEXT PRIMARY KEY`, `offset_sec REAL`, `ratio REAL DEFAULT 1.0`, `verified INTEGER`, `updated_at`).
  - Methods on `Store`: `upsert_identity(...)`, `resolve_identity(keys)`, `list_identities(kind, limit)`, `set_audio_nudge(key, offset, ratio, verified)`, `get_audio_nudge(key)`.
- `app_core/identity.py`:
  - `IdentityResolver(store)`: computes canonical IDs & unifies `imdb:tt...`, `rz:<id>`, `tor:<btih>`, `file:<path>`, `nm:<norm>|<year>` so bookmarks, "Continue", history, and `kino/home` work cleanly even with zero online catalog URL!
- `app_core/preflight.py`:
  - `probe_media(source, user_agent=None, ffprobe_bin=None, timeout=4.0)` -> `{'ok': bool, 'codec': str, 'width': int, 'height': int, 'bitrate_mbps': float, 'dv5': bool, 'hdr10': bool, 'duration': float, 'audio_tracks': [{'index', 'codec', 'lang', 'title', 'channels', 'phone_safe', 'tv_safe'}], 'subtitle_tracks': [{'index', 'codec', 'lang', 'title', 'text_based'}], 'warnings': [str]}`.
- `app_core/audio_sync.py`:
  - `estimate_offset(video_src, v_track, audio_src, a_track, duration=0.0, user_agent=None, ffmpeg_bin=None)` -> `{'ok': bool, 'offset': float, 'ratio': float, 'confidence': float, 'verified': bool, 'warning': str|None}` using two 45s 400 Hz mono PCM envelope windows via `array('h')` (zero `numpy`).

### D. Streaming Engine, Multi-Session Queue, Seek & Compatibility (Wave 2 -> Wave 3)
- `app_core/process_backend.py`:
  - Dynamic loopback port binding when `MINIS_TV_SOURCE_PORT` is unset (fixes background `keep` blocking live playback), plus single-copy `keep` disk preflight (`size + HEADROOM` when bounded ring `<= 128 MiB`), `selection_required` returns choices gracefully instead of discarding metadata cleanly so `/api/kino/torrent/use` can return `{status:'selection_required', files:[...]}`.
- `app_core/stream_pipeline.py`:
  - Dynamic stream port when `MINIS_TV_STREAM_PORT` is unset; accepts `user_agent`, `audio_track`, `subtitle_track`, `mime`, `dlna_client`, `device_title`, `safe_audio_fallback` (optional AAC audio transcode ONLY for `dts`/`truehd`/`eac3` when `phone` target requires it, leaving video `-c:v copy`).
  - Uses `-seg_max_retry 10` for HTTP/HLS sources.
  - Exposes `seek_to(position)` cleanly: stops old `ffmpeg-ish`, preserves TV client slot or restarts at `-ss <new_base>` cleanly, updates `base`, clears old TS segments.
  - Exposes extracted WebVTT subtitles under `/api/sessions/<id>/subs.vtt` & optional `/subs/<lang>.vtt`.
- `app_core/session.py`:
  - Separates active **playback** session (`tv` or `phone`) from background **`download` (`keep`)** sessions (allows concurrent download + watch!).
  - Adds `seek(session_id, position)`, `select_audio(session_id, track_index=None, voice_offset=None)`, `cleanup_storage(max_cache_bytes=...)` (`keeper`-lite pruning temporary dirs cleanly without touching retained files).
- `app_core/tiny_compat.py`, `app_core/tiny_playback.py`, `panel/api.py`, `panel/launch.py`:
  - Implements missing compatibility routes (`kino/step`, `kino/next/*`, `kino/mix*`, `kino/discover`, `kino/title`, `kino/episodes` honoring `translator`, `kino/altsrc`, `kino/find`, `kino/torrents/any`, `kino/phone/seek`, `kino/links`, `kino/inbox`, `kino/screens*`), `/api/onboarding*`, `/api/screen*`, `/api/cast/audio`, full `/api/settings` allowlist, numeric `/api/version`, unified port `18910`, `capabilities` block in `/api/state`.

---

## 3. Disjoint Wave Ownership & Verification Plan

| Wave | Lanes | Owned Paths (Strict Non-Overlapping) | Verification Gate |
|---|---|---|---|
| Wave 1 | 1A, 1B, 1C | 1A: `runtime_config`, `dlna_client`, `tv_discovery`, `onboarding`, `tiny_remote`<br>1B: `providers/*`, `tsearch`, `search`, `search_titles`, `catalog`, `voices`<br>1C: `rolling/*`, `store`, `identity`, `preflight`, `audio_sync` | Offline unit tests per module + `node --check` + `test-piece-store.js` + `check_release.py` |
| Wave 2 | 2A, 2B | 2A: `process_backend`, `stream_pipeline`, `session`, `phone_player`, `tiny_library`, `tiny_playback`<br>2B: `tiny_compat`, `panel/api.py`, `panel/launch.py`, `config.example.json` | Loopback HTTP API tests + media seek/preflight/track tests + `check_release.py` |
| Wave 3 | 3A, 3B | 3A: `panel/tiny/{setup.html,screen.html,phone.html,np.js}`<br>3B: `panel/tiny/kino.html`, `README.md`, `tests/check_release.py`, `docs/VALIDATION.md` | Static UI assertions (`test_tiny_ui.py`, `test_ui_static.py`) + release/secret scan |
| Wave 4 | Final Verifier + Git Push | Full regression suite + unsandboxed HTTP/process E2E + parent `tinyTV` non-interference check | All tests PASS + clean git commit & push to `edwin0912-00/minisTV` `feat/app-flow` |
