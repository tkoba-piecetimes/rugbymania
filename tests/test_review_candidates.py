import sys
import unittest
from datetime import date
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'pipeline'))
import generate_articles as ga


def match(day, home, away, status='played', hs=10, as_=5):
    return dict(id=f'{day}-{home}-{away}', date=day, home=home, away=away, home_slug=home, away_slug=away,
                category='テストリーグ', status=status,
                home_score=hs if status == 'played' else None, away_score=as_ if status == 'played' else None)


def league(matches):
    teams = {t: dict(team=t, slug=t) for m in matches for t in (m['home'], m['away'])}
    entries = [dict(rank=i, team=t, slug=t, points=0, goal_diff='0') for i, t in enumerate(teams, 1)]
    return dict(code='test', matches=matches, teams=teams, standings={'総合': entries},
                meta=dict(league='テストリーグ', source='協会', source_url='https://example.test/'))


def slugs(lg, today):
    return [c['slug'] for c in ga.review_candidates(lg, today=today)]


class ReviewCandidates(unittest.TestCase):
    def test_latest_weekend_is_published_when_next_round_is_a_week_away(self):
        lg = league([match('2026-11-14', 'A', 'B'), match('2026-11-14', 'C', 'D'), match('2026-11-15', 'E', 'F'),
                     match('2026-11-21', 'A', 'C', status='scheduled')])
        self.assertEqual(slugs(lg, date(2026, 11, 16)), ['review-test-20261114'])

    def test_weekend_with_pending_match_is_held_back(self):
        lg = league([match('2026-11-14', 'A', 'B'), match('2026-11-15', 'C', 'D'),
                     match('2026-11-16', 'E', 'F', status='scheduled')])  # 最終日から2日以内に結果待ち
        self.assertEqual(slugs(lg, date(2026, 11, 17)), [])
        lg['matches'].append(match('2026-11-22', 'A', 'C', status='scheduled'))
        lg['matches'][2]['date'] = None  # 日付未定も同様
        self.assertEqual(slugs(lg, date(2026, 11, 17)), [])

    def test_two_match_weekend_is_published_only_when_recent(self):
        lg = league([match('2026-11-01', 'A', 'B'), match('2026-11-01', 'C', 'D'),
                     match('2026-11-22', 'E', 'F'), match('2026-11-22', 'A', 'C')])
        self.assertEqual(slugs(lg, date(2026, 12, 4)), ['review-test-20261122'])  # 11/1は21日より前

    def test_single_match_is_never_published(self):
        self.assertEqual(slugs(league([match('2026-11-22', 'A', 'B')]), date(2026, 11, 23)), [])

    def test_three_match_weekend_is_published_even_when_old(self):
        lg = league([match('2026-09-13', 'A', 'B'), match('2026-09-13', 'C', 'D'), match('2026-09-14', 'E', 'F')])
        self.assertEqual(slugs(lg, date(2026, 12, 4)), ['review-test-20260913'])

    def test_relegation_matches_are_not_candidates(self):
        import json, tempfile
        with tempfile.TemporaryDirectory() as folder:
            d = Path(folder) / 'test'
            d.mkdir()
            ms = [match('2026-12-13', 'A', 'B', status='scheduled'), match('2026-11-22', 'C', 'D'), match('2026-11-22', 'E', 'F')]
            ms[0]['stage'] = '入替戦'
            for name, value in (('matches', ms), ('standings', {}), ('teams', {}), ('meta', {})):
                (d / f'{name}.json').write_text(json.dumps(value), encoding='utf-8')
            from unittest.mock import patch
            with patch.object(ga, 'DATA_DIR', Path(folder)):
                self.assertEqual(len(ga.load_league('test')['matches']), 2)


if __name__ == '__main__':
    unittest.main()
