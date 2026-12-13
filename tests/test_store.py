import os
import tempfile
import threading
import unittest
from pathlib import Path

from app_core.store import Store


class StoreTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.path = Path(self.tmp.name) / "db.sqlite3"
        self.store = Store(self.path)

    def tearDown(self):
        self.store.close()
        self.tmp.cleanup()

    def create(self, **kw):
        return self.store.create_session({"title":"Кіно 🎬", "key":"film-1"}, {"provider_id":"p:42", "url":"https://example.invalid/release"}, "bounded", {"id":"voice-ua", "label":"Озвучення"}, **kw)

    def test_crud_resume_and_reopen(self):
        s=self.create()
        self.assertEqual(s["state"],"idle")
        self.assertEqual(s["release"]["provider_id"],"p:42")
        self.store.update_session(s["id"],state="paused",mode="keep",audio={"provider_id":"voice/x","label":"Українська"})
        self.store.update_progress(s["id"],37.25,120,buffer={"ready":True},alignment={"verified":False})
        sid=s["id"]; self.store.close(); self.store=Store(self.path)
        resumed=self.store.get_session(sid)
        self.assertEqual(resumed["position"],37.25); self.assertEqual(resumed["duration"],120)
        self.assertEqual(resumed["mode"],"keep"); self.assertEqual(resumed["state"],"paused")
        self.assertFalse(resumed["alignment"]["verified"])
        self.assertEqual(self.store.list_sessions()[0]["id"],sid)

    def test_voices_settings_unicode_roundtrip(self):
        voices=[{"provider_id":"ext:1","name":"Голос","alignment":{"ratio":1.01}}]
        self.store.save_voices("film:а",voices)
        self.assertEqual(self.store.get_voices("film:а"),voices)
        self.store.set_setting("選択",{"enabled":True,"text":"Привіт"})
        self.assertEqual(self.store.get_setting("選択"),{"enabled":True,"text":"Привіт"})
        self.assertEqual(self.store.get_setting("absent",7),7)

    def test_invalid_payloads_and_ids(self):
        for mode in ("stream","",None):
            with self.assertRaises(ValueError): self.store.create_session({}, {}, mode)
        s=self.create()
        for state in ("unknown","searching",""):
            with self.assertRaises(ValueError): self.store.update_session(s["id"],state=state)
        for val in (-1,float("nan"),float("inf"),True):
            with self.assertRaises(ValueError): self.store.update_progress(s["id"],val)
        with self.assertRaises(ValueError): self.store.create_session({"x":"z"*1_000_001},{},"keep")
        with self.assertRaises(ValueError): self.store.create_session({"x":float("nan")},{},"keep")
        for bad in (None,"", "x"*201, "a\x00b"):
            with self.assertRaises(ValueError): self.store.get_session(bad)
        with self.assertRaises(KeyError): self.store.update_session("missing-id",state="playing")

    def test_concurrent_progress_writes(self):
        s=self.create(); failures=[]
        def worker(n):
            try:
                for i in range(40): self.store.update_progress(s["id"],n*100+i,400,worker=n)
            except Exception as e: failures.append(e)
        threads=[threading.Thread(target=worker,args=(n,)) for n in range(6)]
        for t in threads:t.start()
        for t in threads:t.join()
        self.assertEqual(failures,[])
        result=self.store.get_session(s["id"])
        self.assertIn(result["position"],range(0,600))
        self.assertEqual(result["progress"]["worker"], result["position"]//100)

    def test_bounded_events_and_foreign_key(self):
        s=self.create()
        for i in range(510): self.store.add_event(s["id"],"tick",{"n":i})
        events=self.store.get_events(s["id"])
        self.assertEqual(len(events),100)
        all_events=self.store.get_events(s["id"],9999)
        self.assertEqual(len(all_events),500); self.assertEqual(all_events[0]["data"]["n"],10)
        with self.assertRaises(KeyError): self.store.add_event("missing","event")

    def test_path_isolation_and_private_permissions(self):
        s=self.create(); other=Store(Path(self.tmp.name)/"other.sqlite3")
        try: self.assertIsNone(other.get_session(s["id"]))
        finally: other.close()
        self.assertEqual(os.stat(self.path).st_mode & 0o777,0o600)

    def test_event_missing_and_limit_cap(self):
        with self.assertRaises(KeyError): self.store.add_event("nope","x")
        s=self.create(); self.store.add_event(s["id"],"one")
        self.assertEqual(len(self.store.get_events(s["id"],0)),0)
        with self.assertRaises(ValueError): self.store.list_sessions(-1)


if __name__ == "__main__": unittest.main()
