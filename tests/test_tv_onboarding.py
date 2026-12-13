import tempfile
import unittest
from unittest.mock import patch

from app_core.dlna_client import DlnaClient, format_clock, parse_clock
from app_core.onboarding import OnboardingManager, build_test_clip
from app_core.runtime_config import _valid, detect_wifi_network
from app_core.tv_discovery import discover_tvs, inspect_tv, parse_description

DESC = '''<root xmlns="urn:schemas-upnp-org:device-1-0"><device><friendlyName>Living Room</friendlyName>
<manufacturer>Samsung Electronics</manufacturer><modelName>QE55</modelName><UDN>uuid:abc</UDN><serviceList>
<service><serviceType>urn:schemas-upnp-org:service:AVTransport:1</serviceType><controlURL>/upnp/control/AVTransport1</controlURL></service>
<service><serviceType>urn:schemas-upnp-org:service:RenderingControl:1</serviceType><controlURL>/upnp/control/RenderingControl1</controlURL></service>
</serviceList></device></root>'''


class Store:
    def __init__(self): self.d = {}
    def get_setting(self, k, default=None): return self.d.get(k, default)
    def set_setting(self, k, v): self.d[k] = v


class DlnaTests(unittest.TestCase):
    def test_clock_roundtrip(self):
        self.assertEqual(parse_clock("01:02:03"), 3723); self.assertEqual(format_clock(3723), "01:02:03"); self.assertEqual(parse_clock("bad"), 0)

    def test_soap_uses_discovered_endpoint_and_volume(self):
        sent = []
        def opener(req, timeout):
            sent.append((req.full_url, req.headers.get("Soapaction"), req.data.decode()))
            return 200, b'<s:Envelope xmlns:s="x"><s:Body><u:GetVolumeResponse xmlns:u="urn:schemas-upnp-org:service:RenderingControl:1"><CurrentVolume>17</CurrentVolume></u:GetVolumeResponse></s:Body></s:Envelope>'
        c = DlnaClient(control_url="http://10.0.0.5:9197/av", rendering_url="http://10.0.0.5:9197/rc", opener=opener)
        self.assertEqual(c.get_volume(), 17)
        c.set_uri("http://10.0.0.2:1/x.ts", title="A&B")
        self.assertEqual(sent[0][0], "http://10.0.0.5:9197/rc")
        self.assertEqual(sent[1][0], "http://10.0.0.5:9197/av")
        self.assertIn("A&amp;amp;B", sent[1][2])

    def test_fault_raises_and_unconfigured_refuses(self):
        c = DlnaClient(control_url="http://10.0.0.5/av", opener=lambda r, t: (500, b"<Envelope><Fault><faultstring>nope</faultstring></Fault></Envelope>"))
        with self.assertRaises(RuntimeError): c.play()
        with self.assertRaises(RuntimeError): DlnaClient().play()
        with self.assertRaises(RuntimeError): DlnaClient(host="10.0.0.5").get_volume()


class DiscoveryTests(unittest.TestCase):
    def test_parse_description_resolves_relative_control_urls(self):
        d = parse_description(DESC, "http://10.0.0.5:9197/dmr")
        self.assertEqual(d["control_url"], "http://10.0.0.5:9197/upnp/control/AVTransport1")
        self.assertEqual(d["rendering_url"], "http://10.0.0.5:9197/upnp/control/RenderingControl1")
        self.assertEqual(d["brand"], "samsung"); self.assertEqual(d["name"], "Living Room")

    def test_inspect_any_brand_without_arp(self):
        def fetch(url, **kw):
            if url == "http://10.0.0.5:9197/dmr/description.xml": return 200, DESC.encode()
            raise OSError
        d = inspect_tv("10.0.0.5", fetch=fetch, connector=lambda h, p, t: p == 9197)
        self.assertEqual(d["open_ports"], [9197]); self.assertIn("dlna", d["protocols"])

    def test_discover_survives_blocked_multicast_and_merges_manual(self):
        seen = []
        res = discover_tvs("10.0.0.0/24", "10.0.0.2", manual_ips=["10.0.0.9"], ssdp_fn=lambda: ([], True),
                           sweep_fn=lambda hosts: {"10.0.0.5": [9197]}, inspect_fn=lambda ip, locations=None: seen.append(ip) or {"ip": ip, "name": ip, "protocols": ["dlna"]})
        self.assertTrue(res["ssdp_blocked"]); self.assertEqual(seen, ["10.0.0.5", "10.0.0.9"]); self.assertEqual(res["scanned_subnet"], "10.0.0.0/24")


class OnboardingTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory(); self.store = Store()
        self.wifi = {"ip": "10.0.0.2", "subnet": "10.0.0.0/24", "on_wifi": True}
    def tearDown(self): self.tmp.cleanup()

    def mgr(self, **kw):
        return OnboardingManager(self.store, wifi_fn=lambda: self.wifi, state_dir=self.tmp.name, ffmpeg="/nonexistent", **kw)

    def test_status_select_and_custom_endpoint_freedom(self):
        m = self.mgr(); self.assertFalse(m.status()["configured"])
        st = m.select({"ip": "tv.lan", "control_url": "http://tv.lan:55000/whatever/ctl", "rendering_url": "http://tv.lan:55000/rc", "name": "Kitchen"})
        self.assertTrue(st["configured"]); self.assertEqual(st["tv"]["control_url"], "http://tv.lan:55000/whatever/ctl"); self.assertTrue(st["capabilities"]["volume"])
        with self.assertRaises(ValueError): m.select({"ip": "-bad"})
        self.assertEqual(m.select({"mode": "screen"})["mode"], "screen")

    def test_diagnose_routes(self):
        self.assertEqual(OnboardingManager.diagnose({"vpn_or_ap_isolation": True})["recommended_mode"], "screen")
        self.assertEqual(OnboardingManager.diagnose({"target_preference": "phone"})["recommended_mode"], "phone")
        r = OnboardingManager.diagnose({"same_wifi": False, "popup_seen": False, "tv_brand": "LG"})
        self.assertEqual(r["recommended_mode"], "dlna"); self.assertTrue(any("LG" in a for a in r["actions"]))

    def test_scan_offline_and_manual(self):
        self.wifi = {"ip": "127.0.0.1", "on_wifi": False}
        self.assertIn("hint", self.mgr().scan())
        r = self.mgr(inspect_fn=lambda ip, port_hint=None: {"ip": ip}).scan("10.0.0.7")
        self.assertEqual(r["devices"][0]["ip"], "10.0.0.7")

    def test_send_test_clip_casts_served_url(self):
        calls = []
        class Fake:
            def __init__(self, **kw): calls.append(kw)
            def set_uri(self, url, title=""): calls.append(url)
            def play(self): calls.append("play")
        m = self.mgr(dlna_factory=Fake); m.select({"ip": "10.0.0.5"})
        with patch("app_core.onboarding.ThreadingHTTPServer") as srv:
            srv.return_value.server_port = 5555
            r = m.send_test(host_ip="10.0.0.2")
        self.assertTrue(r["ok"]); self.assertEqual(calls[1], "http://10.0.0.2:5555/minis-test.ts"); self.assertEqual(calls[2], "play")
        with self.assertRaises(ValueError): m.send_test(host_ip="127.0.0.1")

    def test_fallback_clip_is_mpegts(self):
        p, real = build_test_clip(tempfile.mktemp(dir=self.tmp.name, suffix=".ts"), ffmpeg="/nonexistent")
        data = p.read_bytes(); self.assertFalse(real); self.assertEqual(data[0], 0x47); self.assertEqual(len(data) % 188, 0)


class RuntimeExtrasTests(unittest.TestCase):
    def test_url_keys_and_wifi_fallback(self):
        self.assertTrue(_valid("MINIS_TV_CONTROL_URL", "http://tv.lan:55000/ctl"))
        self.assertFalse(_valid("MINIS_TV_CONTROL_URL", "file:///etc/passwd"))
        with patch("app_core.runtime_config._wifi_ip", return_value=None):
            self.assertFalse(detect_wifi_network()["on_wifi"])


if __name__ == "__main__":
    unittest.main()
