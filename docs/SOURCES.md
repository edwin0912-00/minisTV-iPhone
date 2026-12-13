# Home use and components

Original minisTV code by [Edwin Novak](https://github.com/edwin0912-00). This publication grants no additional reuse rights. Existing contributor rights and each dependency's terms remain in effect.

## Home-use terms

This free client is for home use only and on a non-commercial basis. A listing or adapter does not grant permission to access, download, play, or share a work. Use sources only for material you are allowed to access and share. P2P transfers can upload pieces to other peers while downloading.

Use only media you have permission to access and share. P2P can upload pieces to other peers, who can see your network address. No access rights, accounts, catalog databases or media are provided. Service availability and terms vary.

## Adapter inventory

The app runs its adapters locally. A search or lookup can still send a request to an external provider.

| Adapter | Data and configuration |
| --- | --- |
| [Search service](../app_core/search.py) and [index clients](../tsearch.py) | A query and optional title variants go to the selected indexes. The default list is Jacred, APIBay and Knaben. The service caches results for 10 minutes. |
| [Title matching](../app_core/search_titles.py) | Resolves alternative titles using the local catalog. |
| [Catalog](../app_core/catalog.py) and [metadata](../app_core/providers/metadata.py) | TVmaze handles show lookups. TMDB requests use a key you supply. Images and metadata remain subject to the source’s terms. |
| [Voice selection](../app_core/voices.py) and [alternate sources](../app_core/providers/altsrc.py) | These adapters can send a title identifier or request a provider page. The alternate-source module handles Collaps and ashdi playlists. A listing conveys no permission to play or share a work. |
| [Provider requests](../app_core/providers/base.py) | Shared request pacing and provider availability checks. |
| [Audio alignment](../app_core/audio_sync.py) | Compares audio windows to estimate the offset between tracks. |

## Keep local data private

[config.example.json](../config.example.json) lists settings. Supply your own values through the environment. Keep runtime settings, viewing history, credentials and certificates outside version control. The [runtime configuration loader](../app_core/runtime_config.py) lists the accepted settings.

## Dependencies and credits

| Code | What it connects to | Terms |
| --- | --- | --- |
| [Local discovery](../app_core/tv_discovery.py) | DLNA and UPnP receivers | TV behavior varies by model and firmware |
| [Transport](../rolling/package.json) | Mathias Buus and contributors’ Node P2P library | MIT, with separate dependency notices in the lockfile |
| [Stream pipeline](../app_core/stream_pipeline.py) | FFmpeg and ffprobe | External binaries, LGPL or GPL depending on build |
| [Remote](../panel/api.py) | Eclipse Paho MQTT for compatible Hisense models | EPL-2.0 or BSD-3-Clause. Bring your own authorized client credentials. Use only a trusted LAN since TV certificate verification is disabled. |
| [Search](../app_core/search.py) | Local search adapters in [tsearch.py](../tsearch.py) | Provider terms apply |
| [Metadata and audio](../app_core/providers/) | Optional catalog and audio adapters | Each service retains its own terms. No playback rights are implied. |

Thanks to the tinyTV contributors for the phone interface, the Python and Node.js communities, the FFmpeg developers and Eclipse Paho maintainers.

## Check the adapters offline

From the repository root, run the fixture suite and release check.

```sh
python3 -B -m unittest discover -s tests
node rolling/test-piece-store.js
python3 tests/check_release.py
```

These checks do not establish live service availability or compatibility with a specific television.
