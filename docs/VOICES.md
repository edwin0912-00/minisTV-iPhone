# Voice provider discovery and resolution

`app_core.voices.VoiceService(state_dir=None, browser_runner=None, http_client=None)` discovers title-specific **voiceover providers** (translators/dubs) and resolves the selected provider through the normal player. This is distinct from embedded audio tracks: a file's audio tracks are selected by the playback engine and are not translator voices. The service returns provider metadata/URLs only; it never downloads media.

```python
service = VoiceService()
result = service.discover(source_url)  # no request until explicitly called
# UI displays result['voices'] only when status == 'ready'
resolved = service.resolve(source_url, selected_voice_id, use_browser=True)
```

Results have `status` (`ready`, `needs_verification`, or `error`), `provider` (`hdrezka`), `film_id`, and voice entries `{id,label,provider,language}`. Resolve returns the selected `voice_id`, optionally a signed ephemeral `url` and browser `tab_id`. Treat that URL as a short-lived secret: don't log or persist it; call resolve again when stale. Errors are intentionally generic and never include HTTP exception bodies, cookies, or media URLs. Do not claim voice/video synchronization is verified unless measured independently.

## Safety and flow

Only HTTPS URLs on `rezka.ag` or subdomains are accepted by default. Additional public provider hostnames may be configured using `MINISTV_VOICE_HOST_ALLOWLIST` (comma-separated). Credentials, non-HTTPS URLs, localhost/private IPs and unapproved redirects are rejected. HTML requests use a normal mobile Safari user agent, 15-second timeout and 2 MiB cap. 401/403/429 and recognizable challenge/login pages return `needs_verification` rather than scraping around them.

For an authorized site session, call with `use_browser=True`. The bridge creates a new tab (does not use the user's active tab), reads the normal page DOM, and lists actual translator elements. Complete any site challenge yourself in that tab and retry; the service does not click or solve challenges, log in, or purchase. After a valid voice ID is selected, resolve clicks that provider option in the normal page, waits for DOM stability and reads the player's `video.currentSrc`/source. This is not opaque URL decoding or an AJAX/API workaround. The tab ID is returned for user handoff. If the bridge is unavailable, it returns a safe error; do not substitute ordinary HTTP or invent player URLs.

`browser_runner` is injectable for offline testing and is called as `(action, **kwargs)`, returning a deserialized result dict (either a browser data dict or CLI envelope). `http_client` is injectable as `(url, timeout=15, max_bytes=...) -> (status, body)` for tests.

## Voice vs track and alignment

A voice ID identifies a provider/translator choice at the title source. It does not represent a numeric embedded audio-track index. Keep both choices separately in the playback/session model. Changing voice may change the actual video source and may affect sync; no alignment is measured here. Never mark alignment verified based only on voice/provider metadata.

## Tests

Run `python3 -m unittest tests.test_voices`. Tests use fictional film URLs and in-memory fixture HTML; no live requests, TV playback, challenge interaction, downloads, cookies or signed URLs are used.
