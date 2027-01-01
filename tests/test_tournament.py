import json
import os
import sys
import unittest
from datetime import datetime
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "pipeline"))
import fetch_univ_championship
import tournament

JST = tournament.JST


def match(no, home, away, date="2026-12-01", time="11:00", hs=None, as_=None, **kw):
    m = {"no": no, "stage": None, "group": None, "date": date, "time": time, "venue": "会場",
         "home": home, "home_label": None, "away": away, "away_label": None,
         "home_score": hs, "away_score": as_, "extra_time": False, "pk": None}
    m.update(kw)
    return m


def sample():
    return {
        "id": "x-2026", "name": "全国大会", "nickname": "全国", "full_name": "第1回 全国大会", "edition": "第1回",
        "year": 2026, "sport": "Soccer", "as_of": "2026-12-04T02:21:48+09:00",
        "sources": [{"label": "公式", "url": "https://example.com/"}],
        "rounds": [
            {"id": "r1", "name": "1回戦", "note": "", "groups": [], "knockout": [
                match(1, "A大学", "B大学", hs=3, as_=3, pk=[5, 4], extra_time=True),
                match(2, "C大学", "D大学", hs=1, as_=0, extra_time=True),
                match(3, "E大学", "F大学", date=None, time=None)]},
            {"id": "r2", "name": "決勝ラウンド", "note": "", "knockout": [
                match(9, None, None, date="2026-12-19", time="12:00", home_label="No.7の勝者", away_label="No.8の勝者")],
             "groups": [{"id": "g", "name": "Aグループ", "matches": [
                 match(5, "A大学", "C大学", date="2026-12-02", hs=2, as_=1, group="Aグループ", stage="第1節"),
                 match(6, "B大学", "D大学", date="2026-12-03", time="11:00", group="Aグループ", stage="第1節")],
                 "standings": [{"rank": 1, "team": "A大学", "points": 3, "played": 1, "won": 1, "drawn": 0,
                                "lost": 0, "gf": 2, "ga": 1, "gd": 1}]}]},
        ],
        "entrants": [{"team": "A大学", "region": "関東", "slot": "第1代表", "qualification": "関東地区第1代表", "start_round": "決勝ラウンド"},
                     {"team": "B大学", "region": "関西", "slot": "第1代表", "qualification": "関西地区第1代表", "start_round": "1回戦"}],
        "byes": [{"team": "A大学", "skips": "1回戦", "starts": "決勝ラウンド"}],
    }


class Status(unittest.TestCase):
    def test_status(self):
        m = match(1, "A", "B", date="2026-12-01", time="11:00")
        self.assertEqual(tournament.status(m, datetime(2026, 12, 1, 10, 0, tzinfo=JST)), "upcoming")
        self.assertEqual(tournament.status(m, datetime(2026, 12, 1, 13, 59, tzinfo=JST)), "upcoming")
        self.assertEqual(tournament.status(m, datetime(2026, 12, 1, 14, 1, tzinfo=JST)), "pending")
        self.assertEqual(tournament.status(match(1, "A", "B", hs=0, as_=0), datetime(2027, 1, 1, tzinfo=JST)), "finished")
        self.assertEqual(tournament.status(match(1, "A", "B", date=None, time=None), datetime(2026, 12, 1, tzinfo=JST)), "tbd")

    def test_utc_clock_is_converted_to_jst(self):
        from datetime import timezone
        m = match(1, "A", "B", date="2026-12-04", time="11:00")   # 日本時間 11:00 開始
        utc = timezone.utc
        self.assertEqual(tournament.status(m, datetime(2026, 12, 4, 1, 0, tzinfo=utc)), "upcoming")    # 日本時間 10:00
        self.assertEqual(tournament.status(m, datetime(2026, 12, 4, 4, 30, tzinfo=utc)), "upcoming")   # 13:30 は試合後の3時間以内
        self.assertEqual(tournament.status(m, datetime(2026, 12, 4, 5, 30, tzinfo=utc)), "pending")    # 14:30
        late = match(1, "A", "B", date="2026-12-04", time="14:00")
        self.assertEqual(tournament.status(late, datetime(2026, 12, 3, 16, 0, tzinfo=utc)), "upcoming")  # 日本時間 12/4 01:00
        html = tournament.next_html(sample(), datetime(2026, 12, 3, 5, 0, tzinfo=utc), None)  # 日本時間 12/3 14:00
        self.assertNotIn("<td>2 - 1", html)

    def test_pending_match_leaves_next_list(self):
        data = sample()
        now = datetime(2026, 12, 3, 20, 0, tzinfo=JST)   # No.6（12/3 11:00）は3時間を過ぎている
        html = tournament.next_html(data, now, None)
        self.assertNotIn("12月3日", html)

    def test_time_unknown_waits_until_end_of_day(self):
        m = match(1, "A", "B", date="2026-12-01", time=None)
        self.assertEqual(tournament.status(m, datetime(2026, 12, 1, 22, tzinfo=JST)), "upcoming")
        self.assertEqual(tournament.status(m, datetime(2026, 12, 2, 3, tzinfo=JST)), "pending")

    def test_score_text(self):
        self.assertEqual(tournament.score_text(match(1, "A", "B", hs=1, as_=2)), "1 - 2")
        self.assertEqual(tournament.score_text(match(1, "A", "B", hs=1, as_=0, extra_time=True)), "1 - 0（延長）")
        self.assertEqual(tournament.score_text(match(1, "A", "B", hs=3, as_=3, pk=[5, 4], extra_time=True)), "3 - 3（PK 5-4）")
        self.assertEqual(tournament.score_text(match(1, "A", "B")), "")


class Render(unittest.TestCase):
    now = datetime(2026, 12, 3, 20, 0, tzinfo=JST)

    def test_sections(self):
        html = tournament.render_sections(sample(), self.now, team_link=lambda n: "../t/" if n == "A大学" else None)
        self.assertIn("3 - 3（PK 5-4）", html)
        self.assertIn("1 - 0（延長）", html)
        self.assertIn("日程未定", html)                      # 日程未定の試合
        self.assertIn('<span class="note">未定</span></td>', html)  # 時間未定
        self.assertIn("結果反映待ち", html)                   # 12/3 11:00 の試合は結果が無い
        self.assertIn("No.7の勝者", html)                    # 未確定の枠はラベルで出す
        self.assertIn("1回戦を免除され、決勝ラウンドから出場: A大学", html)
        self.assertIn('<a href="../t/">A大学</a>', html)
        self.assertIn("決勝ラウンド Aグループ 順位", html)

    def test_next_label_has_round_name_only_when_multiple_rounds(self):
        data = sample()
        html = tournament.next_html(data, datetime(2026, 12, 2, 12, 0, tzinfo=JST), None)
        self.assertIn("決勝ラウンド Aグループ 第1節", html)
        self.assertIn("1回戦", html)
        data["rounds"] = data["rounds"][1:]
        html = tournament.next_html(data, datetime(2026, 12, 2, 12, 0, tzinfo=JST), None)
        self.assertIn("Aグループ 第1節", html)
        self.assertNotIn("決勝ラウンド Aグループ", html)

    def test_jsonld_names_include_round(self):
        body = json.loads(tournament.jsonld(sample(), "https://s.jp/", "https://s.jp/x/").split(">", 1)[1].rsplit("<", 1)[0])
        names = [e["name"] for e in body["subEvent"]]
        self.assertIn("全国2026 決勝ラウンド Aグループ 第1節 A大学 vs C大学", names)
        self.assertIn("全国2026 1回戦 A大学 vs B大学", names)

    def test_display_order_and_standings_next_to_round(self):
        data = sample()
        data["display_order"] = ["r2", "r1"]
        html = tournament.results_html(data, self.now, None)
        self.assertLess(html.index("<h3>決勝ラウンド</h3>"), html.index("<h3>1回戦</h3>"))
        self.assertLess(html.index("決勝ラウンド Aグループ 順位"), html.index("<h3>1回戦</h3>"))
        del data["display_order"]
        html = tournament.results_html(data, self.now, None)
        self.assertLess(html.index("<h3>1回戦</h3>"), html.index("<h3>決勝ラウンド</h3>"))

    def test_next_matches_exclude_finished(self):
        html = tournament.next_html(sample(), datetime(2026, 12, 2, 12, 0, tzinfo=JST), None)
        self.assertIn("B大学", html)
        self.assertNotIn("3 - 3", html)

    def test_overrides_only_fill_unresolved_slots(self):
        data = sample()
        data["rounds"][1]["knockout"][0].update(home="X大学", home_label=None)
        tournament.apply_overrides(data, {"matches": {"9": {"home": "Y大学", "away": "Z大学", "source": "https://example.com/p"}}})
        m = data["rounds"][1]["knockout"][0]
        self.assertEqual((m["home"], m["away"]), ("X大学", "Z大学"))

    def test_jsonld(self):
        ld = tournament.jsonld(sample(), "https://s.jp/", "https://s.jp/x-2026/")
        body = json.loads(ld[len('<script type="application/ld+json">'):-len("</script>")])
        self.assertEqual(body["@type"], "SportsEvent")
        self.assertEqual(body["startDate"], "2026-12-01")
        self.assertTrue(all("homeTeam" in e for e in body["subEvent"]))

    def test_load_requires_as_of_and_sources(self):
        with TemporaryDirectory() as d:
            p = Path(d) / "t.json"
            data = sample()
            del data["as_of"]
            p.write_text(json.dumps(data, ensure_ascii=False), encoding="utf-8")
            with self.assertRaises(ValueError):
                tournament.load(p)
            self.assertIsNone(tournament.load(Path(d) / "none.json"))



OUTLINE = """
■出場チーム
出場所属リーグ・グループ
出場チーム数
関東大学対抗戦Aグループ
3
関東大学リーグ戦1部
3
東海大学（22大会連続24回目）
東洋大学（3大会連続4回目）
前回大会優勝チーム所属リーグ・グループ（関東大学対抗戦Aグループ）
1
関西大学Aリーグ
3
同志社大学（4大会ぶり55回目）
九州学生ラグビーリーグ
1
福岡工業大学（5大会連続32回目）
①関東ラグビーフットボール協会管轄地区 9チーム
"""

SCHEDULE = """
■日程・会場・キックオフ時間
開催日
KO時間
試合会場
1回戦
2026年11月22日（日）
13:00
新日本ガス球技メドウ
岐阜
2回戦
2026年11月29日（日）
13:00
久留米総合スポーツセンター陸上競技場
福岡
3回戦
2026年12月13日（日）
第1試合 11:30
第2試合 14:00
ホンダヒート・グリーンスタジアム
栃木
第1試合 11:30
第2試合 14:00
東大阪市花園ラグビー場
大阪
準々決勝
2026年12月19日（土）
第1試合 11:30
第2試合 14:05
熊谷ラグビー場
埼玉
準決勝
2027年1月2日（土）
第1試合 12:22
MUFGスタジアム（国立競技場）
東京
決勝
2027年1月10日（日）
13:16
MUFGスタジアム（国立競技場）
東京
※放送・配信予定は決定次第発表いたします。
"""


def card(d, start, rnd, home, hs, as_, away, venue, mid="1"):
    return (f'<li><div class="game-card"><a href="/match/{mid}"><div class="dates"><div class="date">{d}</div>'
            f'<div class="start">{start}</div></div><div class="headline">{rnd}</div><div class="game">'
            f'<div class="team home"><span class="name">{home}</span></div>'
            f'<div class="scoreboard"><div class="score">{hs}</div><div class="vs"></div><div class="score">{as_}</div></div>'
            f'<div class="team away"><span class="name">{away}</span></div></div>'
            f'<div class="stadium">{venue}</div></a></div></li>')


class UnivChampionshipParser(unittest.TestCase):
    def lines(self, text):
        return [x.strip() for x in text.strip().split("\n") if x.strip()]

    def test_schedule_slots(self):
        slots = fetch_univ_championship.parse_outline_schedule(self.lines(SCHEDULE) + [])
        self.assertEqual(len(slots), 1 + 1 + 4 + 2 + 1 + 1)
        r3 = [s for s in slots if s["round"] == "3回戦"]
        self.assertEqual([(s["time"], s["venue"]) for s in r3], [
            ("11:30", "ホンダヒート・グリーンスタジアム（栃木県）"), ("14:00", "ホンダヒート・グリーンスタジアム（栃木県）"),
            ("11:30", "東大阪市花園ラグビー場（大阪府）"), ("14:00", "東大阪市花園ラグビー場（大阪府）")])
        self.assertEqual(slots[-1]["venue"], "MUFGスタジアム（国立競技場・東京都）")
        self.assertEqual(slots[-1]["date"], "2027-01-10")

    def test_schedule_missing_round_raises(self):
        broken = SCHEDULE.replace("決勝\n2027年1月10日（日）\n13:16\nMUFGスタジアム（国立競技場）\n東京\n", "")
        with self.assertRaises(ValueError):
            fetch_univ_championship.parse_outline_schedule(self.lines(broken))

    def test_entrants_group_extra_slots_by_league(self):
        got = fetch_univ_championship.parse_outline_entrants(self.lines(OUTLINE))
        self.assertEqual(got["関東大学リーグ戦1部"], ["東海大学", "東洋大学"])
        self.assertEqual(got["関西大学Aリーグ"], ["同志社大学"])
        self.assertEqual(got["関東大学対抗戦Aグループ"], [])   # 前回優勝校の追加枠は対抗戦Aに数える・校名は未発表
        self.assertEqual(got["九州学生ラグビーリーグ"], ["福岡工業大学"])

    def test_match_cards(self):
        html = ("<ul>" + card("11.22", "13:00", "1回戦", "A大学", "76", "0", "B大学", "岐阜（岐阜県）", "31335")
                + card("12.13", "11:30", "3回戦", "C大学", "", "", "D大学", "花園（大阪府）", "31339") + "</ul>")
        ms = fetch_univ_championship.parse_tournament_matches(html)
        self.assertEqual((ms[0]["month"], ms[0]["day"], ms[0]["home_score"], ms[0]["away_score"]), (11, 22, 76, 0))
        self.assertIsNone(ms[1]["home_score"])
        self.assertEqual(ms[1]["id"], "31339")

    def test_year_of_january_is_next_year(self):
        self.assertEqual(fetch_univ_championship._year_for(1, 2026), 2027)
        self.assertEqual(fetch_univ_championship._year_for(12, 2026), 2026)

    def build(self, cards):
        return fetch_univ_championship.build(datetime(2026, 12, 4, 12, 0, tzinfo=JST), "</header>2026.11.22 ~ 2027.01.10\n" + "".join(cards),
                                             "</header>" + OUTLINE + SCHEDULE)

    def test_build_pending_and_decided_slots(self):
        data = self.build([card("11.22", "13:00", "1回戦", "A大学", "76", "0", "B大学", "新日本ガス球技メドウ（岐阜県）"),
                           card("12.13", "11:30", "3回戦", "同志社大学", "", "", "A大学", "東大阪市花園ラグビー場（大阪府）")])
        r3 = data["rounds"][2]["knockout"]
        decided = [m for m in r3 if m["home"]]
        self.assertEqual(len(r3), 4)
        self.assertEqual(len(decided), 1)
        self.assertIn("花園", decided[0]["venue"])                        # 日時と会場で枠に対応
        self.assertEqual([m["home_label"] for m in r3 if not m["home"]], ["未定"] * 3)   # 校名を推測しない
        self.assertEqual(data["rounds"][4]["knockout"][0]["home_label"], "準々決勝の勝者")
        first = data["rounds"][0]["knockout"][0]
        self.assertEqual((first["date"], first["home_score"]), ("2026-11-22", 76))
        taiko = [e for e in data["entrants"] if e["slot"] == "関東大学対抗戦Aグループ"]
        self.assertEqual(len(taiko), 5)
        self.assertTrue(all(e["team"] is None and "12月6日" in e["pending"] for e in taiko))
        self.assertEqual(next(e for e in data["entrants"] if e["team"] == "同志社大学")["start_round"], "3回戦")

    def test_official_match_outside_outline_is_added_with_warning(self):
        data = self.build([card("12.14", "10:00", "3回戦", "X大学", "", "", "Y大学", "どこか（東京都）")])
        self.assertEqual(len(data["rounds"][2]["knockout"]), 5)
        self.assertTrue(data["warnings"])

    def count(self, data):
        return sum(len(r["knockout"]) for r in data["rounds"])

    def test_time_shift_same_venue_keeps_match_count(self):
        data = self.build([card("1.2", "12:27", "準決勝", "A大学", "", "", "B大学", "MUFGスタジアム（国立競技場）（東京都）")])
        self.assertEqual(self.count(data), 10)
        self.assertEqual(data["warnings"], [])
        sf = data["rounds"][4]["knockout"] if data["rounds"][4]["name"] == "準決勝" else next(r for r in data["rounds"] if r["name"] == "準決勝")["knockout"]
        self.assertEqual([(m["home"], m["time"]) for m in sf], [("A大学", "12:27")])

    def test_time_shift_picks_slot_by_venue_on_same_day(self):
        data = self.build([card("12.13", "14:05", "3回戦", "A大学", "", "", "B大学", "東大阪市花園ラグビー場（大阪府）")])
        self.assertEqual(self.count(data), 10)
        self.assertEqual(data["warnings"], [])
        r3 = next(r for r in data["rounds"] if r["name"] == "3回戦")["knockout"]
        decided = [m for m in r3 if m["home"]]
        self.assertEqual(len(decided), 1)
        self.assertIn("花園", decided[0]["venue"])
        self.assertEqual(decided[0]["time"], "14:05")
        # 花園の早い時刻の枠（11:30）に当たり、14:00 の枠は空きのまま
        self.assertEqual(sorted(m["time"] for m in r3 if not m["home"] and "花園" in m["venue"]), ["14:00"])

    def test_time_shift_single_free_slot_of_day_ignores_venue(self):
        data = self.build([card("1.2", "12:30", "準決勝", "A大学", "", "", "B大学", "別の競技場（東京都）")])
        self.assertEqual(self.count(data), 10)
        self.assertEqual(data["warnings"], [])

    def test_pending_slots_render_without_names(self):
        data = self.build([])
        html = tournament.entrants_html(data, None)
        self.assertIn("未定（12月6日の対抗戦A最終日の結果で、1〜5位が決まる）", html)
        self.assertIn("14校中", tournament.overview_html(data))

    def test_same_pending_slots_become_one_row_with_link(self):
        data = self.build([])
        html = tournament.entrants_html(data, None, link_base="../")
        self.assertEqual(html.count("5枠・未定"), 1)
        self.assertEqual(html.count("12月6日の対抗戦A最終日"), 1)
        self.assertIn('<a href="../kanto-taiko-a/standings/index.html">対抗戦Aの順位表</a>', html)
        held = tournament.entrants_html(data, None, link_base="../", skip_paths={"/kanto-taiko-a/standings/"})
        self.assertNotIn("対抗戦Aの順位表", held)

    def test_single_pending_slot_has_no_count(self):
        data = {"entrants": [{"team": None, "region": "九州", "slot": "九州学生ラグビーリーグ", "pending": "x", "start_round": None}]}
        self.assertNotIn("枠・未定", tournament.entrants_html(data, None))

    def test_pending_link_is_not_a_holdout_page(self):
        import json as _j
        held = _j.loads((ROOT / "pipeline" / "holdout.json").read_text(encoding="utf-8"))["paths"]
        for link in fetch_univ_championship.PENDING_LINKS.values():
            self.assertNotIn("/" + link["path"].replace("index.html", ""), held)


# テストの中の失敗を、Actions の注意や要約に出さない
@mock.patch.dict(os.environ, {"GITHUB_ACTIONS": "", "GITHUB_STEP_SUMMARY": ""})
class FetchFailure(unittest.TestCase):
    def test_failure_keeps_previous_file(self):
        with TemporaryDirectory() as d:
            out = Path(d) / "university-championship-2026.json"
            out.write_text('{"keep": true, "rounds": []}', encoding="utf-8")
            orig_out, orig_build = fetch_univ_championship.OUT, fetch_univ_championship.build
            fetch_univ_championship.OUT = out
            fetch_univ_championship.build = lambda now: (_ for _ in ()).throw(OSError("接続できません"))
            try:
                fetch_univ_championship.main()
            finally:
                fetch_univ_championship.OUT, fetch_univ_championship.build = orig_out, orig_build
            self.assertEqual(json.loads(out.read_text(encoding="utf-8"))["keep"], True)

    def test_format_change_keeps_previous_file(self):
        with TemporaryDirectory() as d:
            out = Path(d) / "u.json"
            out.write_text('{"keep": true, "rounds": []}', encoding="utf-8")
            orig_out, orig_fetch = fetch_univ_championship.OUT, fetch_univ_championship.fetch
            fetch_univ_championship.OUT = out
            fetch_univ_championship.fetch = lambda url: "<html>形式が変わりました</html>"
            try:
                fetch_univ_championship.main()
            finally:
                fetch_univ_championship.OUT, fetch_univ_championship.fetch = orig_out, orig_fetch
            self.assertEqual(json.loads(out.read_text(encoding="utf-8"))["keep"], True)


class RelatedReads(unittest.TestCase):
    def test_tournament_page_has_related_reads_without_holdout_slugs(self):
        import json
        import generate_site as gs
        import related
        hold = related.holdout_slugs()
        articles = [{"slug": f"a{i}", "title": f"全国大会の見どころ{i}", "category": "観戦ガイド", "date": "2026-11-01",
                     "description": "全国大会", "tags": []} for i in range(6)]
        articles += [{"slug": s, "title": "全国大会の比較中記事", "category": "観戦ガイド", "date": "2026-11-01",
                      "description": "全国大会", "tags": []} for s in hold]
        html = gs.tournament_related(["全国"], articles, "../", "")
        self.assertIn("関連する読みもの", html)
        for s in hold:
            self.assertNotIn(f"articles/{s}/", html)


if __name__ == "__main__":
    unittest.main()
