import unittest
from unittest.mock import Mock
from app_core.voices import VoiceService

URL = "https://rezka.ag/films/drama/12345-example-film.html"

class VoiceTests(unittest.TestCase):
    def service(self, **kw): return VoiceService(state_dir=self.tmp, **kw)
    def setUp(self):
        import tempfile
        self.tmp = tempfile.mkdtemp()
    def test_html_voices_and_uk_flag_duplicate(self):
        body = b'''<div class="b-translator__item" data-id="7" title="English"><span>English</span></div><div class="b-translator__item" data-translator_id="8" title="UA Ukrainian"><b>Ukrainian</b></div><div class="b-translator__item" data-id="8" title="Duplicate"></div>'''
        s=self.service(http_client=lambda *a,**k:(200,body))
        d=s.discover(URL)
        self.assertEqual(d["status"],"ready"); self.assertEqual([v["id"] for v in d["voices"]],["7","8"])
        self.assertEqual(d["voices"][1]["language"],"uk")
    def test_missing_and_different_markup(self):
        s=self.service(http_client=lambda *a,**k:(200,b'<html><title>Example</title><p>nothing</p></html>'))
        self.assertEqual(s.discover(URL)["status"],"error")
    def test_reject_hosts_credentials_local_and_nonhttps(self):
        s=self.service()
        for url in ("http://rezka.ag/films/12345-x", "https://evil.test/films/12345-x", "https://u:p@rezka.ag/films/12345-x", "https://localhost/films/12345-x", "https://127.0.0.1/films/12345-x"):
            self.assertEqual(s.discover(url)["status"],"error",url)
    def test_forbidden_and_challenge(self):
        self.assertEqual(self.service(http_client=lambda *a,**k:(403,b"" )).discover(URL)["status"],"needs_verification")
        self.assertEqual(self.service(http_client=lambda *a,**k:(200,b'<title>Verify you are human</title>')).discover(URL)["status"],"needs_verification")
    def test_cartoon_and_animation_paths_are_legitimate(self):
        s=self.service(http_client=lambda *a,**k:(200,b'<div class="b-translator__item" data-id="2" title="UA"></div>'))
        for url in ('https://rezka.ag/cartoons/comedy/1890-catdog.html','https://rezka.ag/animation/1890-title.html','https://rezka.ag/series/1890-title.html'):
            self.assertEqual(s.discover(url)['status'],'ready')
        self.assertEqual(s.discover('https://rezka.ag/other/1890-title.html')['status'],'error')

    def test_resolve_rejects_unavailable_episode_without_clicking(self):
        calls=[]
        def run(action,**kw):
            calls.append(action)
            if action=='new_tab': return {'success':True,'tab_id':3}
            if action=='get_readable': return {'success':True,'text':'Series'}
            if action=='execute_js' and 'querySelectorAll' in kw['script']: return {'success':True,'result':[{'id':'8','label':'UA'}]}
            if action=='execute_js': return {'success':True,'result':{'seasons':[{'n':1,'episodes':[1]}]}}
            return {'success':True}
        result=self.service(browser_runner=run).resolve('https://rezka.ag/cartoons/comedy/1890-catdog.html','8',True,season=1,episode=2)
        self.assertEqual(result['status'],'error')
        self.assertNotIn('click',calls)

    def test_unknown_voice_is_never_substituted(self):
        def run(action,**kw):
            if action=='new_tab': return {'success':True,'tab_id':3}
            if action=='get_readable': return {'success':True,'text':'Series'}
            if action=='execute_js' and 'querySelectorAll' in kw['script']: return {'success':True,'result':[{'id':'8','label':'UA'}]}
            return {'success':True,'result':{}}
        result=self.service(browser_runner=run).resolve(URL,'wrong',True)
        self.assertEqual(result['status'],'error')
        self.assertIn('not available',result['message'])

    def test_browser_flow_and_signed_source(self):
        calls=[]
        def run(action,**kw):
            calls.append((action,kw))
            if action=="new_tab": return {"success":True,"tab_id":42}
            if action=="get_readable": return {"success":True,"text":"Film details"}
            if action=="execute_js" and "querySelectorAll" in kw["script"]: return {"success":True,"result":[{"id":"8","label":"Ukrainian","lang":"uk"}]}
            if action=="click": return {"success":True}
            if action=="execute_js": return {"success":True,"result":"https://cdn.example.net/video?sig=temporary"}
            return {"success":True}
        s=self.service(browser_runner=run)
        d=s.discover(URL,use_browser=True); self.assertEqual(d["tab_id"],42)
        r=s.resolve(URL,"8",use_browser=True); self.assertEqual(r["status"],"ready"); self.assertEqual(r["url"],"https://cdn.example.net/video?sig=temporary")
        self.assertTrue(any(c[0]=="click" and 'data-translator_id="8"' in c[1]["selector"] for c in calls))
        self.assertFalse(any("sig=temporary" in str(c) for c in calls))
    def test_challenge_browser_does_not_click(self):
        calls=[]
        def run(action,**kw):
            calls.append(action)
            if action=="new_tab": return {"success":True,"tab_id":4}
            if action=="get_readable": return {"success":True,"text":"CAPTCHA verify you are human"}
            return {"success":True}
        d=self.service(browser_runner=run).discover(URL,use_browser=True)
        self.assertEqual(d["status"],"needs_verification"); self.assertNotIn("click",calls)
    def test_resolve_without_browser_never_decodes(self):
        r=self.service().resolve(URL,"7")
        self.assertEqual(r["status"],"needs_verification"); self.assertNotIn("url",r)

    def test_native_cli_payload_is_normalized(self):
        raw={'data':{'success':True,'page_url':URL,'text':'[{"id":"7","label":"Example"}]\n  tab_id: 3'}}
        normalized=VoiceService._payload(raw)
        self.assertEqual(normalized['tab_id'],3);self.assertEqual(normalized['result'][0]['id'],'7')
    def test_uk_flag_without_language_in_label(self):
        markup='<li class="b-translator__item" data-id="12345" data-translator_id="666" title="Так Треба Продакшн">Так Треба <img src="https://static.example/flags/ua.png" alt="Украинский"></li>'
        result=self.service(http_client=lambda *a,**k:(200,markup.encode())).discover(URL)
        self.assertEqual(result['status'],'ready');self.assertEqual(result['voices'][0]['language'],'uk');self.assertEqual(result['voices'][0]['id'],'666')
    def test_russian_verification_title_is_handed_to_user(self):
        result=self.service(http_client=lambda *a,**k:(200,'<title>Проверяем, что вы не бот!</title>'.encode())).discover(URL)
        self.assertEqual(result['status'],'needs_verification')

if __name__ == "__main__": unittest.main()
