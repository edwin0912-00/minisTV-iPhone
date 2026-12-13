import tempfile,unittest
from pathlib import Path
from types import SimpleNamespace
from app_core.tiny_library import LocalLibrary
class LocalLibraryTests(unittest.TestCase):
 def setUp(self):
  self.tmp=tempfile.TemporaryDirectory();root=Path(self.tmp.name);self.file=root/'a'/'retained.media';self.file.parent.mkdir();self.file.write_bytes(b'media')
  self.row={'id':'a','mode':'keep','position':42,'duration':100,'film':{'title':'Example','poster':''},'release':{},'progress':{'complete':True,'path':str(self.file)}}
  self.store=SimpleNamespace(list_sessions=lambda n:[self.row]);backend=SimpleNamespace(path=lambda sid:root/sid/'retained.media');self.sessions=SimpleNamespace(backend=backend,status=lambda sid:self.row if sid=='a' else None);self.lib=LocalLibrary(self.store,self.sessions)
 def tearDown(self):self.tmp.cleanup()
 def test_lists_only_completed_owned_files_with_resume(self):
  d=self.lib.dispatch('kino/media');self.assertEqual(d['total'],1);self.assertEqual(d['films'][0]['pos'],42);self.assertEqual(d['films'][0]['path'],'a')
  self.row['progress']['complete']=False;self.assertEqual(self.lib.dispatch('kino/media')['total'],0)
 def test_does_not_expose_external_paths_or_arbitrary_files(self):
  self.row['progress']['path']='/etc/passwd';self.assertEqual(self.lib.dispatch('kino/media')['total'],0)
  with self.assertRaises(ValueError):self.lib.resolve('../../etc/passwd')
 def test_query_uses_title_not_hidden_private_path(self):
  self.assertEqual(self.lib.dispatch('kino/media',{'q':'Example'})['total'],1);self.assertEqual(self.lib.dispatch('kino/media',{'q':'retained.media'})['total'],0)
if __name__=='__main__':unittest.main()
