import re,unittest
from html.parser import HTMLParser
from pathlib import Path
ROOT=Path(__file__).resolve().parents[1]
class Page(HTMLParser):
 def __init__(self):super().__init__();self.ids=[];self.resources=[];self.pages=[]
 def handle_starttag(self,tag,attrs):
  a=dict(attrs)
  if 'id' in a:self.ids.append(a['id'])
  if tag=='script' and a.get('src'):self.resources.append(a['src'])
  if tag=='link' and a.get('href'):self.resources.append(a['href'])
  if a.get('data-page'):self.pages.append(a['data-page'])
class StaticUITests(unittest.TestCase):
 def page(self):
  p=Page();p.feed((ROOT/'panel/index.html').read_text());return p
 def test_ids_and_tabs_are_unique_and_wired(self):
  p=self.page();self.assertEqual(len(p.ids),len(set(p.ids)));self.assertTrue(set(p.pages)<=set(p.ids))
 def test_literal_javascript_targets_exist(self):
  p=self.page();js=(ROOT/'panel/app.js').read_text();targets=set(re.findall(r'''\$\(['"]#([A-Za-z0-9_-]+)['"]\)''',js));self.assertFalse(targets-set(p.ids))
 def test_local_resources_and_no_global_history_override(self):
  p=self.page();self.assertFalse(any('://' in x or x.startswith('//') for x in p.resources));css=(ROOT/'panel/style.css').read_text();self.assertNotIn('@import',css)
  js=(ROOT/'panel/app.js').read_text().strip();self.assertTrue(js.startswith('(()=>{'));self.assertTrue(js.endswith('})();'))
if __name__=='__main__':unittest.main()
