"""Header-only media probe before casting: codecs, DV5, bitrate, audio/subtitle tracks. No transcoding needed."""
from __future__ import annotations

import json
import os
import shutil
import subprocess

PHONE_AUDIO = {"aac", "mp3", "ac3", "eac3", "alac", "flac", "opus"}
TV_AUDIO = {"aac", "mp3", "ac3", "eac3", "mp2", "pcm_s16le"}
TEXT_SUBS = {"subrip", "srt", "ass", "ssa", "webvtt", "mov_text", "text"}
TV_MAX_MBPS = 36


def _ffprobe(binary=None):
    return binary or os.environ.get("FFPROBE_BIN") or shutil.which("ffprobe-ish") or shutil.which("ffprobe")


def _run(cmd, timeout):
    p = subprocess.run(cmd, capture_output=True, text=True, timeout=timeout)
    return p.returncode, p.stdout


def summarize(info):
    streams = info.get("streams") or []
    fmt = info.get("format") or {}
    v = next((s for s in streams if s.get("codec_type") == "video" and not (s.get("disposition") or {}).get("attached_pic")), {})
    side = " ".join(json.dumps(x) for x in v.get("side_data_list") or []).lower()
    tag = str(v.get("codec_tag_string") or "").lower()
    dv = "dovi" in side or tag in ("dvhe", "dvh1") or "dolby vision" in side
    dv_profile = None
    for x in v.get("side_data_list") or []:
        if "dv_profile" in x:
            dv_profile = x.get("dv_profile")
    transfer = str(v.get("color_transfer") or "")
    hdr10 = transfer in ("smpte2084", "arib-std-b67")
    dv5 = bool(dv and (dv_profile == 5 or (dv_profile is None and not hdr10)))
    duration = float(fmt.get("duration") or 0) or 0.0
    bits = float(fmt.get("bit_rate") or 0) or 0.0
    if not bits and duration and fmt.get("size"):
        bits = float(fmt["size"]) * 8 / duration
    audio = []
    subs = []
    for s in streams:
        tags = s.get("tags") or {}
        if s.get("codec_type") == "audio":
            c = s.get("codec_name") or ""
            audio.append({"index": len(audio), "stream": s.get("index"), "codec": c, "lang": tags.get("language") or "", "title": tags.get("title") or "",
                          "channels": s.get("channels") or 0, "phone_safe": c in PHONE_AUDIO, "tv_safe": c in TV_AUDIO,
                          "default": bool((s.get("disposition") or {}).get("default"))})
        elif s.get("codec_type") == "subtitle":
            c = s.get("codec_name") or ""
            subs.append({"index": len(subs), "stream": s.get("index"), "codec": c, "lang": tags.get("language") or "", "title": tags.get("title") or "",
                         "text_based": c in TEXT_SUBS})
    mbps = round(bits / 1e6, 1) if bits else 0.0
    warnings = []
    if dv5:
        warnings.append("dv5")
    if mbps > TV_MAX_MBPS:
        warnings.append("high_bitrate")
    if audio and not any(a["tv_safe"] for a in audio):
        warnings.append("audio_needs_transcode")
    if v.get("codec_name") in ("av1", "vc1", "vp9"):
        warnings.append("video_codec_risky")
    return {"ok": bool(v), "codec": v.get("codec_name") or "", "width": v.get("width") or 0, "height": v.get("height") or 0,
            "bitrate_mbps": mbps, "dv5": dv5, "hdr10": hdr10, "duration": duration, "audio_tracks": audio,
            "subtitle_tracks": subs, "warnings": warnings}


def probe_media(source, user_agent=None, ffprobe_bin=None, timeout=8.0, runner=None):
    binary = _ffprobe(ffprobe_bin)
    if not binary and runner is None:
        return {"ok": False, "error": "ffprobe not installed", "audio_tracks": [], "subtitle_tracks": [], "warnings": ["no_ffprobe"]}
    cmd = [binary or "ffprobe", "-v", "quiet", "-print_format", "json", "-show_format", "-show_streams",
           "-probesize", "5000000", "-analyzeduration", "5000000"]
    if user_agent and str(source).startswith("http"):
        cmd += ["-user_agent", user_agent]
    cmd.append(str(source))
    try:
        code, out = (runner or _run)(cmd, timeout)
        if code != 0 or not out:
            return {"ok": False, "error": "probe failed", "audio_tracks": [], "subtitle_tracks": [], "warnings": []}
        return summarize(json.loads(out))
    except (OSError, subprocess.SubprocessError, ValueError) as e:
        return {"ok": False, "error": type(e).__name__, "audio_tracks": [], "subtitle_tracks": [], "warnings": []}
