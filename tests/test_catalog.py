import unittest
from app_core.catalog import Catalog

class CatalogTests(unittest.TestCase):
    def test_parses_actual_inline_results(self):
        body='''<div class="b-content__inline_item"><div class="b-content__inline_item-cover"><a href="https://rezka.ag/films/12-example.html"><img src="https://rezka.ag/poster.jpg"></a></div><div class="b-content__inline_item__title"><a>Example Film</a></div><div class="misc">2024</div></div>'''
        c=Catalog(opener=lambda req,timeout:body)
        rows=c.search('Example')
        self.assertEqual(len(rows),1); self.assertEqual(rows[0]['title'],'Example Film'); self.assertEqual(rows[0]['type'],'film'); self.assertEqual(rows[0]['poster'],'https://rezka.ag/poster.jpg')
    def test_does_not_return_empty_fake_results_for_provider_failure(self):
        r=Catalog(opener=lambda *a: (_ for _ in ()).throw(RuntimeError())).search('Title')
        self.assertEqual(r['status'],'unavailable'); self.assertEqual(r['error'],'catalog_unavailable')
    def test_empty_query_has_no_network_request(self):
        self.assertEqual(Catalog(opener=lambda *a: self.fail('network called')).search(' '),[])


    def test_gzip_multiple_cards_and_void_elements(self):
        import gzip
        body='''<div class="b-content__inline_items"><div class="b-content__inline_item" data-url="https://rezka.ag/films/1-one-2020.html"><img src="p1"><div class="b-content__inline_item-link"><a>One</a><div>2020</div></div></div><div class="b-content__inline_item" data-url="https://rezka.ag/cartoons/2-two-2021.html"><img src="p2"><div class="b-content__inline_item-link"><a>Two</a><div>2021</div></div></div></div>'''
        rows=Catalog(opener=lambda req,timeout:gzip.compress(body.encode())).search('query')
        self.assertEqual([x['title'] for x in rows],['One','Two']);self.assertEqual(rows[1]['type'],'series')

if __name__=='__main__': unittest.main()
