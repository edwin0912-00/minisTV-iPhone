"""Private same-origin HLS helpers for the embedded phone player."""
from __future__ import annotations
import re
from pathlib import Path

_SEGMENT = re.compile(r"seg[0-9]{6}\.ts\Z")

def segment_path(output_dir: Path, name: str) -> Path:
    """Resolve only generated segment filenames, never caller-supplied paths."""
    if not isinstance(name, str) or not _SEGMENT.fullmatch(name):
        raise ValueError("invalid HLS segment")
    root = Path(output_dir).resolve()
    path = root / name
    if path.parent.resolve() != root or not path.is_file():
        raise FileNotFoundError(name)
    return path

def rewrite_playlist(text: str, session_id: str) -> str:
    """Rewrite plain segment references into same-origin session-scoped routes."""
    if not re.fullmatch(r"[A-Za-z0-9_-]{1,100}", session_id):
        raise ValueError("invalid session id")
    lines=[]
    for line in text.splitlines():
        if line.startswith("#") or not line:
            lines.append(line); continue
        if not _SEGMENT.fullmatch(line):
            raise ValueError("playlist contains an unexpected media reference")
        lines.append(f"/api/sessions/{session_id}/phone/{line}")
    return "\n".join(lines) + "\n"
