"""Minis/iOS-safe TV discovery: best-effort SSDP + /24 TCP sweep + UPnP XML / brand REST parsers.

iOS may block multicast and there is no ARP table in iSH, so every step degrades quietly and a
manual IP always works.
"""
from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor
import ipaddress
import json
import socket
import urllib.parse
import urllib.request
import xml.etree.ElementTree as ET

from .tv_compatibility import annotate_discovered_devices, assess_device

TV_PORTS = (38400, 49152, 49153, 49154, 49155, 9197, 8001, 8002, 3000, 3001, 8060, 8008, 52323, 36669, 1925, 7676, 1400, 2869)
XML_PATHS = ("/description.xml", "/dmr/description.xml", "/upnp/description.xml", "/DeviceDescription.xml",
             "/rootDesc.xml", "/MediaRenderer/desc.xml", "/dmr.xml", "/xml/device_description.xml")
BRANDS = ("hisense", "samsung", "lg", "sony", "philips", "tcl", "panasonic", "xiaomi", "roku", "kodi", "vizio", "sharp", "toshiba")


def _fetch(url, method="GET", body=None, timeout=1.5):
    req = urllib.request.Request(url, data=body, method=method, headers={"User-Agent": "minisTV-discovery/2"})
    if body is not None:
        req.add_header("Content-Type", "application/json")
    with urllib.request.urlopen(req, timeout=timeout) as r:
        return r.status, r.read(262_144)


def _connect(host, port, timeout):
    try:
        with socket.create_connection((host, port), timeout=timeout):
            return True
    except OSError:
        return False


def brand_of(text):
    low = (text or "").lower()
    return next((b for b in BRANDS if b in low), "dlna")


def parse_description(xml_text, base_url):
    try:
        root = ET.fromstring(xml_text)
    except ET.ParseError:
        return None
    tag = lambda e: e.tag.split("}")[-1] if isinstance(e.tag, str) else ""
    info, base, av, rc = {}, "", "", ""
    for e in root.iter():
        t = tag(e)
        if t == "URLBase" and e.text:
            base = e.text.strip()
        elif t in ("friendlyName", "manufacturer", "modelName", "UDN") and e.text and t not in info:
            info[t] = e.text.strip()
        elif t == "service":
            kids = {tag(c): (c.text or "").strip() for c in e}
            st, cu = kids.get("serviceType", ""), kids.get("controlURL", "")
            if cu and "AVTransport" in st and not av:
                av = urllib.parse.urljoin(base or base_url, cu)
            elif cu and "RenderingControl" in st and not rc:
                rc = urllib.parse.urljoin(base or base_url, cu)
    if not (info or av or rc):
        return None
    p = urllib.parse.urlsplit(base_url)
    dev = {"ip": p.hostname or "", "name": info.get("friendlyName") or info.get("modelName") or p.hostname or "DLNA TV",
           "manufacturer": info.get("manufacturer", ""), "model": info.get("modelName", ""),
           "brand": brand_of(" ".join(info.values())), "udn": info.get("UDN", ""),
           "control_url": av, "rendering_url": rc, "protocols": ["dlna"] if (av or rc) else [], "mac": "", "description_url": base_url}
    dev["compatibility"] = assess_device(dev)
    return dev


def ssdp(timeout=1.5, sock_factory=None):
    """Return (rows, blocked). blocked=True when iOS denies multicast; caller falls back to a TCP sweep."""
    make = sock_factory or (lambda: socket.socket(socket.AF_INET, socket.SOCK_DGRAM, socket.IPPROTO_UDP))
    rows = {}
    try:
        with make() as s:
            s.settimeout(timeout)
            for st in ("urn:schemas-upnp-org:device:MediaRenderer:1", "ssdp:all"):
                s.sendto((f'M-SEARCH * HTTP/1.1\r\nHOST: 239.255.255.250:1900\r\nMAN: "ssdp:discover"\r\nMX: 1\r\nST: {st}\r\n\r\n').encode(),
                         ("239.255.255.250", 1900))
            while True:
                try:
                    raw, addr = s.recvfrom(4096)
                except (socket.timeout, OSError):
                    break
                head = {}
                for line in raw.decode("utf-8", "replace").splitlines()[1:]:
                    if ":" in line:
                        k, v = line.split(":", 1)
                        head[k.strip().lower()] = v.strip()
                loc = head.get("location", "")
                rows[loc or addr[0]] = {"ip": addr[0], "location": loc, "server": head.get("server", "")}
    except OSError:
        return [], True
    return list(rows.values()), False


def sweep(hosts, ports=TV_PORTS, timeout=0.2, workers=48, connector=None):
    conn = connector or _connect
    jobs = [(h, p) for h in hosts for p in ports]
    found = {}
    if not jobs:
        return found
    with ThreadPoolExecutor(max_workers=min(workers, len(jobs))) as pool:
        for h, p, ok in pool.map(lambda hp: (hp[0], hp[1], conn(hp[0], hp[1], timeout)), jobs):
            if ok:
                found.setdefault(h, []).append(p)
    return found


def _brand_rest(ip, ports, fetch):
    x = {"name": "", "model": "", "brand": "", "mac": "", "protocols": []}

    def grab(fn):
        try:
            fn()
        except Exception:
            pass

    def samsung():
        st, raw = fetch(f"http://{ip}:8001/api/v2/", timeout=1.2)
        d = json.loads(raw).get("device", {}) if st == 200 else {}
        if d:
            x.update(name=x["name"] or d.get("name", ""), model=x["model"] or d.get("modelName", ""), mac=x["mac"] or d.get("wifiMac", ""), brand="samsung")
            x["protocols"].append("samsung_ws")

    def roku():
        st, raw = fetch(f"http://{ip}:8060/query/device-info", timeout=1.2)
        if st == 200:
            r = ET.fromstring(raw)
            x.update(name=x["name"] or r.findtext("user-device-name") or r.findtext("friendly-device-name") or "",
                     model=x["model"] or r.findtext("model-name") or "", mac=x["mac"] or r.findtext("wifi-mac") or "", brand=x["brand"] or "roku")
            x["protocols"].append("roku_ecp")

    def sony():
        body = json.dumps({"method": "getSystemInformation", "id": 1, "params": [], "version": "1.0"}).encode()
        st, raw = fetch(f"http://{ip}/sony/system", method="POST", body=body, timeout=1.2)
        r = (json.loads(raw).get("result") or [{}])[0] if st == 200 else {}
        if r.get("model"):
            x.update(model=x["model"] or r.get("model", ""), mac=x["mac"] or r.get("macAddr", ""), brand=x["brand"] or "sony")
            x["protocols"].append("sony_rest")

    if {8001, 8002} & set(ports):
        grab(samsung)
    if 8060 in ports:
        grab(roku)
    if 52323 in ports:
        grab(sony)
    if 36669 in ports:
        x["protocols"].append("hisense_mqtt"); x["brand"] = x["brand"] or "hisense"
    if {3000, 3001} & set(ports):
        x["protocols"].append("lg_webos"); x["brand"] = x["brand"] or "lg"
    if 8008 in ports:
        x["protocols"].append("cast")
    return x


def inspect_tv(ip, port_hint=None, locations=None, fetch=None, connector=None):
    ip = (ip or "").strip()
    if not ip:
        return None
    fetch = fetch or _fetch
    conn = connector or _connect
    ports = [int(port_hint)] if port_hint else []
    ports += [p for p in TV_PORTS if p not in ports and conn(ip, p, 0.3)]
    urls = list(locations or []) + [f"http://{ip}:{p}{x}" for p in ports for x in XML_PATHS]
    dev = None
    for u in dict.fromkeys(urls):
        try:
            st, raw = fetch(u, timeout=1.5)
        except Exception:
            continue
        if st != 200:
            continue
        d = parse_description(raw.decode("utf-8", "replace") if isinstance(raw, bytes) else raw, u)
        if d and (d["control_url"] or not dev):
            dev = d
            if d["control_url"]:
                break
    extra = _brand_rest(ip, ports, fetch)
    if not dev and not (ports or extra["protocols"]):
        return None
    dev = dev or {"ip": ip, "name": extra["name"] or f"TV {ip}", "manufacturer": "", "model": "", "brand": "dlna", "udn": "",
                  "control_url": f"http://{ip}:38400/upnp/control/mingusavtr" if 38400 in ports else "", "rendering_url": "",
                  "protocols": ["dlna"] if 38400 in ports else [], "mac": "", "description_url": ""}
    for k in ("name", "model", "mac"):
        if not dev.get(k) and extra[k]:
            dev[k] = extra[k]
    if dev["brand"] == "dlna" and extra["brand"]:
        dev["brand"] = extra["brand"]
    dev["protocols"] = list(dict.fromkeys(dev["protocols"] + extra["protocols"]))
    dev["open_ports"] = ports
    dev["compatibility"] = assess_device(dev)
    return dev


def discover_tvs(subnet=None, host_ip=None, manual_ips=None, ssdp_fn=None, sweep_fn=None, inspect_fn=None):
    rows, blocked = (ssdp_fn or ssdp)()
    locs, hosts = {}, []
    for r in rows:
        if r["ip"] not in hosts:
            hosts.append(r["ip"])
        if r.get("location"):
            locs.setdefault(r["ip"], []).append(r["location"])
    scanned = None
    if subnet:
        try:
            net = ipaddress.ip_network(subnet, strict=False)
            if net.prefixlen < 24:  # iPhone LANs are usually /24; never sweep thousands of hosts from a phone
                net = ipaddress.ip_network(f"{host_ip or net.network_address}/24", strict=False)
            scanned = str(net)
            others = [str(h) for h in net.hosts() if str(h) not in (host_ip, *hosts)]
            hosts += [h for h in (sweep_fn or sweep)(others) if h not in hosts]
        except ValueError:
            pass
    hosts += [h for h in (manual_ips or []) if h and h not in hosts]
    inspect = inspect_fn or inspect_tv
    devices, seen = [], set()
    for h in hosts:
        d = inspect(h, locations=locs.get(h))
        if not d:
            continue
        key = d.get("udn") or d["ip"]
        if key in seen:
            continue
        seen.add(key)
        devices.append(d)
    devices.sort(key=lambda d: ("dlna" not in d.get("protocols", []), d.get("name", "")))
    devices = annotate_discovered_devices(devices)
    return {"devices": devices, "ssdp_blocked": blocked, "scanned_subnet": scanned}
