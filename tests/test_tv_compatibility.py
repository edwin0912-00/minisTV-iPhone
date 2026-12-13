"""Fixture tests for tinyTV compatibility model, honest capabilities, and safe wizard flow."""
from __future__ import annotations

import tempfile
import threading
import unittest
from pathlib import Path
from unittest.mock import patch

from app_core.onboarding import OnboardingManager
from app_core.store import Store
from app_core.tv_compatibility import (
    COMMANDS,
    STATE_IMPLEMENTED,
    STATE_UNKNOWN,
    STATE_VERIFIED,
    VERIFIED_MODELS,
    assess_device,
    lookup_verified_model,
)
from app_core.tv_discovery import discover_tvs, inspect_tv, parse_description

ROOT = Path(__file__).resolve().parents[1]

IDENTICAL_XML_1 = """<root xmlns="urn:schemas-upnp-org:device-1-0"><device>
<friendlyName>Samsung QLED 55</friendlyName><manufacturer>Samsung Electronics</manufacturer>
<modelName>QE55Q60</modelName><UDN>uuid:same-model-1</UDN><serviceList>
<service><serviceType>urn:schemas-upnp-org:service:AVTransport:1</serviceType><controlURL>/upnp/av1</controlURL></service>
<service><serviceType>urn:schemas-upnp-org:service:RenderingControl:1</serviceType><controlURL>/upnp/rc1</controlURL></service>
</serviceList></device></root>"""

IDENTICAL_XML_2 = IDENTICAL_XML_1.replace("uuid:same-model-1", "uuid:same-model-2")

TRANSPORT_ONLY_XML = """<root xmlns="urn:schemas-upnp-org:device-1-0"><device>
<friendlyName>Bedroom TV</friendlyName><manufacturer>LG Electronics</manufacturer>
<modelName>55UQ75</modelName><UDN>uuid:lg-transport-only</UDN><serviceList>
<service><serviceType>urn:schemas-upnp-org:service:AVTransport:1</serviceType><controlURL>/av</controlURL></service>
</serviceList></device></root>"""

VOLUME_ONLY_XML = """<root xmlns="urn:schemas-upnp-org:device-1-0"><device>
<friendlyName>Soundbar Renderer</friendlyName><manufacturer>Sony</manufacturer>
<modelName>HT-A5000</modelName><UDN>uuid:sony-rc-only</UDN><serviceList>
<service><serviceType>urn:schemas-upnp-org:service:RenderingControl:1</serviceType><controlURL>/rc</controlURL></service>
</serviceList></device></root>"""

UNKNOWN_MODEL_XML = """<root xmlns="urn:schemas-upnp-org:device-1-0"><device>
<friendlyName>Generic Screen</friendlyName><UDN>uuid:generic-1</UDN><serviceList>
<service><serviceType>urn:schemas-upnp-org:service:AVTransport:1</serviceType><controlURL>/dmr/av</controlURL></service>
</serviceList></device></root>"""


class MemoryStore:
    def __init__(self):
        self.d = {}

    def get_setting(self, k, default=None):
        return self.d.get(k, default)

    def set_setting(self, k, v):
        self.d[k] = v


class CompatibilityModelTests(unittest.TestCase):
    def test_partial_capabilities_separate_transport_volume_and_wake(self):
        t_only = parse_description(TRANSPORT_ONLY_XML, "http://10.0.0.10:1900/desc.xml")
        c_t = t_only["compatibility"]
        self.assertTrue(c_t["evidence"]["dlna_transport"]["available"])
        self.assertEqual(c_t["evidence"]["dlna_transport"]["state"], STATE_IMPLEMENTED)
        self.assertFalse(c_t["evidence"]["dlna_volume"]["available"])
        self.assertEqual(c_t["evidence"]["dlna_volume"]["state"], STATE_UNKNOWN)
        self.assertFalse(c_t["evidence"]["wake"]["available"])
        self.assertEqual(c_t["evidence"]["wake"]["state"], STATE_UNKNOWN)
        self.assertEqual(c_t["commands"]["play_video"], STATE_IMPLEMENTED)
        self.assertEqual(c_t["commands"]["pause"], STATE_IMPLEMENTED)
        self.assertEqual(c_t["commands"]["seek"], STATE_IMPLEMENTED)
        self.assertEqual(c_t["commands"]["volume"], STATE_UNKNOWN)
        self.assertEqual(c_t["commands"]["wake"], STATE_UNKNOWN)
        self.assertFalse(c_t["physically_verified"])

        v_only = parse_description(VOLUME_ONLY_XML, "http://10.0.0.11:1900/desc.xml")
        c_v = v_only["compatibility"]
        self.assertFalse(c_v["evidence"]["dlna_transport"]["available"])
        self.assertEqual(c_v["evidence"]["dlna_transport"]["state"], STATE_UNKNOWN)
        self.assertTrue(c_v["evidence"]["dlna_volume"]["available"])
        self.assertEqual(c_v["evidence"]["dlna_volume"]["state"], STATE_IMPLEMENTED)
        self.assertEqual(c_v["commands"]["play_video"], STATE_UNKNOWN)
        self.assertEqual(c_v["commands"]["volume"], STATE_IMPLEMENTED)

        with_wake = assess_device({
            "ip": "10.0.0.12",
            "control_url": "http://10.0.0.12/av",
            "mac": "AA:BB:CC:DD:EE:FF",
        })
        self.assertTrue(with_wake["evidence"]["dlna_transport"]["available"])
        self.assertFalse(with_wake["evidence"]["dlna_volume"]["available"])
        self.assertTrue(with_wake["evidence"]["wake"]["available"])
        self.assertEqual(with_wake["commands"]["wake"], STATE_IMPLEMENTED)

    def test_brand_name_alone_never_enables_commands(self):
        c = assess_device({
            "ip": "10.0.0.20",
            "brand": "hisense",
            "manufacturer": "Hisense",
            "model": "55A56EEVS",
            "protocols": ["hisense_mqtt"],
        })
        self.assertEqual(c["family"], "hisense_vidaa")
        self.assertFalse(c["physically_verified"])
        for cmd in ("play_video", "volume", "pause", "seek", "wake"):
            self.assertEqual(c["commands"][cmd], STATE_UNKNOWN, f"{cmd} must stay unknown without endpoint evidence")

    def test_unknown_model_does_not_guess_brand_or_claim_physical_verification(self):
        d = parse_description(UNKNOWN_MODEL_XML, "http://10.0.0.30:49152/desc.xml")
        self.assertEqual(d["manufacturer"], "")
        self.assertEqual(d["model"], "")
        c = d["compatibility"]
        self.assertEqual(c["manufacturer"], "")
        self.assertEqual(c["model"], "")
        self.assertFalse(c["known_model"])
        self.assertEqual(c["family"], "dlna_generic")
        self.assertFalse(c["physically_verified"])
        self.assertEqual(c["verification_status"], "unverified")

        bare = inspect_tv("10.0.0.31", fetch=lambda *a, **kw: (_ for _ in ()).throw(OSError()), connector=lambda h, p, t: p == 8008)
        self.assertEqual(bare["manufacturer"], "")
        self.assertEqual(bare["model"], "")
        self.assertEqual(bare["compatibility"]["family"], "cast")
        self.assertFalse(bare["compatibility"]["physically_verified"])
        self.assertEqual(bare["compatibility"]["commands"]["play_video"], STATE_UNKNOWN)

    def test_verified_record_requires_exact_model_and_firmware(self):
        self.assertEqual(VERIFIED_MODELS, ())
        sample = ({
            "manufacturer": "Hisense",
            "model": "55A56EEVS",
            "firmware": "V0000.06.12A",
            "commands": {"play_video": STATE_VERIFIED, "volume": STATE_VERIFIED},
        },)
        self.assertIsNone(lookup_verified_model("Hisense", "55A56EEVS", "", verified_models=sample))
        self.assertIsNone(lookup_verified_model("Hisense", "55A56EEVS", "V0000.07.00A", verified_models=sample))
        self.assertIsNone(lookup_verified_model("Hisense", "65A56EEVS", "V0000.06.12A", verified_models=sample))
        exact = assess_device(
            {"ip": "10.0.0.40", "manufacturer": "Hisense", "model": "55A56EEVS", "firmware": "V0000.06.12A", "control_url": "http://10.0.0.40/av"},
            verified_models=sample,
        )
        self.assertTrue(exact["physically_verified"])
        self.assertEqual(exact["commands"]["play_video"], STATE_VERIFIED)
        self.assertEqual(exact["commands"]["wake"], STATE_UNKNOWN)
        self.assertEqual(set(exact["commands"].keys()), set(COMMANDS))


class WizardFlowFixtureTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.store = MemoryStore()
        self.wifi = {"ip": "10.0.0.2", "subnet": "10.0.0.0/24", "on_wifi": True}

    def tearDown(self):
        self.tmp.cleanup()

    def mgr(self, **kw):
        return OnboardingManager(self.store, wifi_fn=lambda: self.wifi, state_dir=self.tmp.name, ffmpeg="/nonexistent", **kw)

    def test_two_identical_tvs_disambiguation_saved_choice_and_ip_change(self):
        tv1 = parse_description(IDENTICAL_XML_1, "http://10.0.0.50:9197/dmr")
        tv2 = parse_description(IDENTICAL_XML_2, "http://10.0.0.51:9197/dmr")

        discovered = discover_tvs(
            ssdp_fn=lambda: ([
                {"ip": "10.0.0.50", "location": "http://10.0.0.50:9197/dmr"},
                {"ip": "10.0.0.51", "location": "http://10.0.0.51:9197/dmr"},
            ], False),
            inspect_fn=lambda ip, locations=None: tv1 if ip == "10.0.0.50" else tv2,
        )
        self.assertEqual(len(discovered["devices"]), 2)
        self.assertTrue(all(d["needs_room_label"] for d in discovered["devices"]))
        self.assertEqual({d["device_id"] for d in discovered["devices"]}, {"uuid:same-model-1", "uuid:same-model-2"})

        m = self.mgr(discover_fn=lambda **kw: discovered)
        scan1 = m.scan()
        self.assertEqual(scan1["wizard_state"], "tv_found_awaiting_confirm")
        self.assertTrue(all(d["needs_room_label"] for d in scan1["devices"]))

        # Pick the second TV with a room label.
        m.select({**tv2, "mode": "dlna", "room": "Спальня"})
        # Simulate TV2 moving to a new IP while keeping its UDN.
        tv2_moved = parse_description(IDENTICAL_XML_2, "http://10.0.0.77:9197/dmr")
        m2 = self.mgr(discover_fn=lambda **kw: {"devices": [tv1, tv2_moved], "ssdp_blocked": False, "scanned_subnet": "10.0.0.0/24"})
        scan2 = m2.scan()
        by_udn = {d["udn"]: d for d in scan2["devices"]}
        self.assertFalse(by_udn["uuid:same-model-1"]["is_saved_selection"])
        self.assertTrue(by_udn["uuid:same-model-2"]["is_saved_selection"])
        self.assertTrue(by_udn["uuid:same-model-2"]["ip_changed"])
        self.assertEqual(by_udn["uuid:same-model-2"]["room"], "Спальня")

    def test_select_never_triggers_playback_or_power_and_reports_honest_states(self):
        dlna_calls = []

        class GuardDlna:
            def __init__(self, **kw):
                dlna_calls.append(("init", kw))
            def set_uri(self, *a, **kw):
                dlna_calls.append(("set_uri", a))
            def play(self):
                dlna_calls.append(("play",))

        m = self.mgr(dlna_factory=GuardDlna)
        self.assertEqual(m.status()["wizard_state"], "tv_not_found")
        self.assertFalse(m.status()["power_test_allowed"])

        st = m.select({
            "mode": "dlna",
            "ip": "10.0.0.50",
            "name": "Living Room",
            "manufacturer": "Samsung Electronics",
            "model": "QE55Q60",
            "control_url": "http://10.0.0.50:9197/upnp/av1",
        })
        self.assertEqual(dlna_calls, [], "Selecting a TV must not send playback or power commands")
        self.assertEqual(st["wizard_state"], "remote_ready_video_untested")
        self.assertFalse(st["video_verified"])
        self.assertFalse(st["power_test_allowed"])
        self.assertTrue(st["capabilities"]["dlna_transport"])
        self.assertFalse(st["capabilities"]["dlna_volume"])
        self.assertFalse(st["capabilities"]["wake"])

        self.wifi = {"ip": "127.0.0.1", "on_wifi": False, "permission_denied": True}
        self.assertEqual(m.status()["wizard_state"], "no_permission")
        self.assertEqual(m.scan()["wizard_state"], "no_permission")

    def test_safe_retry_prevents_duplicate_commands_and_recovers_after_failure(self):
        entered = threading.Event()
        release = threading.Event()
        calls = []

        class BlockingDlna:
            def __init__(self, **kw):
                pass
            def set_uri(self, url, title=""):
                calls.append(("set_uri", url))
                entered.set()
                release.wait(2)
            def play(self):
                calls.append(("play",))

        m = self.mgr(dlna_factory=BlockingDlna)
        m.select({"mode": "dlna", "ip": "10.0.0.50", "control_url": "http://10.0.0.50/av"})

        first_res = {}
        with patch("app_core.onboarding.ThreadingHTTPServer") as srv:
            srv.return_value.server_port = 5556
            t = threading.Thread(target=lambda: first_res.update(m.send_test(host_ip="10.0.0.2", attempt_id="try-1")))
            t.start()
            self.assertTrue(entered.wait(2))
            second = m.send_test(host_ip="10.0.0.2", attempt_id="try-2")
            self.assertFalse(second["ok"])
            self.assertTrue(second["in_flight"])
            self.assertTrue(second["duplicate_prevented"])
            release.set()
            t.join(2)

            self.assertTrue(first_res["ok"])
            # Replaying the exact same attempt_id after success must not duplicate TV commands.
            replay = m.send_test(host_ip="10.0.0.2", attempt_id="try-1")
            self.assertTrue(replay["ok"])
            self.assertTrue(replay["duplicate_prevented"])
            self.assertEqual(len([c for c in calls if c[0] == "play"]), 1)

        # Retry after a failed TV command cleans up and sends one clean retry.
        fail_once = {"n": 0}
        retry_calls = []

        class FlakyDlna:
            def __init__(self, **kw):
                pass
            def set_uri(self, url, title=""):
                retry_calls.append("set_uri")
            def play(self):
                retry_calls.append("play")
                fail_once["n"] += 1
                if fail_once["n"] == 1:
                    raise RuntimeError("TV busy")

        m_fail = self.mgr(dlna_factory=FlakyDlna)
        m_fail.select({"mode": "dlna", "ip": "10.0.0.50", "control_url": "http://10.0.0.50/av"})
        with patch("app_core.onboarding.ThreadingHTTPServer") as srv:
            srv.return_value.server_port = 5557
            r1 = m_fail.send_test(host_ip="10.0.0.2", attempt_id="fail-1")
            self.assertFalse(r1["ok"])
            r2 = m_fail.send_test(host_ip="10.0.0.2", attempt_id="fail-2")
            self.assertTrue(r2["ok"])
        self.assertEqual(retry_calls, ["set_uri", "play", "set_uri", "play"])

    def test_viewer_name_reuses_existing_store_without_profiles_or_history_loss(self):
        real_store = Store(Path(self.tmp.name) / "state.sqlite3")
        real_store.set_setting("app_role", "remote_only")
        sess = real_store.create_session(
            {"title": "Dune"},
            {"source": "https://example.test/dune.mp4", "title": "Dune", "size_bytes": 1024},
            mode="bounded",
        )
        m = OnboardingManager(real_store, wifi_fn=lambda: self.wifi, state_dir=self.tmp.name, ffmpeg="/nonexistent")
        st1 = m.select({"mode": "phone", "viewer_name": "Олексій"})
        self.assertEqual(st1["viewer_name"], "Олексій")
        self.assertEqual(real_store.get_setting("app_role"), "remote_only")

        # Renaming viewer_name never resets history and preserves existing settings.
        st2 = m.select({"mode": "screen", "viewer_name": "Alex"})
        self.assertEqual(st2["viewer_name"], "Alex")
        self.assertEqual(st2["mode"], "screen")
        self.assertEqual(real_store.get_session(sess["id"])["film"]["title"], "Dune")
        self.assertEqual(real_store.get_setting("app_role"), "remote_only")

        # Omitting viewer_name preserves the previously saved name.
        st3 = m.select({"mode": "dlna", "ip": "10.0.0.55"})
        self.assertEqual(st3["viewer_name"], "Alex")

    def test_setup_html_preserves_destinations_and_honest_tv_step(self):
        html = (ROOT / "panel" / "tiny" / "setup.html").read_text()
        for marker in (
            'data-mode="dlna"',
            'data-mode="screen"',
            'data-mode="phone"',
            'id="viewerName"',
            'DLNA транспорт:',
            'Гучність:',
            'Пробудження:',
            'Фізично не перевірено',
            'Живлення ТВ не перевіряється',
            'id="testSkip"',
        ):
            self.assertIn(marker, html)
        # Ensure pick() never calls sendTest() automatically.
        pick_block = html[html.index("async function pick(d)"):html.index("async function sendTest()")]
        self.assertNotIn("sendTest(", pick_block)


if __name__ == "__main__":
    unittest.main()
