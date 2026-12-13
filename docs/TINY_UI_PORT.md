# tinyTV screens port

The UI files under `panel/tiny/` are copied from the private tinyTV reference resources (`kino.html`, `phone.html`, `np.js`), retaining the original markup, CSS, control layout, hash navigation, title details, episode/season selection, voice selection, player/remote flow, history/continue/home and search UI. `phone.html` is the original remote screen; `kino.html` is the original cinema app. This is an adaptation, not a ground-up redesign.

## Expected mounting

Serve `phone.html` at `/remote` or `/tiny`, `kino.html` at `/` or `/kino`, and `np.js` at `/np.js`. Existing URLs used within kino are hash routes (`#/`, `#/f/<query>`, `#/t/<encoded title URL>`); they stay on `/kino`. Search entry is the UI's original search flow, not a request to manually find/enter torrent-index URLs. Static assets are inline in the copied HTML.

## API contract required by UI

All API calls use same-origin JSON: `GET /api/<route>` when no body is given; otherwise `POST /api/<route>` with JSON body. Calls seen in the source are:

- Catalog/search/home/title: `kino/home`, `kino/title`, `kino/search2`, `kino/search`, `kino/find`, `kino/episodes`, `kino/bookmark`, `kino/progress`, `kino/list`, `kino/keep`, `kino/taste`, `kino/seed`, `kino/directors`, `kino/discover`, `kino/refresh`, `kino/refresh/state`, `kino/mix`, `kino/mix/nudge`, `kino/trailer`, `kino/inbox`.
- Playback: `kino/play`, `kino/stream`, `kino/here/start`, `kino/prepare`, `kino/step`, `kino/phone/seek`, `kino/switch/plan`, `kino/switch/cancel`, `kino/next/play`, `kino/next/cancel`, `kino/open`, `kino/links`.
- Optional media/download surfaces present in original cinema screen: `kino/media`, `kino/media/phone`, `kino/media/play`, `kino/media/progress`, `kino/downloads`, `kino/download/add`, `kino/download/bg`, `kino/download/pause`, `kino/download/play`, `kino/download/remove`, `kino/torrents`, `kino/torrents/any`, `kino/torrent/use`, `kino/screens`, `kino/screens/send`.
- Remote/state: `state`, `volume`, `power`, `key`, `launch`, `open`, `movie`, `source`, `screen`, `screen/preset`, `settings`, `shortcut`, `shortcut/delete`, `type`, `sound`; casting/player calls `cast/audio`, `cast/pause`, `cast/seek`, `cast/stop`.
- `np.js` Media Session handlers additionally call `kino/next/play`, `cast/pause`, `cast/seek`, and `key`.

The UI expects `kino/home` to provide history and bookmark/favorite collections (typically `history`, `fav`/`bookmarks`), and title records to provide identity/URL/title/series metadata, translators/episodes and continuation position as available. Search result `kino/search2` is `{items:[...]}`; `kino/search` is an array. `kino/episodes` is an episode/season list. `kino/stream`/`kino/play` responses need a playable local `url` for the chosen source; on-device playback follows the original `watchHere`/native-browser fallback flow. State API should return a state-shaped JSON response suitable for original phone remote rendering. Exact optional response fields are inferred from original UI usage; adapters should return empty lists/collections for unsupported optional discovery surfaces rather than invented entries.

## Platform limits

Mac display/audio/extend/home server source controls are hidden in the phone remote because their source devices/actions do not exist in Minis. The arbitrary URL field is not part of the default home experience. The native `window.webkit.messageHandlers.watch` bridge is optional and guarded by original fallback code; Mac-specific branches are disabled for browser mode. No external font import was added. Other unsupported original surfaces should be reported unavailable by the local adapter; don't simulate a successful action.

## Integration handoff: minimal core routes

For the primary cinema journey, implement `kino/home`, `kino/search2` (catalog/title discovery), `kino/search` if retained, `kino/title`, `kino/episodes`, `kino/bookmark`, `kino/progress`, `kino/stream` (selected source must resolve to a playable local URL), `kino/play`, and `state`. The original source also directly requests routes listed above; supporting only the primary routes intentionally leaves peripheral original features unavailable until adapter coverage exists. Do not return fabricated titles, torrents, voices, or verified-video claims.

## Local adaptation boundaries

The default launch now opens the original cinema screen, with its own history/continue card, title search, season/episode and voice controls, and inline player. The original remote stays available at `/remote` and in the cinema's original remote sheet. The prior development dashboard is retained only at `/legacy`.

Mac screencasting/extended display are not provided by iPhone. The old synthetic silent-audio Now Playing workaround is intentionally not ported: `np.js` handles only the real local video element; it does not pretend to be a native TV lock-screen bridge. Media/files are restricted to completed downloads owned by minisTV, not arbitrary server paths.

A normal provider verification challenge may still need user action in a provider browser tab. This is not replaced with a manual media-URL form and is never bypassed. Live playback on the physical iPhone remains a device acceptance check, distinct from HTTP/API tests.
