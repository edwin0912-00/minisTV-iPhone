import json, tempfile, threading, time, unittest
from pathlib import Path
from app_core.search import SearchService
from app_core.search_titles import normalize, resolve_title, seed_catalog, learn_catalog

class TitleResolutionTests(unittest.TestCase):
    def test_localized_seed_titles_resolve(self):
        catalog = seed_catalog()
        for query in ('всі ненавидять кріса', 'Усі ненавидять Кріса', 'Все ненавидят Криса'):
            r = resolve_title(query, catalog)
            self.assertEqual(r['correction']['effective'], 'Everybody Hates Chris')
            self.assertEqual(r['correction']['reason'], 'localized_title')
            self.assertEqual(r['correction']['confidence'], 1.0)

    def test_high_confidence_typo(self):
        r = resolve_title('everybody jates chris', seed_catalog())
        self.assertEqual(r['correction']['effective'], 'Everybody Hates Chris')
        self.assertEqual(r['correction']['reason'], 'high_confidence_typo')
        self.assertGreaterEqual(r['correction']['confidence'], .78)

    def test_punctuation_unicode_and_transliteration(self):
        self.assertEqual(normalize("  КІТ—ПЕС! "), 'kit pes')
        self.assertEqual(resolve_title('Slavni khloptsi', seed_catalog())['correction']['effective'], 'Goodfellas')

    def test_authoritative_original_prevents_correction(self):
        r = resolve_title('everybody jates chris', seed_catalog(), authoritative=True)
        self.assertEqual(r['correction']['effective'], 'everybody jates chris')
        self.assertIsNone(r['correction']['reason'])

    def test_ambiguous_candidates_are_suggestions_not_corrections(self):
        catalog = {'Alpha Beta': ['Alpha Beta'], 'Alpha Zeta': ['Alpha Zeta']}
        r = resolve_title('Alpha Xeta', catalog)
        self.assertEqual(r['correction']['effective'], 'Alpha Xeta')
        self.assertTrue(r['suggestions'])

    def test_unrelated_query_unchanged(self):
        r = resolve_title('completely unrelated subject', seed_catalog())
        self.assertEqual(r['correction']['effective'], 'completely unrelated subject')
        self.assertFalse(r['suggestions'])

    def test_learn_successful_result_aliases(self):
        catalog = seed_catalog()
        learn_catalog(catalog, 'локальна назва', [{'original':'Canonical Film', 'name':'Display Film', 'title':'Release Film'}])
        self.assertEqual(resolve_title('локальна назва', catalog)['correction']['effective'], 'Canonical Film')
        self.assertEqual(resolve_title('Display Film', catalog)['correction']['effective'], 'Canonical Film')

    def test_service_passes_corrected_title_and_persists_catalog_privately(self):
        tmp = tempfile.TemporaryDirectory(); calls=[]; gate=threading.Event(); gate.set()
        class Proc:
            returncode=0; stderr=''
            stdout=json.dumps({'items':[{'title':'Everybody Hates Chris S01','original':'Everybody Hates Chris','name':'Chris','tracker':'jacred'}], 'errors':{}})
        def runner(args, timeout): calls.append(args); return Proc()
        svc=SearchService(tmp.name, '/fake/tsearch.py', _runner=runner)
        try:
            job=svc.submit({'query':'всі ненавидять кріса'})
            self.assertEqual(job['query'], 'всі ненавидять кріса')
            self.assertEqual(job['original_query'], 'всі ненавидять кріса')
            self.assertEqual(job['effective_query'], 'Everybody Hates Chris')
            self.assertEqual(job['display_query'], 'Everybody Hates Chris')
            self.assertEqual(job['corrected_query'], 'Everybody Hates Chris')
            self.assertEqual(job['correction_reason'], 'localized_title')
            for _ in range(100):
                result=svc.get(job['id'])
                if result['state'] in ('done','error'): break
                time.sleep(.01)
            self.assertEqual(result['state'], 'done')
            self.assertEqual(calls[0][2], 'Everybody Hates Chris')
            p=Path(tmp.name)/'tinysearch-titles.json'
            self.assertTrue(p.exists()); self.assertEqual(p.stat().st_mode & 0o777, 0o600)
        finally:
            svc.close(); tmp.cleanup()

if __name__ == '__main__': unittest.main()
