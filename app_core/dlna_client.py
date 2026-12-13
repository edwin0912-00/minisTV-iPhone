"""Generic UPnP DLNA AVTransport + RenderingControl SOAP client (stdlib only)."""
from __future__ import annotations

import html
import urllib.parse
import urllib.request
import xml.etree.ElementTree as ET

AV = "urn:schemas-upnp-org:service:AVTransport:1"
RC = "urn:schemas-upnp-org:service:RenderingControl:1"
DLNA_FLAGS = "DLNA.ORG_OP=01;DLNA.ORG_CI=0;DLNA.ORG_FLAGS=01700000000000000000000000000000"


def _endpoint(url):
    if not isinstance(url, str) or not url.strip():
        return ""
    p = urllib.parse.urlsplit(url.strip())
    if p.scheme not in ("http", "https") or not p.hostname or p.username or p.password:
        return ""
    return urllib.parse.urlunsplit((p.scheme, p.netloc, p.path or "/", p.query, ""))


def parse_clock(value):
    try:
        parts = [float(x) for x in str(value or "0").split(":")]
    except ValueError:
        return 0.0
    total = 0.0
    for x in parts:
        total = total * 60 + x
    return max(0.0, total)


def format_clock(seconds):
    s = max(0, int(round(float(seconds))))
    return f"{s // 3600:02d}:{s // 60 % 60:02d}:{s % 60:02d}"


def xml_map(raw):
    if isinstance(raw, dict):
        return raw
    if isinstance(raw, (bytes, bytearray)):
        raw = raw.decode("utf-8", "replace")
    if not isinstance(raw, str) or not raw.strip():
        return {}
    try:
        return {e.tag.split("}")[-1]: e.text for e in ET.fromstring(raw).iter()}
    except ET.ParseError:
        return {}


class DlnaClient:
    """Any DLNA renderer: uses discovered/user-configured control URLs; legacy :38400 path only as a last resort."""

    def __init__(self, host="", control_url="", rendering_url="", timeout=5.0, opener=None):
        self.host = (host or "").strip()
        self.control_url = _endpoint(control_url)
        self.rendering_url = _endpoint(rendering_url)
        self.timeout = float(timeout)
        self.opener = opener

    def endpoint(self, kind="av"):
        if kind == "rc":
            if self.rendering_url:
                return self.rendering_url
            raise RuntimeError("DLNA RenderingControl is not configured")
        if self.control_url:
            return self.control_url
        if self.host and self.host not in ("127.0.0.1", "localhost", "::1"):
            return f"http://{self.host}:38400/upnp/control/mingusavtr"
        raise RuntimeError("DLNA AVTransport is not configured")

    def call(self, kind, action, body="", read=False):
        service = RC if kind == "rc" else AV
        data = (f'<?xml version="1.0" encoding="utf-8"?><s:Envelope xmlns:s="http://schemas.xmlsoap.org/soap/envelope/" '
                f's:encodingStyle="http://schemas.xmlsoap.org/soap/encoding/"><s:Body><u:{action} xmlns:u="{service}">'
                f"<InstanceID>0</InstanceID>{body}</u:{action}></s:Body></s:Envelope>").encode()
        req = urllib.request.Request(self.endpoint(kind), data, {"Content-Type": 'text/xml; charset="utf-8"', "SOAPACTION": f'"{service}#{action}"'})
        if self.opener:
            status, raw = self.opener(req, self.timeout)
        else:
            with urllib.request.urlopen(req, timeout=self.timeout) as r:
                status, raw = r.status, r.read()
        d = xml_map(raw) if raw else {}
        if "Fault" in d or "faultstring" in d:
            raise RuntimeError(f"TV rejected {action}: {d.get('errorDescription') or d.get('faultstring') or ''}".strip())
        return d if read else status

    @staticmethod
    def didl(uri, title="minisTV", mime="video/mp2ts", flags=DLNA_FLAGS, subtitle_url=""):
        proto = f"http-get:*:{mime}:{flags or '*'}"
        sub = ""
        ns = ""
        if subtitle_url:
            ns = ' xmlns:sec="http://www.sec.co.kr/"'
            sub = (f'<sec:CaptionInfoEx sec:type="srt">{html.escape(subtitle_url)}</sec:CaptionInfoEx>'
                   f'<res protocolInfo="http-get:*:text/srt:*">{html.escape(subtitle_url)}</res>')
        return (f'<DIDL-Lite xmlns="urn:schemas-upnp-org:metadata-1-0/DIDL-Lite/" xmlns:upnp="urn:schemas-upnp-org:metadata-1-0/upnp/" '
                f'xmlns:dc="http://purl.org/dc/elements/1.1/"{ns}><item id="0" parentID="-1" restricted="1">'
                f"<dc:title>{html.escape(title or 'minisTV')}</dc:title><upnp:class>object.item.videoItem</upnp:class>"
                f'<res protocolInfo="{html.escape(proto)}">{html.escape(uri)}</res>{sub}</item></DIDL-Lite>')

    def set_uri(self, uri, title="minisTV", mime="video/mp2ts", flags=DLNA_FLAGS, subtitle_url=""):
        meta = self.didl(uri, title, mime, flags, subtitle_url)
        return self.call("av", "SetAVTransportURI", f"<CurrentURI>{html.escape(uri)}</CurrentURI><CurrentURIMetaData>{html.escape(meta)}</CurrentURIMetaData>")

    def play(self): return self.call("av", "Play", "<Speed>1</Speed>")
    def pause(self): return self.call("av", "Pause")
    def stop(self): return self.call("av", "Stop")
    def seek(self, seconds): return self.call("av", "Seek", f"<Unit>REL_TIME</Unit><Target>{format_clock(seconds)}</Target>")
    def position(self): return self.call("av", "GetPositionInfo", read=True)
    def transport(self): return self.call("av", "GetTransportInfo", read=True)

    def get_volume(self):
        v = self.call("rc", "GetVolume", "<Channel>Master</Channel>", read=True).get("CurrentVolume")
        try:
            return max(0, min(100, int(float(v)))) if v is not None else None
        except ValueError:
            return None

    def set_volume(self, value):
        return self.call("rc", "SetVolume", f"<Channel>Master</Channel><DesiredVolume>{max(0, min(100, int(value)))}</DesiredVolume>")

    def get_mute(self):
        v = self.call("rc", "GetMute", "<Channel>Master</Channel>", read=True).get("CurrentMute")
        return None if v is None else str(v).strip().lower() in ("1", "true")

    def set_mute(self, muted):
        return self.call("rc", "SetMute", f"<Channel>Master</Channel><DesiredMute>{1 if muted else 0}</DesiredMute>")
