import json
import pathlib
import subprocess
import unittest

ROOT = pathlib.Path(__file__).resolve().parents[1]

class EpisodeSelectionTests(unittest.TestCase):
    def choose(self, files, **opts):
        script = "const s=require('./rolling/file_selection');const f="+json.dumps(files)+";console.log(JSON.stringify(s.choose(f,"+json.dumps(opts)+")))"
        out=subprocess.check_output(['node','-e',script],cwd=ROOT,text=True)
        return json.loads(out)

    def test_single_video_auto_selects_even_with_extras(self):
        r=self.choose([{'name':'poster.jpg','length':1},{'name':'movie.mp4','length':9},{'name':'subs.srt','length':2}])
        self.assertEqual(r['index'],1)

    def test_ambiguous_videos_require_selection_not_largest(self):
        r=self.choose([{'name':'CatDog.S01E01.mkv','length':1},{'name':'CatDog.S01E02.mkv','length':99}])
        self.assertEqual(r,{'error':'selection_required'})

    def test_episode_matching_filename_only_and_season(self):
        files=[{'name':'Season 2/CatDog.S02E03.mkv','length':3},{'name':'Season 1/CatDog.S01E03.mkv','length':20}]
        self.assertEqual(self.choose(files,season=2,episode=3)['index'],0)

    def test_explicit_file_index_overrides_episode_and_checks_video(self):
        files=[{'name':'one.mkv','length':1},{'name':'two.mkv','length':2}]
        self.assertEqual(self.choose(files,fileIndex=1,season=1,episode=1)['index'],1)
        self.assertEqual(self.choose([{'name':'subs.srt','length':1}],fileIndex=0),{'error':'invalid_file_index'})

    def test_unknown_episode_does_not_fall_back(self):
        self.assertEqual(self.choose([{'name':'CatDog.S01E01.mkv','length':1}],season=1,episode=2),{'error':'episode_not_found'})

    def node(self, expr):
        return json.loads(subprocess.check_output(['node','-e','console.log(JSON.stringify('+expr+'))'],cwd=ROOT,text=True))

    def test_folder_and_localized_episode_names(self):
        files=[{'name':'Сезон 1/Серія 05.mkv','length':5},{'name':'Сезон 1/Серія 06.mkv','length':5},{'name':'Show/Season 2/03.mkv','length':5}]
        self.assertEqual(self.choose(files,season=1,episode=5)['index'],0)
        self.assertEqual(self.choose(files,season=2,episode=3)['index'],2)
        eps=self.node("require('./rolling/file_selection').listEpisodes("+json.dumps(files)+")")
        self.assertEqual([(e['season'],e['episode']) for e in eps],[(1,5),(1,6),(2,3)])

    def test_dominant_film_with_sample_is_picked_but_packs_are_not(self):
        self.assertEqual(self.choose([{'name':'Film.2020.mkv','length':900},{'name':'sample.mkv','length':10}])['index'],0)

    def test_range_parser_regression_digits_not_literal_backslash_d(self):
        r=lambda h,n: self.node("require('./rolling/session_source').parseRange("+json.dumps(h)+","+str(n)+")")
        self.assertEqual(r('bytes=0-1023',5000),{'start':0,'end':1023})
        self.assertEqual(r('bytes=4000-',5000),{'start':4000,'end':4999})
        self.assertEqual(r('bytes=-100',5000),{'start':4900,'end':4999})
        self.assertEqual(r('bytes=10-999999',5000),{'start':10,'end':4999})
        self.assertIsNone(r('bytes=6000-',5000)); self.assertIsNone(r('bytes=\\\\d-',5000)); self.assertIsNone(r('bytes=-',5000))

if __name__=='__main__': unittest.main()
