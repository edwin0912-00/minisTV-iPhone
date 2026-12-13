import json, threading, unittest, urllib.request, urllib.error
from http.server import ThreadingHTTPServer
from types import SimpleNamespace
from panel import api


class Store:
    def __init__(self): self.d = {}
    def get_setting(self, k, default=None): return self.d.get(k, default)
    def set_setting(self, k, v): self.d[k] = v


class State:
    def __init__(self):
        self.store = Store(); self.screens = {}; self.screen_lock = threading.Lock()
        self.sessions = SimpleNamespace(backend=SimpleNamespace(_jobs={}), _active=None, state_dir=None)
        self.applied = 0
    def screen_list(self): return api.PanelState.screen_list(self)
    def apply_settings(self): self.applied += 1


class ScreenReceiverTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.lan = ThreadingHTTPServer(("127.0.0.1", 0), api.LanScreenHandler); threading.Thread(target=cls.lan.serve_forever, daemon=True).start()
        cls.panel = ThreadingHTTPServer(("127.0.0.1", 0), api.Handler); threading.Thread(target=cls.panel.serve_forever, daemon=True).start()
    @classmethod
    def tearDownClass(cls):
        for s in (cls.lan, cls.panel): s.shutdown(); s.server_close()
    def setUp(self): api._state = State()

    def get(self, server, path):
        try:
            with urllib.request.urlopen(f"http://127.0.0.1:{server.server_port}{path}") as r: return r.status, r.read()
        except urllib.error.HTTPError as e: return e.code, e.read()

    def post(self, path, body):
        req = urllib.request.Request(f"http://127.0.0.1:{self.panel.server_port}{path}", json.dumps(body).encode(), {"Content-Type": "application/json"})
        try:
            with urllib.request.urlopen(req) as r: return r.status, json.loads(r.read())
        except urllib.error.HTTPError as e: return e.code, json.loads(e.read())

    def test_tv_browser_registers_receives_play_and_is_read_only(self):
        code, raw = self.get(self.lan, "/screen"); self.assertEqual(code, 200); self.assertIn(b"minisTV", raw)
        code, raw = self.get(self.lan, "/api/screen/poll?id=tvabcdef12&name=Tizen&pos=3.5"); self.assertEqual(json.loads(raw)["cmd"], {})
        self.assertTrue(api._state.screen_list()[0]["online"])
        code, r = self.post("/api/kino/screens/send", {"id": "tvabcdef12", "url": "/api/sessions/abc/phone.m3u8", "title": "Film", "from": 12})
        self.assertTrue(r["ok"], r)
        cmd = json.loads(self.get(self.lan, "/api/screen/poll?id=tvabcdef12")[1])["cmd"]
        self.assertEqual((cmd["action"], cmd["url"], cmd["from"]), ("play", "/api/sessions/abc/phone.m3u8", 12.0))
        self.assertIn("error", self.post("/api/kino/screens/send", {"id": "tvabcdef12", "url": "https://evil.example/x.m3u8"})[1])
        self.assertEqual(self.get(self.lan, "/api/settings")[0], 404)       # nothing stateful on the LAN side
        self.assertEqual(self.get(self.lan, "/api/sessions/abc/phone.m3u8")[0], 503)

    def test_settings_freedom_with_validation(self):
        code, r = self.post("/api/settings", {"catalog_base": "https://hdrezka.la", "tv_control_url": "http://tv.lan:55000/ctl", "ui_lang": "en"})
        self.assertEqual(code, 200, r); self.assertEqual(api._state.applied, 1)
        self.assertEqual(self.post("/api/settings", {"catalog_base": "file:///etc/passwd"})[0], 400)
        self.assertEqual(self.post("/api/settings", {"mode": "auto", "mbps": 20})[0], 200)
        code, raw = self.get(self.panel, "/api/version"); self.assertIsInstance(json.loads(raw)["v"], int)


if __name__ == "__main__":
    unittest.main()
