# -*- coding: utf-8 -*-
"""取り込みの失敗が成功扱いにならないことの確認（通信しない）。"""
import json
import os
import sys
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "pipeline"))
import fetch_all
import fetch_univ_championship as univ
import season_sync


def tournament(home, score):
    return {"rounds": [{"knockout": [{"home": home, "home_score": score}]}]}


@mock.patch.dict(os.environ, {"GITHUB_ACTIONS": "", "GITHUB_STEP_SUMMARY": ""})
class Championship(unittest.TestCase):
    def test_lost_results_keep_previous_file(self):
        with TemporaryDirectory() as d:
            out = Path(d) / "u.json"
            before = json.dumps(tournament("A大学", 10))
            out.write_text(before, encoding="utf-8")
            with mock.patch.object(univ, "OUT", out), \
                    mock.patch.object(univ, "finished", lambda p: False), \
                    mock.patch.object(univ, "build", lambda now: tournament(None, None)):
                self.assertEqual(univ.main(), 1)
            self.assertEqual(out.read_text(encoding="utf-8"), before)


@mock.patch.dict(os.environ, {"GITHUB_ACTIONS": "", "GITHUB_STEP_SUMMARY": ""})
class Season(unittest.TestCase):
    def test_shrunk_result_keeps_previous_files(self):
        match = lambda i: {"id": str(i), "status": "scheduled"}
        with TemporaryDirectory() as d:
            target = Path(d) / "x"
            target.mkdir()
            before = json.dumps([match(i) for i in range(10)])
            (target / "matches.json").write_text(before, encoding="utf-8")
            new = {"x": {"matches": [match(0)], "standings": {}, "teams": {}, "label": "X", "source_url": "u"}}
            with mock.patch.object(season_sync, "DATA", Path(d)):
                with self.assertRaises(RuntimeError):
                    season_sync.sync(lambda year: new, [2026], 2026, "関東", "協会")
            self.assertEqual((target / "matches.json").read_text(encoding="utf-8"), before)

    def test_lost_scores_keep_previous_files(self):
        match = lambda i, score: {"id": str(i), "status": "scheduled", "home_score": score}
        with TemporaryDirectory() as d:
            target = Path(d) / "x"
            target.mkdir()
            before = json.dumps([match(i, 7) for i in range(10)])
            (target / "matches.json").write_text(before, encoding="utf-8")
            new = {"x": {"matches": [match(i, None) for i in range(10)], "standings": {}, "teams": {},
                         "label": "X", "source_url": "u"}}
            with mock.patch.object(season_sync, "DATA", Path(d)):
                with self.assertRaises(RuntimeError):
                    season_sync.sync(lambda year: new, [2026], 2026, "関東", "協会")
            self.assertEqual((target / "matches.json").read_text(encoding="utf-8"), before)


@mock.patch.dict(os.environ, {"GITHUB_ACTIONS": "", "GITHUB_STEP_SUMMARY": ""})
class All(unittest.TestCase):
    def test_one_failed_region_makes_exit_nonzero_after_championship(self):
        def down():
            raise OSError("down")
        with mock.patch.object(fetch_all.fetch_rugby, "main", down), \
                mock.patch.object(fetch_all.fetch_kansai, "main", lambda: None), \
                mock.patch.object(fetch_all.fetch_kyushu, "main", lambda: None), \
                mock.patch.object(fetch_all.fetch_univ_championship, "main", return_value=None) as champ:
            self.assertEqual(fetch_all.main(), 1)
        champ.assert_called_once()


if __name__ == "__main__":
    unittest.main()
