import tempfile, unittest
from pathlib import Path
from app_core.phone_player import segment_path, rewrite_playlist

class PhonePlayerTests(unittest.TestCase):
 def test_playlist_rewrites_exact_segment_names(self):
  self.assertEqual(rewrite_playlist('#EXTM3U\nseg000001.ts\n','abc-1'),'#EXTM3U\n/api/sessions/abc-1/phone/seg000001.ts\n')
 def test_playlist_rejects_external_or_traversal_reference(self):
  for ref in ('../secret.ts','https://invalid/video.ts','sub/seg000001.ts'):
   with self.assertRaises(ValueError):rewrite_playlist('#EXTM3U\n'+ref,'abc')
 def test_segment_resolution_is_explicitly_scoped(self):
  with tempfile.TemporaryDirectory() as d:
   p=Path(d)/'seg000123.ts';p.write_bytes(b'ts')
   self.assertEqual(segment_path(d,'seg000123.ts').read_bytes(),b'ts')
   for name in ('../secret.ts','seg000124.ts','segx.ts'):
    with self.assertRaises((ValueError,FileNotFoundError)):segment_path(d,name)
if __name__=='__main__':unittest.main()
