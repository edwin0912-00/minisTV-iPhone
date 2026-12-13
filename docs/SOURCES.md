# Home use and components

Use only media you have permission to access and share. P2P can upload pieces to other peers, who can see your network address. No access rights, accounts, catalog databases or media are provided. Service availability and terms vary.

| Code | What it connects to | Terms |
| --- | --- | --- |
| [Local discovery](../app_core/tv_discovery.py) | DLNA and UPnP receivers | TV behavior varies by model and firmware |
| [Transport](../rolling/package.json) | Mathias Buus and contributors’ Node P2P library | MIT, with separate dependency notices in the lockfile |
| [Stream pipeline](../app_core/stream_pipeline.py) | FFmpeg and ffprobe | External binaries, LGPL or GPL depending on build |
| [Remote](../panel/api.py) | Eclipse Paho MQTT for compatible Hisense models | EPL-2.0 or BSD-3-Clause. Bring your own authorized client credentials. Use only a trusted LAN since TV certificate verification is disabled. |
| [Search](../app_core/search.py) | Local search adapters in [tsearch.py](../tsearch.py) | Provider terms apply |
| [Metadata and audio](../app_core/providers/) | Optional catalog and audio adapters | Each service retains its own terms. No playback rights are implied. |

Thanks to the tinyTV contributors for the phone interface, the Python and Node.js communities, the FFmpeg developers and Eclipse Paho maintainers. Dependencies retain their original licenses. No blanket open-source license is asserted for the original code.
