from pathlib import Path
import unittest

ROOT = Path(__file__).resolve().parents[1]
TINY = ROOT / 'panel' / 'tiny'


class TinyOriginalUIPortTests(unittest.TestCase):
    """minisTV serves the current tinyTV pages (app/kino.html, phone.html, np.js) with a thin minisTV adaptation."""

    def setUp(self):
        self.kino = (TINY / 'kino.html').read_text()
        self.phone = (TINY / 'phone.html').read_text()
        self.np = (TINY / 'np.js').read_text()

    def test_original_screens_and_player_are_copied(self):
        for marker in ('async function findAll(q)', 'kino/episodes', 'kino/home', 'kino/progress', 'kino/stream', 'kino/voices', 'kino/torrents'):
            self.assertIn(marker, self.kino)
        for marker in ('id="now"', 'id="prevEp"', 'id="nextEp"', 'id="linkPill"', 'id="pad"', 'id="vol"'):
            self.assertIn(marker, self.phone)
        self.assertIn('MediaMetadata', self.np)

    def test_search_covers_catalogue_and_all_torrent_indexes(self):
        start = self.kino.index('async function findAll(q)')
        search = self.kino[start:start + 9000]
        for route in ("api('kino/search2'", "api('kino/search'", "api('kino/torrents/any'"):
            self.assertIn(route, search)

    def test_minis_adaptations_no_private_hosts(self):
        for page in (self.kino, self.phone):
            self.assertNotIn('@import', page)
            self.assertNotRegex(page, r'tail[0-9a-f]{5,}\.ts\.net')
            self.assertNotIn('Hisense TV', page)
        self.assertIn('#scrMac,#scrExt,#scrHomeServer,#scrAudio{display:none!important}', self.phone)
        self.assertIn('/api/onboarding', self.kino)
        self.assertIn('href="/setup"', self.phone)

    def test_no_silent_audio_lock_screen_hack(self):
        self.assertNotIn("createElement('audio')", self.np)


if __name__ == '__main__':
    unittest.main()
