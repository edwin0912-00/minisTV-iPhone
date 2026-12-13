import json
import random
import tempfile
import unittest
from array import array
from pathlib import Path

from app_core.audio_sync import correlate, envelope, estimate_offset
from app_core.identity import IdentityResolver, keys_for
from app_core.preflight import probe_media, summarize
from app_core.store import Store


class IdentityTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory(); self.store = Store(Path(self.tmp.name) / "db.sqlite3")
    def tearDown(self):
        self.store.close(); self.tmp.cleanup()

    def test_keys(self):
        k = keys_for({"title": "Дюна", "original": "Dune", "year": "2021", "imdb": "tt1160419", "url": "https://rezka.ag/films/fiction/41700-dyuna-2021.html",
                      "magnet": "magnet:?xt=urn:btih:abcdefabcdefabcdefabcdefabcdefabcdefabcd"})
        self.assertEqual(k[:3], ["imdb:tt1160419", "rz:41700", "tor:ABCDEFABCDEFABCDEFABCDEFABCDEFABCDEFABCD"]); self.assertIn("nm:dune|2021", k)

    def test_torrent_and_catalogue_merge_into_one_identity(self):
        r = IdentityResolver(self.store)
        a = r.canonical({"title": "Dune", "original": "Dune", "year": 2021, "magnet": "magnet:?xt=urn:btih:" + "A" * 40})
        b = r.canonical({"title": "Дюна", "original": "Dune", "year": 2021, "url": "https://rezka.ag/films/x/41700-dyuna.html"})
        self.assertEqual(a, b)
        self.assertEqual(self.store.resolve_identity(["rz:41700"])["canonical_id"], a)
        self.assertEqual(len(self.store.list_identities()), 1)

    def test_schema_v2_reopen_and_nudges(self):
        self.store.set_audio_nudge("film|rel|voice", -1.3, verified=True)
        self.store.close(); self.store = Store(Path(self.tmp.name) / "db.sqlite3")
        self.assertEqual(self.store.get_audio_nudge("film|rel|voice"), {"offset": -1.3, "ratio": 1.0, "verified": True})
        self.assertEqual(self.store._db.execute("PRAGMA user_version").fetchone()[0], 2)
        with self.assertRaises(ValueError): self.store.set_audio_nudge("k", float("nan"))


class PreflightTests(unittest.TestCase):
    INFO = {"format": {"duration": "7200", "bit_rate": "45000000"}, "streams": [
        {"index": 0, "codec_type": "video", "codec_name": "hevc", "width": 3840, "height": 2160, "codec_tag_string": "dvh1", "side_data_list": [{"side_data_type": "DOVI configuration record", "dv_profile": 5}]},
        {"index": 1, "codec_type": "audio", "codec_name": "truehd", "channels": 8, "tags": {"language": "eng"}},
        {"index": 2, "codec_type": "audio", "codec_name": "ac3", "channels": 6, "tags": {"language": "ukr", "title": "Дубляж"}},
        {"index": 3, "codec_type": "subtitle", "codec_name": "subrip", "tags": {"language": "ukr"}},
        {"index": 4, "codec_type": "subtitle", "codec_name": "hdmv_pgs_subtitle"}]}

    def test_summary_flags(self):
        s = summarize(self.INFO)
        self.assertTrue(s["dv5"]); self.assertIn("high_bitrate", s["warnings"]); self.assertEqual(s["bitrate_mbps"], 45.0)
        self.assertEqual([a["tv_safe"] for a in s["audio_tracks"]], [False, True]); self.assertEqual(s["audio_tracks"][1]["lang"], "ukr")
        self.assertEqual([x["text_based"] for x in s["subtitle_tracks"]], [True, False])

    def test_runner_and_failure(self):
        cmds = []
        r = probe_media("http://x/a.mkv", user_agent="UA", runner=lambda c, t: (cmds.append(c), (0, json.dumps(self.INFO)))[1])
        self.assertTrue(r["ok"]); self.assertIn("-user_agent", cmds[0])
        self.assertFalse(probe_media("x", runner=lambda c, t: (1, ""))["ok"])


class SyncTests(unittest.TestCase):
    def signal(self, seconds, seed=7):
        rnd = random.Random(seed); out = array("h")
        for _ in range(int(seconds * 25)):
            loud = rnd.choice((200, 200, 200, 9000))
            out.extend(int(loud * rnd.uniform(-1, 1)) for _ in range(16))
        return out

    def test_correlate_finds_known_shift(self):
        base = self.signal(90)
        ref = envelope(base[400 * 20: 400 * 65])          # 45 s from t=20
        dub = envelope(base[400 * 17: 400 * 102])         # starts 3 s earlier -> ref matches dub at +3 s
        lag, conf = correlate(ref, dub)
        self.assertAlmostEqual(lag, 3.0, delta=0.08); self.assertGreater(conf, 0.1)

    def test_estimate_offset_constant_shift_verified(self):
        base = self.signal(400, seed=3)
        shift = 1.5  # dub plays 1.5 s later than video
        def runner(cmd):
            start = float(cmd[cmd.index("-ss") + 1]); dur = float(cmd[cmd.index("-t") + 1]); src = cmd[cmd.index("-i") + 1]
            off = start - (shift if src == "dub" else 0)
            a = int(max(0, off) * 400); return base[a:a + int(dur * 400)].tobytes()
        r = estimate_offset("video", 0, "dub", 0, duration=300, ffmpeg_bin="ff", runner=runner)
        self.assertTrue(r["ok"]); self.assertAlmostEqual(r["offset"], 1.5, delta=0.1); self.assertTrue(r["verified"], r)


if __name__ == "__main__":
    unittest.main()
