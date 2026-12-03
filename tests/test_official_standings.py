import sys
import unittest
from pathlib import Path
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'pipeline'))
import fetch_rugby
from common import build_teams, compute_standings, is_relegation, league_matches
from official_standings import apply_official, parse_kansai_standings, parse_kanto_sheet
from team_slugs import slug_for


def fixture(name):
    return (ROOT / 'tests' / 'fixtures' / name).read_text(encoding='utf8')


def game(date, home, hs, away, as_, stage='リーグ戦'):
    return dict(id=f'{date}-{home}-{away}', date=date, home=home, away=away, status='played',
                home_score=hs, away_score=as_, stage=stage)


# 星取表の固定断片と同じ3試合
MATCHES = [game('2026-09-13', '東海大', 33, '東洋大', 36), game('2026-09-20', '東海大', 62, '法政大', 29),
           game('2026-09-27', '東洋大', 43, '法政大', 12)]


def standings_for(matches):
    return compute_standings(matches, slug_for), build_teams(matches, slug_for)


class OfficialStandings(unittest.TestCase):
    def test_kanto_sheet_is_parsed(self):
        sheet = parse_kanto_sheet(fixture('kanto-sheet-min.html'))
        self.assertEqual(sheet['played'], 3)
        self.assertEqual([(r['team'], r['points'], r['rank']) for r in sheet['rows']],
                         [('東海大', 8, 2), ('東洋大', 11, 1), ('法政大', 0, 3)])

    def test_kansai_standings_are_parsed(self):
        tables = parse_kansai_standings(fixture('kansai-standings-min.html'))
        self.assertEqual(list(tables), ['a'])
        self.assertEqual(tables['a']['played'], 3)
        self.assertEqual(tables['a']['rows'][0], dict(team='天理大学', rank=1, games=2, wins=2, draws=0, losses=0, points=9))

    def test_official_rank_and_points_replace_computed(self):
        computed, teams = standings_for(MATCHES)
        self.assertEqual(computed['総合'][0]['team'], '東洋大')
        sheet = parse_kanto_sheet(fixture('kanto-sheet-min.html'))
        sheet['rows'][0]['points'], sheet['rows'][1]['points'] = 40, 5  # 公式は別の勝点
        result, info = apply_official(computed, sheet, slug_for, 3, teams)
        self.assertEqual([(e['rank'], e['team'], e['points']) for e in result['総合']],
                         [(1, '東洋大', 5), (2, '東海大', 40), (3, '法政大', 0)])
        self.assertEqual(result['総合'][0]['games'], 2)  # 試合数は試合結果の集計

    def test_falls_back_when_official_does_not_match(self):
        computed, teams = standings_for(MATCHES)
        sheet = parse_kanto_sheet(fixture('kanto-sheet-min.html'))
        self.assertIsNone(apply_official(computed, None, slug_for, 3, teams))
        short = dict(sheet, rows=sheet['rows'][:2])
        self.assertIsNone(apply_official(computed, short, slug_for, 3, teams))  # 校数が違う
        renamed = dict(sheet, rows=[dict(sheet['rows'][0], team='別大')] + sheet['rows'][1:])
        self.assertIsNone(apply_official(computed, renamed, slug_for, 3, teams))  # 校名が対応しない
        blank = dict(sheet, rows=[dict(sheet['rows'][0], rank=None)] + sheet['rows'][1:])
        self.assertIsNone(apply_official(computed, blank, slug_for, 3, teams))

    def test_official_is_kept_when_it_lags_or_leads_the_results(self):
        computed, teams = standings_for(MATCHES)
        sheet = parse_kanto_sheet(fixture('kanto-sheet-min.html'))
        same = apply_official(computed, sheet, slug_for, 3, teams)[1]  # 一致
        self.assertEqual((same['standings_official_played'], same['standings_result_played']), (3, 3))
        late, info = apply_official(computed, sheet, slug_for, 4, teams)  # 公式の更新待ち
        self.assertEqual((info['standings_official_played'], info['standings_result_played']), (3, 4))
        self.assertEqual(late['総合'][0]['team'], '東洋大')
        ahead, info = apply_official(computed, sheet, slug_for, 2, teams)  # 結果の取り込み待ち
        self.assertEqual((info['standings_official_played'], info['standings_result_played']), (3, 2))
        self.assertEqual(ahead['総合'][0]['rank'], 1)

    def test_fetch_failure_keeps_computed_standings(self):
        computed, teams = standings_for(MATCHES)
        html = '<a href="/univ/sheet/2903/">星取表</a>'
        with patch.object(fetch_rugby, 'fetch', side_effect=OSError('down')):
            self.assertIsNone(fetch_rugby.official_standings(html, MATCHES, computed, teams))
        self.assertIsNone(fetch_rugby.official_standings('<p>星取表なし</p>', MATCHES, computed, teams))
        with patch.object(fetch_rugby, 'fetch', return_value=fixture('kanto-sheet-min.html')):
            standings, url, info = fetch_rugby.official_standings(html, MATCHES, computed, teams)
        self.assertEqual(url, 'https://www.rugby.or.jp/univ/sheet/2903/')
        self.assertEqual(standings['総合'][0]['team'], '東洋大')

    def test_relegation_matches_are_not_counted(self):
        relegation = game('2026-12-13', '東海大', 10, '龍谷大', 0, stage='入替戦')
        matches = MATCHES + [relegation]
        self.assertTrue(is_relegation(relegation))
        self.assertEqual(len(league_matches(matches)), 3)
        self.assertEqual(sum(e['games'] for e in compute_standings(matches, slug_for)['総合']), 6)
        self.assertNotIn('龍谷大', build_teams(matches, slug_for))


class KantoRelegation(unittest.TestCase):
    def test_relegation_page_keeps_resolved_matches_only(self):
        ms = fetch_rugby.parse_relegation(fixture('kanto-relegation-min.html'), '関東大学リーグ戦1部', 2026, 'https://example.test/')
        self.assertEqual(len(ms), 1)  # 対戦校が未確定の枠は取り込まない
        m = ms[0]
        self.assertEqual((m['home'], m['away'], m['home_slug'], m['away_slug']), ('法政大', '山梨学院大', 'hosei', 'yamanashi-gakuin'))
        self.assertEqual((m['home_tag'], m['away_tag'], m['stage'], m['date']), ('1部7位', '2部2位', '入替戦', '2026-12-13'))
        self.assertTrue(is_relegation(m))
        self.assertEqual(m['id'], '2026-12-13-hosei-vs-yamanashi-gakuin')

    def test_relegation_is_left_out_of_standings_and_teams(self):
        ms = fetch_rugby.parse_relegation(fixture('kanto-relegation-min.html'), '関東大学リーグ戦1部', 2026, 'u')
        self.assertEqual(compute_standings(MATCHES + ms, slug_for), compute_standings(MATCHES, slug_for))
        self.assertEqual(build_teams(MATCHES + ms, slug_for).keys(), build_teams(MATCHES, slug_for).keys())


if __name__ == '__main__':
    unittest.main()
