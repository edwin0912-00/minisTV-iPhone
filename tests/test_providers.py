import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

from app_core.catalog import Catalog
from app_core.providers.altsrc import AltSourceProvider, parse_master
from app_core.providers.base import Blocked, HostPacer, fetch, is_challenge
from app_core.providers.metadata import MetadataProvider
from app_core.voices import VoiceService

ROOT = Path(__file__).resolve().parents[1]
MASTER = """#EXTM3U
#EXT-X-MEDIA:TYPE=AUDIO,GROUP-ID="a",NAME="audio0",LANGUAGE="ukr",URI="a0.m3u8"
#EXT-X-MEDIA:TYPE=AUDIO,GROUP-ID="a",NAME="audio1",LANGUAGE="eng",URI="a1.m3u8"
#EXT-X-STREAM-INF:BANDWIDTH=3000000,RESOLUTION=1280x720,AUDIO="a"
v720.m3u8
#EXT-X-STREAM-INF:BANDWIDTH=900000,RESOLUTION=640x360,AUDIO="a"
v360.m3u8
"""
EMBED = 'makePlayer({hls: "https://cdn.example/m.m3u8?t=1", audio: {"names":["Дубляж UA","Original"]}, cc: [{"name":"Укр","url":"https://cdn.example/uk.vtt"}]})'


class PacerTests(unittest.TestCase):
    def test_gap_cooldown_and_persistence(self):
        now = [100.0]; slept = []
        with tempfile.TemporaryDirectory() as td:
            p = HostPacer(Path(td) / "pace.json", page_gap=10, clock=lambda: now[0], sleep=slept.append)
            p.wait("a.example"); p.wait("a.example")
            self.assertEqual(slept, [10.0])
            p.report("a.example", "check", "captcha")
            with self.assertRaises(Blocked): p.wait("a.example")
            p2 = HostPacer(Path(td) / "pace.json", clock=lambda: now[0])
            self.assertGreater(p2.paused_until("a.example"), now[0])
            self.assertEqual((Path(td) / "pace.json").stat().st_mode & 0o777, 0o600)

    def test_challenge_is_reported_never_bypassed(self):
        self.assertTrue(is_challenge("<title>Just a moment...</title>")); self.assertTrue(is_challenge("", 429)); self.assertFalse(is_challenge("ok"))
        with self.assertRaises(Blocked):
            fetch("https://x.example/", opener=lambda r, t: (200, b"<div class='cf-chl'>"))


class AltSrcTests(unittest.TestCase):
    def provider(self, pages):
        seen = []
        def http(url, kind, headers):
            seen.append((url, headers))
            for k, v in pages.items():
                if k in url: return v
            return 404, ""
        p = AltSourceProvider(http=http); p.seen = seen; return p

    def test_parse_master(self):
        audio, q = parse_master(MASTER, "https://cdn.example/x/m.m3u8")
        self.assertEqual(q["720"], "https://cdn.example/x/v720.m3u8"); self.assertEqual(audio["audio0"], ("ukr", "https://cdn.example/x/a0.m3u8"))

    def test_collaps_voices_carry_safari_ua_and_audio_playlist(self):
        p = self.provider({"/embed/imdb/tt1160419": (200, EMBED), "m.m3u8": (200, MASTER)})
        r = p.find_streams(imdb="tt1160419")
        self.assertEqual(r["providers"]["collaps"]["n"], 2)
        v = r["voices"][0]
        self.assertEqual((v["name"], v["lang"], v["provider"]), ("Дубляж UA", "uk", "collaps"))
        self.assertIn("Safari", v["user_agent"]); self.assertTrue(v["audio"].endswith("a0.m3u8")); self.assertFalse(v["muxed"])
        self.assertEqual(r["subtitles"][0]["lang"], "uk")

    def test_collaps_404_is_clean_absence(self):
        r = self.provider({}).collaps("tt0000001")
        self.assertEqual((r["state"], r["voices"]), ("ok", []))

    def test_ashdi_muxed_voice(self):
        page = "new Playerjs({id:'p', file:'[{\"title\":\"Українська\",\"file\":\"https://ashdi.vip/m.m3u8\"}]', poster:''})"
        p = self.provider({"ashdi.vip/vod/1": (200, page), "ashdi.vip/m.m3u8": (200, MASTER)})
        r = p.ashdi("https://ashdi.vip/vod/1")
        self.assertEqual(r["voices"][0]["provider"], "ashdi"); self.assertTrue(r["voices"][0]["muxed"])

    def test_land_keyframe(self):
        pl = "#EXTM3U\n#EXTINF:6.0,\na\n#EXTINF:6.4,\nb\n#EXTINF:5.0,\nc\n"
        self.assertEqual(AltSourceProvider(http=lambda *a: (404, "")).land_keyframe(pl, 13), {"start": 13.0, "segment_start": 12.4})


class MetadataTests(unittest.TestCase):
    def test_tvmaze_without_key_and_tmdb_with_key(self):
        show = {"id": 1, "name": "Show", "premiered": "2020-01-01", "image": {"medium": "p.jpg"}, "rating": {"average": 8}, "externals": {"imdb": "tt1"}, "genres": ["Drama"],
                "_embedded": {"episodes": [{"season": 1, "number": 1}, {"season": 1, "number": 2}]}}
        urls = []
        def http(url):
            urls.append(url)
            if "tvmaze" in url and "/search/" in url: return 200, json.dumps([{"show": show}])
            if "tvmaze" in url: return 200, json.dumps(show)
            return 200, json.dumps({"results": [{"id": 5, "media_type": "movie", "title": "Film", "release_date": "2021-02-02", "poster_path": "/x.jpg"}]})
        m = MetadataProvider(http=http)
        self.assertEqual(m.discover(query="show")[0]["imdb"], "tt1")
        self.assertEqual(m.title_info(tvmaze_id=1)["seasons"], [{"n": 1, "episodes": [1, 2]}])
        self.assertFalse(any("themoviedb" in u for u in urls))
        r = MetadataProvider(http=http, tmdb_key="k").discover()
        self.assertEqual((r[0]["title"], r[0]["year"], r[0]["series"]), ("Film", 2021, False))


class MirrorFreedomTests(unittest.TestCase):
    def test_catalog_accepts_configured_mirror(self):
        body = '<div class="b-content__inline_item" data-url="https://hdrezka.la/films/1-one.html"><div class="b-content__inline_item-link"><a>One</a><div>2020</div></div></div>'
        self.assertEqual(Catalog(opener=lambda r, t: body, base_url="https://hdrezka.la").search("x")[0]["url"], "https://hdrezka.la/films/1-one.html")
        self.assertEqual(Catalog(opener=lambda r, t: body).search("x")["status"], "needs_verification")

    def test_voices_allow_configured_mirror_but_not_lan(self):
        with tempfile.TemporaryDirectory() as td:
            v = VoiceService(state_dir=td, http_client=lambda *a, **k: (200, b'<div class="b-translator__item" data-id="1" title="UA"></div>'))
            self.assertEqual(v.discover("https://hdrezka.la/films/1-x.html")["status"], "error")
            v.allow_host("hdrezka.la")
            self.assertEqual(v.discover("https://hdrezka.la/films/1-x.html")["status"], "ready")
            v.allow_host("127.0.0.1")
            self.assertEqual(v.discover("https://127.0.0.1/films/1-x.html")["status"], "error")


class TsearchTests(unittest.TestCase):
    def test_eztv_registered_and_diversity_ranking(self):
        code = ("import tsearch,json;"
                "r=lambda t,tr,s:dict(title=t,tracker=tr,seeds=s,grade='g',size_gb=1);"
                "x=tsearch.rank_releases([r('a','jacred',90),r('b','jacred',80),r('c','apibay',70),r('d','knaben',0)]);"
                "print(json.dumps(['eztv' in tsearch.SOURCES,[i['title'] for i in x]]))")
        out = json.loads(subprocess.check_output([sys.executable, "-c", code], cwd=ROOT, text=True))
        self.assertTrue(out[0]); self.assertEqual(out[1], ["a", "c", "b", "d"])


if __name__ == "__main__":
    unittest.main()
