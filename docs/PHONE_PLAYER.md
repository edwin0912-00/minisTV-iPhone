# minisTV embedded iPhone player

Phone playback is an explicit session target (`phone`), separate from TV casting and download-only acquisition. The panel embeds an inline HTML5 video element using a same-origin, session-scoped HLS playlist and validated pipeline segment names. Playback position is checkpointed locally; pause/seek use the video element, never TV remote commands. HLS is copy-only: source codec compatibility is reported as a playback failure rather than silently transcoded. iOS Safari native HLS is the playback engine; AirPlay/fullscreen behavior follows the browser/device.

Session target is stored in progress metadata to preserve the existing SQLite schema. `phone` starts a normal bounded/keep acquisition and copy-only stream pipeline, but never requests TV casting. Playback URLs are derived from the private pipeline directory and are not written to logs or events.

Limitations: no guaranteed support for every source codec/container or external audio-track selection, no screen-lock/background-control promise, and no persistent history beyond existing session position storage. Validate on a real iPhone/Safari with an H.264/AAC sample before release.

## Verification

The full isolated path was executed on the official public Sintel sample without TV commands: selected P2P release → actual 13.5-second buffer → same-origin phone playlist HTTP 200 (`application/vnd.apple.mpegurl`) → MPEG-TS segment HTTP 200 (1,571,680 bytes). A checkpoint to second 10 updated both local history and the producer's playhead. Producer pacing follows the phone playhead, not a fixed three-minute initial offset. Visual playback/fullscreen/audio on the physical iPhone still requires user acceptance; valid HTTP segments are not proof that Safari rendered video.
