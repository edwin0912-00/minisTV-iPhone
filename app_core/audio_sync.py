"""Dub offset from another source without numpy: two short loudness-envelope windows, cross-correlated in pure Python.

Memory stays under a few MB (400 Hz mono PCM, 25 Hz envelope). Two windows that agree within 0.35 s mean a constant
offset (verified); disagreement means a tempo (PAL 25/23.976) or cut difference, which is reported, not guessed.
"""
from __future__ import annotations

from array import array
import math
import os
import shutil
import subprocess

RATE = 400          # PCM sample rate for analysis
HOP = 16            # 25 envelope frames per second
WINDOW = 45.0
MAX_LAG = 20.0


def envelope(samples, hop=HOP):
    out = array("d")
    for i in range(0, len(samples) - hop + 1, hop):
        acc = 0
        for v in samples[i:i + hop]:
            acc += v * v
        out.append(math.sqrt(acc / hop))
    # first difference of log energy = onsets; robust to different mixes/levels of the same soundtrack
    logs = [math.log(1e-3 + x) for x in out]
    return array("d", [0.0] + [max(0.0, logs[i] - logs[i - 1]) for i in range(1, len(logs))])


def correlate(env_a, env_b, hop_sec=HOP / RATE, max_lag_sec=MAX_LAG, min_lag_sec=None):
    """Lag (s) in [min_lag, max_lag] such that b[t + lag] ~ a[t]; returns (lag, confidence 0..1)."""
    n = min(len(env_a), len(env_b))
    if n < 10:
        return 0.0, 0.0
    ma = sum(env_a[:n]) / n
    mb = sum(env_b) / len(env_b)
    a = [x - ma for x in env_a[:n]]
    b = [x - mb for x in env_b]
    na = math.sqrt(sum(x * x for x in a)) or 1.0
    max_lag = int(max_lag_sec / hop_sec)
    min_lag = -max_lag if min_lag_sec is None else int(min_lag_sec / hop_sec)
    best, best_lag, second = -1.0, 0, -1.0
    scores = {}
    for lag in range(min_lag, max_lag + 1):
        lo, hi = max(0, -lag), min(n, len(b) - lag)
        if hi - lo < n // 3:
            continue
        s = 0.0
        nb = 0.0
        for t in range(lo, hi):
            y = b[t + lag]
            s += a[t] * y
            nb += y * y
        c = s / (na * (math.sqrt(nb) or 1.0))
        scores[lag] = c
        if c > best:
            best, best_lag = c, lag
    for lag, c in scores.items():
        if abs(lag - best_lag) * hop_sec >= 0.5 and c > second:
            second = c
    conf = max(0.0, min(1.0, best)) * (1.0 - max(0.0, second) / best if best > 0 else 0.0)
    return best_lag * hop_sec, round(conf, 3)


def _pcm(src, track, start, dur, ffmpeg, user_agent=None, runner=None):
    cmd = [ffmpeg, "-hide_banner", "-loglevel", "error", "-nostdin"]
    if str(src).startswith("http"):
        cmd += ["-reconnect", "1", "-rw_timeout", "20000000"] + (["-user_agent", user_agent] if user_agent else [])
    cmd += ["-ss", f"{max(0.0, start):.3f}", "-i", str(src), "-t", f"{dur:.3f}", "-map", f"0:a:{int(track)}?", "-ac", "1", "-ar", str(RATE), "-f", "s16le", "-"]
    try:
        raw = (runner or (lambda c: subprocess.run(c, capture_output=True, timeout=60).stdout))(cmd)
    except (OSError, subprocess.SubprocessError):
        raw = b""
    pcm = array("h")
    pcm.frombytes(raw[: len(raw) // 2 * 2])
    return pcm


def estimate_offset(video_src, v_track, audio_src, a_track, duration=0.0, user_agent=None, ffmpeg_bin=None, runner=None):
    ffmpeg = ffmpeg_bin or shutil.which(os.environ.get("FFMPEG_BIN", "ffmpeg-ish")) or shutil.which("ffmpeg")
    if not ffmpeg and runner is None:
        return {"ok": False, "offset": 0.0, "ratio": 1.0, "confidence": 0.0, "verified": False, "warning": "ffmpeg not installed"}
    dur = float(duration or 0)
    points = [max(60.0, dur * 0.12), max(300.0, dur * 0.45)] if dur > 900 else [30.0, 120.0]
    results = []
    for t in points:
        ref = envelope(_pcm(video_src, v_track, t, WINDOW, ffmpeg, None, runner))
        dub = envelope(_pcm(audio_src, a_track, t - MAX_LAG, WINDOW + 2 * MAX_LAG, ffmpeg, user_agent, runner))
        if len(ref) < 50 or len(dub) < 50:
            continue
        lag, conf = correlate(ref, dub, max_lag_sec=2 * MAX_LAG, min_lag_sec=0)
        results.append((lag - MAX_LAG, conf))  # dub window started MAX_LAG earlier
    if not results:
        return {"ok": False, "offset": 0.0, "ratio": 1.0, "confidence": 0.0, "verified": False, "warning": "not enough audio yet"}
    offset = sum(r[0] for r in results) / len(results)
    conf = min(r[1] for r in results)
    agree = len(results) == 2 and abs(results[0][0] - results[1][0]) <= 0.35
    warning = None
    if len(results) == 2 and not agree:
        warning = "offset drifts: different speed (PAL) or different cut; use manual nudge"
    elif conf < 0.15:
        warning = "low confidence"
    return {"ok": True, "offset": round(offset, 2), "ratio": 1.0, "confidence": conf,
            "verified": bool(agree and conf >= 0.15), "warning": warning, "windows": [round(r[0], 2) for r in results]}
