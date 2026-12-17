# -*- coding: utf-8 -*-
"""data/leagues/ の正規化JSONから静的サイト「ラグビーマニア」（site/）を生成する。

URL構造:
  site/index.html                     ポータルトップ（対抗戦・リーグ戦一覧・最新結果）
  site/<league>/index.html            リーグトップ（最新結果・日程・順位）
  site/<league>/schedule/ 等          リーグ別の日程・順位表・チーム一覧・記録室
  site/<league>/clubs/<slug>/         チームページ
  site/<league>/matches/<id>/         試合ページ
  site/articles/ glossary/ videos/    全リーグ共通コンテンツ（現状は空でも動作する）
"""
import json
import re
import shutil
from datetime import date, datetime
from html import escape
from pathlib import Path
from urllib.parse import quote

import lastmod
import postprocess
import related
import standings_nav
import tournament
from common import is_relegation, league_matches

ROOT = Path(__file__).resolve().parent.parent
DATA = ROOT / "data"
SITE = ROOT / "site"
ASSETS = ROOT / "assets"
CONTENT = ROOT / "content" / "articles"
DIAGRAMS = ASSETS / "diagrams"          # 記事内SVG図（![キャプション](diagram:slug)）
GLOSSARY_FILE = DATA / "glossary.json"  # 用語辞典（自動説明）。無ければ機能オフ
GLOSSARY_MAX_PER_ARTICLE = 20
INDEX_LANE_SEASON_SLUGS = {
    "season-kyushu-b-okinawakokusai-2023",
    "season-kyushu-b-kumamoto-2024",
    "season-kyushu-b-kyuushuu-2024",
    "season-kanto-league-1-hosei-2023",
    "season-kanto-league-1-takushoku-2023",
    "season-kanto-league-1-nihon-2023",
    "season-kanto-taiko-a-teikyo-2023",
    "season-kanto-taiko-a-tsukuba-2023",
    "season-kanto-taiko-a-meiji-2023",
    "season-kanto-taiko-a-waseda-2023",
    "season-kyushu-a-fukuoka-it-2024",
    "season-kyushu-a-fukuoka-u-2024",
    "season-kyushu-a-kagoshima-u-2024",
    "season-kyushu-a-kyushu-kyoritsu-2024",
    "season-kyushu-a-nihon-bunri-2024",
    "season-kyushu-a-seinan-gakuin-2024",
}

SITE_BASE = "https://rugbymania.jp/"
GA_MEASUREMENT_ID = "G-CT0EPG6E4Q"
# Search Console所有権確認トークン（tatsuya.koba@piecetimes.jpアカウント・2026-08-14登録）
GSC_VERIFICATION = "0X77J6-cDQak8VJkyt1PGegqMjZwEI2HWAYjkwl3OF0"

# ---- ツナカレ接続導線（部活メディア→ツナカレ接続設計 2026-08 D2改訂版） ----
UTM_SOURCE = "rugbymania"
SPONSOR_SEARCH_URL = f"https://tunakare.jp/?utm_source={UTM_SOURCE}&utm_medium=referral&utm_campaign=sponsor"
LISTING_LP_URL = f"https://lp.tunakare.jp/s01/?utm_source={UTM_SOURCE}&utm_medium=referral&utm_campaign=listing"
MEDIA_CONTACT_URL = f"https://media.tunakare.jp/contact/student/?utm_source={UTM_SOURCE}&utm_medium=referral&utm_campaign=media-pr"
SHUKATSU_URL = f"https://shukatsu.tunakare.jp/?utm_source={UTM_SOURCE}&utm_medium=referral&utm_campaign=shukatsu"
CAREER_URL = f"https://career.tunakare.jp/?utm_source={UTM_SOURCE}&utm_medium=referral&utm_campaign=career"
BIZ_GUIDE_URL = f"https://career.tunakare.jp/biz/guide?utm_source={UTM_SOURCE}&utm_medium=referral&utm_campaign=biz-guide"
# 後方互換（旧単一協賛CTA定数を参照している箇所向け）
SPONSOR_CTA_URL = SPONSOR_SEARCH_URL

# ---- 学生向け導線（2026-09-09決定：競技名入りガクチカ資料DLを主導線に） ----
SPORT_NAME = "ラグビー"
GAKUCHIKA_URL = f"https://shukatsu.tunakare.jp/download/gakuchika-template?utm_source={UTM_SOURCE}&utm_medium=referral&utm_campaign=gakuchika-template"
SHUKATSU_BAND_URL = "https://shukatsu.tunakare.jp/register?utm_source=rugbymania&utm_medium=cta&utm_campaign=shukatsu_band"  # 就活相談の登録ページ（記事末尾・チームページ末尾の帯）
# 順位表ページの「目的別の入口」（2026-12-04）。リンク先は既存の就活相談の帯・協賛の行と同じで utm_campaign だけ変える
SHUKATSU_ENTRY_URL = SHUKATSU_BAND_URL.replace("utm_campaign=shukatsu_band", "utm_campaign=standings_entry")
SPONSOR_ENTRY_URL = SPONSOR_SEARCH_URL.replace("utm_campaign=sponsor", "utm_campaign=standings_entry")
GAKUCHIKA_DATA_URL = f"https://shukatsu.tunakare.jp/download/gakuchika-template?utm_source={UTM_SOURCE}&utm_medium=referral&utm_campaign=gakuchika-data"  # データページの学生向け帯

# ---- お問い合わせ（中立リレーAPI経由・運営元秘匿。メディアSNS統合要件定義_2026-08 §3-1）
CONTACT_MEDIA_KEY = "rugby"
CONTACT_RELAY_URL = "https://mania-contact.vercel.app/api/contact"

WEEKDAYS_JP = ["月", "火", "水", "木", "金", "土", "日"]
LEAGUE_ORDER = [
    "kanto-taiko-a", "kanto-taiko-b", "kanto-league-1", "kanto-league-2",
    "kansai-a", "kansai-b",
    "kyushu-a", "kyushu-b", "kyushu-c", "kyushu-d",
]
REGION_ORDER = ["関東", "関西", "九州"]
RECORDS_MIN_PLAYED = 30  # 記録室を生成する最低試合数（データが薄いリーグは非表示）

_sitemap_paths: list[str] = []

# ---- 個別ページの上書き（題名・説明文・H1直下の導入文）。キーは出力パス。
# 該当パスのページだけに効き、他のページの出力には影響しない。
# intro 内の {L}/{R} は、そのページから見たリーグ直下／サイト直下への相対パス。
OFFICIAL_SHEET_KANTO_L2 = "https://www.rugby.or.jp/univ/sheet/2910/"
OFFICIAL_SHEET_KANTO_TB = "https://www.rugby.or.jp/univ/sheet/2907/"
OFFICIAL_RANKING_KANSAI = "https://media.rugby-kansai.or.jp/media/2026/09/university-ranking-2026.pdf"
PAGE_OVERRIDES = {
    "kanto-league-2/": {
        "title": "関東大学ラグビー リーグ戦2部 速報・試合結果・順位表【2026】 | ラグビーマニア",
        "desc": ("関東大学ラグビー リーグ戦2部（2026年度）の速報。大東文化大・中央大・山梨学院大・白鷗大・國學院大・拓殖大・朝鮮大・国士館大"
                 "8校の試合結果、今後の日程、順位表を毎日更新。公式勝点の決まり方も解説します。"),
        "intro": (
            '<p>関東大学リーグ戦2部（2026年度）は、大東文化大・中央大・山梨学院大・白鷗大・國學院大・拓殖大・朝鮮大・国士館大の8校が総当たりで戦うリーグです。'
            '各校が全7試合を行い、このページでは最新の試合結果と今後の日程、順位表をまとめて確認できます。</p>'
            '<p>公式の順位は、勝ち5・引分3・負け1の勝点に、7点差以内の負けと3トライ差以上の勝ちへのボーナス点（各1）を加えて決まります'
            f'（<a href="{OFFICIAL_SHEET_KANTO_L2}">関東ラグビーフットボール協会の星取表</a>）。'
            '当サイトの順位表の順位と勝点には協会の星取表の値を使っています（取得できないときは試合結果からの参考値に切り替わり、表の下の注記に出どころを示します）。確定の順位は協会の星取表で確認してください。'
            '日程・結果は<a href="{L}schedule/index.html">日程・結果ページ</a>、順位は<a href="{L}standings/index.html">順位表ページ</a>、'
            '勝点の仕組みは<a href="{R}articles/university-rugby-standings-bonus-point-guide/index.html">大学ラグビーの順位の決まり方</a>で解説しています。</p>'
        ),
    },
    "kansai-a/standings/": {
        "title": "関西大学ラグビー Aリーグ 順位表【2026】勝点・得失点差 | ラグビーマニア",
        "desc": ("関西大学ラグビーAリーグ（2026年度）の順位表。8校の勝敗・勝点・得失点差を毎日更新。"
                 "公式の勝点制（勝ち4・引分2、ボーナス点あり）と入替戦の仕組みも解説します。"),
        "intro": (
            '<p>関西大学ラグビーAリーグ（関西大学リーグ）の2026年度順位表です。8校が総当たりで戦い、勝敗と勝点、得失点差の推移を毎日更新しています。</p>'
            '<p>関西協会の規約では、勝ち点は勝ち4・引分2・負け0を基本に、3トライ差以上の勝利と7点差以内の敗戦に各1、全勝のチームに4のボーナス点が加わります。'
            '同点の場合は直接対決の勝敗などで順位が決まり、Aリーグの下位2校はBリーグの上位2校と入替戦を行います'
            f'（<a href="{OFFICIAL_RANKING_KANSAI}">関西協会の順位決定方式（PDF）</a>）。'
            '下の表の順位と勝点には、関西協会が公表している順位表の値を使っています（取得できないときは試合結果からの参考値に切り替わり、表の下の注記に出どころを示します）。確定の順位は<a href="https://rugby-kansai.or.jp/gameuniversity/">関西協会の関西大学リーグのページ</a>で確認できます。'
            '試合ごとの結果は<a href="{L}schedule/index.html">日程・結果ページ</a>、'
            '順位の読み方は<a href="{R}articles/kansai-university-rugby-a-league-standings-guide/index.html">関西大学ラグビーAリーグの順位の解説</a>をご覧ください。</p>'
        ),
    },
    "kanto-taiko-b/schedule/": {
        "title": "関東大学ラグビー 対抗戦B 日程・結果【2026】試合一覧 | ラグビーマニア",
        "desc": ("関東大学ラグビー対抗戦Bグループ（2026年度）の日程と試合結果の一覧。武蔵大・明治学院大・成蹊大・東京大・一橋大・成城大・上智大・学習院大の"
                 "8校の全試合を毎日更新。今後の試合日程も確認できます。"),
        "intro": (
            '<p>関東大学ラグビー対抗戦Bグループ（2026年度）の全試合の日程と結果です。武蔵大・明治学院大・成蹊大・東京大・一橋大・成城大・上智大・学習院大の8校が総当たりで戦い、'
            '終了した試合のスコアと、これから行われる試合のキックオフ時刻・会場を確認できます。</p>'
            '<p>公式の順位は、勝ち5・引分3・負け1の勝点に、7点差以内の負けと3トライ差以上の勝ちへのボーナス点（各1）を加えて決まります'
            f'（<a href="{OFFICIAL_SHEET_KANTO_TB}">関東ラグビーフットボール協会の星取表</a>）。'
            'このリーグの順位は<a href="{L}standings/index.html">順位表ページ</a>、出場校は<a href="{L}teams/index.html">チーム一覧</a>で確認できます。'
            'Aグループとの間には入替戦があります。</p>'
        ),
    },
}


# インデックス未登録レーンの内部リンク補強（2026-11-24）。
# 出力パス -> [(記事slug, アンカー文言, 導入文)]。リーグのインデックス済みページから節レビュー記事へ1文リンクを張る。
LANE_PAGE_LINKS = {
    "kanto-taiko-b/schedule/": [("review-kanto-taiko-b-20260913", "【関東大学対抗戦Bグループ】9月13日の結果まとめ", "開幕直後の節の結果は")],
    "kanto-taiko-b/": [("review-kanto-taiko-b-20260913", "【関東大学対抗戦Bグループ】9月13日の結果まとめ", "直近の節の結果は")],
    "kyushu-a/standings/": [("review-kyushu-a-20260919", "【九州学生リーグA】9月19日の結果まとめ", "9月中旬の節の結果と順位の動きは")],
    "kyushu-a/": [("review-kyushu-a-20260919", "【九州学生リーグA】9月19日の結果まとめ", "直近の節の結果は")],
    "kanto-league-2/": [("review-kanto-league-2-20260920", "【関東大学リーグ戦2部】9月20日の結果まとめ", "9月20日の節の試合結果は")],
    "kanto-league-2/standings/": [("review-kanto-league-2-20260920", "【関東大学リーグ戦2部】9月20日の結果まとめ", "順位の動きを節ごとに追うなら")],
    "kansai-a/standings/": [("review-kansai-a-20260926", "【関西大学ラグビーAリーグ】9月26日～27日の結果まとめ", "9月下旬の節の結果は")],
    "kansai-a/": [("review-kansai-a-20260926", "【関西大学ラグビーAリーグ】9月26日～27日の結果まとめ", "9月26日～27日の試合結果は")],
    "kansai-b/": [("review-kansai-b-20260920", "【関西大学ラグビーBリーグ】9月20日の結果まとめ", "9月20日の節の試合結果は")],
    "kansai-b/standings/": [("review-kansai-b-20260920", "【関西大学ラグビーBリーグ】9月20日の結果まとめ", "順位の動きを節ごとに追うなら")],
    "kanto-league-1/standings/": [("review-kanto-league-1-20260920", "【関東大学リーグ戦1部】9月20日～22日の結果まとめ", "9月下旬の節の結果は")],
    "kanto-league-1/": [("review-kanto-league-1-20260920", "【関東大学リーグ戦1部】9月20日～22日の結果まとめ", "9月20日～22日の試合結果は")],
}


def latest_review(code, articles):
    """リーグ code の最新の結果まとめ記事（review-<code>-YYYYMMDD）。無ければ None。"""
    rx = re.compile(rf"^review-{re.escape(code)}-\d{{8}}$")
    hits = [a for a in articles if rx.match(a["slug"])]
    return max(hits, key=lambda a: (a.get("date", ""), a["slug"]), default=None)


_LEAD_DATE_RE = re.compile(r"\d{1,2}月(?:\d{1,2}日(?:～\d{1,2}日)?|[上中下]旬)")


def lane_page_html(path, R, articles=None):
    """リーグのページから結果まとめ記事への1文リンク。articles があれば、同じリーグの最新の結果まとめに差し替える
    （比較中ページ pipeline/holdout.json のパスは until まで固定のリンクのまま）。"""
    out = ""
    pinned_path = "/" + path in related.holdout()
    for slug, anchor, lead in LANE_PAGE_LINKS.get(path, []):
        m = re.match(r"^review-(.+)-\d{8}$", slug)
        latest = latest_review(m.group(1), articles) if (articles and m and not pinned_path) else None
        if latest:
            label = (re.search(r"\d{1,2}月\d{1,2}日(?:～\d{1,2}日)?", latest["title"])
                     or re.search(r"(\d{4})-(\d{2})-(\d{2})", latest["date"]))
            if label.re.groups:
                label = f"{int(label.group(2))}月{int(label.group(3))}日"
            else:
                label = label.group(0)
            slug, anchor, lead = latest["slug"], latest["title"], _LEAD_DATE_RE.sub(label, lead)
        out += (f'<p class="more"><!-- index-lane-link -->{escape(lead)}'
                f'<a href="{R}articles/{slug}/index.html">{escape(anchor)}</a>で確認できます。</p>')
    return out


def override_for(path, L, R, articles=None):
    """PAGE_OVERRIDES から該当パスの (題名, 説明文, 導入文HTML) を返す。無ければ (None, None, "")。"""
    ov = PAGE_OVERRIDES.get(path)
    lane = lane_page_html(path, R, articles)
    if not ov:
        return None, None, lane
    intro = ov.get("intro", "").replace("{L}", L).replace("{R}", R) + lane
    return ov.get("title"), ov.get("desc"), intro


# ---- 関連記事（pipeline/related.py）のサイト固有設定
# 結果まとめ（日付つき速報記事）: review-<リーグ>-YYYYMMDD
RELATED_NEWS_RE = r"^review-(?P<key>.+)-(?P<ymd>\d{8})$"
# データページ種別ごとの定番ガイド。(slug, "MM-DD", "MM-DD") は期間内だけ先頭に出す季節もの。
# 存在しないslug・比較中ページ（pipeline/holdout.json）・別地域のガイドは自動で無視される。
RELATED_PINS = {
    "league": ["university-rugby-first-watch-guide", "university-rugby-league-team-count-comparison",
               "university-rugby-league-format-guide",
               ("university-rugby-championship-schedule-guide", "12-01", "01-12")],
    "standings": ["university-rugby-standings-bonus-point-guide", "kanto-university-rugby-irekaesen-guide",
                  "university-rugby-league-format-guide"],
    "schedule": ["university-rugby-ticket-how-to-buy-guide", "university-rugby-first-watch-guide",
                 ("university-rugby-championship-schedule-guide", "12-01", "01-12"),
                 ("waseda-meiji-soumeisen-schedule-guide", "11-20", "12-07")],
    "match": ["university-rugby-first-watch-guide", "rugby-rule-kaisei-2026-guide",
              "university-rugby-standings-bonus-point-guide"],
    "team": ["university-rugby-beginner-entry-guide", "rugby-shukatsu-appeal",
             "university-rugby-suisen-guide", "university-rugby-strong-universities-ranking"],
}
related.configure(news_re=RELATED_NEWS_RE, holdout_file=ROOT / "pipeline" / "holdout.json",
                  pins=RELATED_PINS, skip_categories=("シーズン記録",))


# ---------------------------------------------------------------- data loading

def load_leagues():
    leagues = []
    for code in LEAGUE_ORDER:
        d = DATA / "leagues" / code
        if not (d / "matches.json").exists():
            continue
        lg = {
            "code": code,
            "matches": json.loads((d / "matches.json").read_text(encoding="utf-8")),
            "standings": json.loads((d / "standings.json").read_text(encoding="utf-8")),
            "teams": json.loads((d / "teams.json").read_text(encoding="utf-8")),
            "meta": json.loads((d / "meta.json").read_text(encoding="utf-8")),
            "hist": [],
        }
        hdir = d / "history"
        if hdir.exists():
            lg["hist"] = [json.loads(f.read_text(encoding="utf-8"))
                          for f in sorted(hdir.glob("*.json"), reverse=True)]
        lg["matches_by_year"] = ([(lg["meta"]["season_year"], lg["matches"])]
                                 + [(h["year"], h["matches"]) for h in lg["hist"]])
        lg["played_total"] = sum(1 for _, ms in lg["matches_by_year"]
                                 for m in ms if m["status"] == "played")
        lg["has_records"] = lg["played_total"] >= RECORDS_MIN_PLAYED
        lg["label"] = lg["meta"]["league"]
        leagues.append(lg)
    for code in ('kyushu-1', 'kyushu-2'):
        src = DATA / 'leagues' / code / 'history' / '2021.json'
        if not src.exists():
            continue
        h = json.loads(src.read_text(encoding='utf8'))
        from common import build_teams
        from team_slugs import slug_for
        matches = h['matches']
        meta = dict(code=code, region='九州', league=h['league'], season_year=2021,
                    fetched_at=h['fetched_at'], source_updated_at=h['fetched_at'][:10],
                    source_url=h['source_url'], source='九州ラグビーフットボール協会', archive_only=True)
        leagues.append(dict(code=code, matches=matches, standings=h['standings'],
                            teams=build_teams(matches, slug_for), meta=meta, hist=[],
                            matches_by_year=[(2021,matches)], played_total=len(matches),
                            has_records=False, label=h['league']))
    return leagues


def load_articles():
    if not CONTENT.exists():
        return []
    arts = []
    for f in sorted(CONTENT.glob("*.md")):
        raw = f.read_text(encoding="utf-8")
        _, fm, body = raw.split("---", 2)
        a = {"slug": f.stem, "body": body.strip()}
        for line in fm.strip().splitlines():
            k, _, v = line.partition(":")
            a[k.strip()] = v.strip()
        arts.append(a)
    arts.sort(key=lambda a: (a.get("date", ""), a["slug"]), reverse=True)
    return arts


# ---------------------------------------------------------------- text helpers

def date_jp(iso, with_year=False):
    d = date.fromisoformat(iso)
    wd = WEEKDAYS_JP[d.weekday()]
    return (f"{d.year}年" if with_year else "") + f"{d.month}月{d.day}日（{wd}）"


# ---------------------------------------------------------------- 全国大会（組み合わせ・日程・結果）
# data/tournaments/<id>.json があれば /<id>/ にページを作り、トップ・関係するリーグトップから案内する。
# conf に nav を指定した大会はグローバルナビにも入れる（ナビが混み合うサイトは指定しない）。
TOURNAMENTS = [
    {"id": "university-championship-2026", "short": "大学選手権2026",
     "leagues": ["kanto-taiko-a", "kanto-league-1", "kansai-a", "kyushu-a"],
     "title": "大学ラグビー選手権2026-27 組み合わせ・日程・結果・出場校（第63回全国大学選手権）",
     "h1": "第63回全国大学ラグビーフットボール選手権大会（大学選手権）2026年度（2027年1月決勝）組み合わせ・日程・結果"},
]
_tournaments = []   # 読み込めた大会（main() で設定）。要素: {"conf":..., "data":...}
_standings_leagues = []   # 順位表ページを持つリーグ（main() で設定）。ほかのリーグの順位表の一覧に使う
_team_pages = {}    # チーム名（正規化）→ チームページの相対パス（<リーグ>/clubs/<slug>/）


def _team_key(name):
    """「同志社大学」と「同志社大」のような表記の違いを同じ学校として扱う。"""
    return re.sub(r"大学$", "大", name.strip())


def load_tournaments(leagues):
    _tournaments.clear()
    _team_pages.clear()
    for lg in leagues:   # LEAGUE_ORDER 順。同じ学校は最初のリーグのページ
        if lg["meta"].get("archive_only"):
            continue
        for t in lg["teams"].values():
            _team_pages.setdefault(_team_key(t["team"]), f'{lg["code"]}/clubs/{t["slug"]}/index.html')
    for conf in TOURNAMENTS:
        base = DATA / "tournaments"
        data = tournament.load(base / f'{conf["id"]}.json', base / f'{conf["id"]}-overrides.json')
        if data:
            _tournaments.append({"conf": conf, "data": data})
    for t in _tournaments:
        if t["conf"].get("nav"):
            NAV_ITEMS.insert(-1, (f'{t["conf"]["id"]}/index.html', t["conf"]["nav"]))


TOURNAMENT_LISTED_DAYS = 14   # 順位表ページの案内は、大会の最終日からこの日数を過ぎたら出さない


def _tournament_listed(t, today):
    """大会の最終日から TOURNAMENT_LISTED_DAYS 日以内か（最終日が分からなければ出す）。"""
    final = tournament._final(t["data"])
    if not final or not final.get("date"):
        return True
    return (date.fromisoformat(today) - date.fromisoformat(final["date"])).days <= TOURNAMENT_LISTED_DAYS


def tournament_note(R, code=None, wrap=None, *, page=None, today=None, position=None):
    """トップ・関係するリーグトップから全国大会ページへの案内。比較中のページ（holdout）のリーグトップには出さない。
    page を渡すと、リーグトップの代わりにそのページ（例 "/kansai-a/standings/"）が比較中かを見て、
    大会の最終日から14日たった大会は出さない（順位表ページ用。today は 'YYYY-MM-DD'）。position を渡すとリンクに data-position を付ける。"""
    if page:
        if standings_nav.in_holdout(page, related.holdout()):
            return ""
    elif code and f"/{code}/" in related.holdout():
        return ""
    items = [t for t in _tournaments if not code or code in t["conf"].get("leagues", [code])]
    if page:
        items = [t for t in items if _tournament_listed(t, today or related.today_jst().isoformat())]
    if not items:
        return ""
    pos = f' data-position="{position}"' if position else ""
    links = "、".join(f'<a href="{R}{t["conf"]["id"]}/index.html"{pos}>{escape(t["conf"]["short"])}の組み合わせ・日程・結果</a>'
                      for t in items)
    text = f"全国大会の最新情報は{links}で確認できます。"
    return wrap.format(text) if wrap else f'<p class="note">{text}</p>'


def build_tournaments(articles, meta):
    R = "../"
    for t in _tournaments:
        conf, data = t["conf"], t["data"]
        now = datetime.now(tournament.JST)
        canonical = f'{SITE_BASE}{conf["id"]}/'

        def link(name):
            key = _team_key(name)
            return R + _team_pages[key] if key in _team_pages else None

        final = tournament._final(data)
        fin_txt = ""
        if final and final.get("date"):
            fin_txt = (f'決勝は{tournament.date_jp(final["date"])}{final.get("time") or ""}'
                       + (f'、会場は{final["venue"]}' if final.get("venue") else "") + "。")
        desc = (f'{data["edition"]}{data["name"]}（大学選手権）{data["year"]}年度の組み合わせ・日程・結果・出場校を、'
                f'日本ラグビーフットボール協会の発表で確かめて更新。{fin_txt}')
        body = (f'<p class="breadcrumb"><a href="{R}index.html">トップ</a> › {escape(data["nickname"])}{data["year"]}</p>')
        body += f'<h1>{escape(conf["h1"])}</h1>'
        body += (f'<p class="lead">{escape(data["full_name"])}。協会の公式発表を確かめた内容を、'
                 f'{escape(tournament.as_of_jp(data["as_of"]))}時点で掲載しています。</p>')
        body += tournament.render_sections(data, now, link, link_base=R, skip_paths=related.holdout())
        body += gakuchika_data_band("tournament")
        body += tournament_related(["大学選手権", "全国"], articles, R, body)
        body += tournament.sources_html(data)
        body += contact_cta(R, "tournament")
        tmeta = dict(meta, sources=data["sources"], fetched_at=data["as_of"])
        write_page(conf["id"],
                   page(R, f'{conf["title"]} | ラグビーマニア', body, tmeta, path=f'{conf["id"]}/', desc=desc,
                        extra_head=tournament.jsonld(data, SITE_BASE, canonical, team_label=club_label) + "\n",
                        page_type="tournament"))


def score_str(m):
    return f'{m["home_score"]} - {m["away_score"]}' if m["status"] == "played" else (m.get("note") or "—")


def club_label(team):
    return f"{team}ラグビー部"


def match_headline(m):
    if m["status"] not in ("played", "scheduled"):
        return f'{m["home"]} vs {m["away"]}｜{m.get("note") or "公式発表あり"}'
    if m["status"] != "played":
        d = f'（{date_jp(m["date"])}）' if m["date"] else ""
        return f'【{m["category"]}】{m["home"]} vs {m["away"]}{d}'
    hs, as_ = m["home_score"], m["away_score"]
    if hs == as_:
        return f'【{m["category"]}】{m["home"]} {hs}-{as_} {m["away"]} 引き分け'
    winner = m["home"] if hs > as_ else m["away"]
    return f'【{m["category"]}】{winner} 勝利　{m["home"]} {hs}-{as_} {m["away"]}'


def match_report(m, standings, league_name):
    d = date_jp(m["date"], with_year=True) if m["date"] else "日程未定"
    if m["status"] not in ("played", "scheduled"):
        return f'{d}の{m["home"]}対{m["away"]}。公式発表：{m.get("note") or "スコア未公表"}。通常の得失点・勝敗集計には含めていません。'
    if m["status"] != "played":
        t = f'、{m["time"]}キックオフ予定' if m["time"] != "未定" else ""
        return (f'{d}、{m["venue"]}にて{league_name}の'
                f'{m["home"]}対{m["away"]}が行われる予定です{t}。')
    hs, as_ = m["home_score"], m["away_score"]
    base = (f'{d}、{m["venue"]}にて{league_name}の'
            f'{m["home"]}対{m["away"]}が行われました。')
    if hs == as_:
        result = f'試合は両者譲らず{hs}-{as_}の引き分けに終わりました。'
    else:
        winner = m["home"] if hs > as_ else m["away"]
        loser = m["away"] if hs > as_ else m["home"]
        result = f'試合は{winner}が{max(hs, as_)}-{min(hs, as_)}で{loser}を下しました。'
    ctx = ""
    for e in standings.get(m["category"], []):
        if hs != as_ and e["team"] == (m["home"] if hs > as_ else m["away"]):
            ctx = f'この結果、{e["team"]}は{league_name}で{e["rank"]}位（勝ち点{e["points"]}）につけています。'
    return base + result + ctx


def h2h_list(a, b, matches_by_year):
    out = []
    for year, ms in matches_by_year:
        for m in ms:
            if m["status"] == "played" and {m["home"], m["away"]} == {a, b}:
                out.append((year, m))
    out.sort(key=lambda ym: ym[1]["date"] or "", reverse=True)
    return out


def recent_results(team, matches, n=3):
    ms = [m for m in matches
          if m["status"] == "played" and team in (m["home"], m["away"])]
    return list(reversed(ms))[:n]


def result_mark(m, team):
    gf = m["home_score"] if m["home"] == team else m["away_score"]
    ga = m["away_score"] if m["home"] == team else m["home_score"]
    return "○" if gf > ga else ("△" if gf == ga else "●")


def badge(mark):
    cls = {"○": "w", "△": "d", "●": "l"}[mark]
    return f'<span class="mk mk-{cls}">{mark}</span>'


def jsonld_sports_event(m, league_name):
    data = {
        "@context": "https://schema.org",
        "@type": "SportsEvent",
        "name": f'{league_name} {m["home"]} vs {m["away"]}',
        "startDate": m["date"],
        "location": {"@type": "Place", "name": m["venue"]},
        "homeTeam": {"@type": "SportsTeam", "name": club_label(m["home"])},
        "awayTeam": {"@type": "SportsTeam", "name": club_label(m["away"])},
        "sport": "Rugby",
    }
    return ('<script type="application/ld+json">'
            + json.dumps(data, ensure_ascii=False) + "</script>")


# ---------------------------------------------------------------- markdown

def md_inline(s):
    s = escape(s, quote=False)
    s = s.replace("&lt;!-- index-lane-link --&gt;", "<!-- index-lane-link -->")
    s = re.sub(r"\[([^\]]+)\]\(([^)]+)\)", r'<a href="\2">\1</a>', s)
    s = re.sub(r"\*\*(.+?)\*\*", r"<strong>\1</strong>", s)
    return s


DIAGRAM_RE = re.compile(r"^!\[([^\]]*)\]\(diagram:([a-z0-9][a-z0-9-]*)\)$")


def svg_size(slug, article=""):
    """assets/diagrams/<slug>.svg の viewBox から (幅, 高さ) を返す。無ければビルド失敗。"""
    f = DIAGRAMS / f"{slug}.svg"
    if not f.exists():
        raise ValueError(f"図 diagram:{slug} が見つかりません（{f}）記事: {article or '(不明)'}")
    head = f.read_text(encoding="utf-8")[:2000]
    m = re.search(r'viewBox\s*=\s*"\s*[-\d.]+[\s,]+[-\d.]+[\s,]+([\d.]+)[\s,]+([\d.]+)\s*"', head)
    if not m:
        return None
    fmt = lambda v: str(int(float(v))) if float(v) == int(float(v)) else v
    return fmt(m.group(1)), fmt(m.group(2))


def diagram_figure(caption, slug, rel, article=""):
    size = svg_size(slug, article)
    wh = f' width="{size[0]}" height="{size[1]}"' if size else ""
    cap = escape(caption)
    return (f'<figure class="diagram"><img src="{rel}assets/diagrams/{slug}.svg" alt="{cap}" '
            f'loading="lazy"{wh}><figcaption>{cap}</figcaption></figure>')


def load_glossary_terms():
    """data/glossary.json の terms。ファイルが無ければ None（機能オフ）。"""
    if not GLOSSARY_FILE.exists():
        return None
    return json.loads(GLOSSARY_FILE.read_text(encoding="utf-8")).get("terms", [])


_TAG_RE = re.compile(r"<[^>]*>")
_VOID = {"img", "br", "hr", "input", "meta", "link", "wbr"}
_SKIP_ANCESTORS = {"h1", "h2", "h3", "h4", "h5", "h6", "a", "th", "svg", "script", "style", "button"}
_TEXT_ANCESTORS = {"p", "li", "td", "figcaption"}
_KATA = re.compile(r"[ァ-ヺーヽヾ]")  # 中黒「・」や「゠」は区切りなので含めない
_ALNUM = re.compile(r"[A-Za-z0-9]")


def _edge_ok(text, start, end):
    """カタカナ/英数字の語は、前後が同種の文字なら別の語の一部とみなしてマッチさせない。"""
    first, last = text[start], text[end - 1]
    prev = text[start - 1] if start > 0 else ""
    nxt = text[end] if end < len(text) else ""
    for ch, nb in ((first, prev), (last, nxt)):
        if not nb:
            continue
        if _KATA.match(ch) and _KATA.match(nb):
            return False
        if _ALNUM.match(ch) and _ALNUM.match(nb):
            return False
    return True


def _term_span(t, article="", link=False):
    tip = escape(t["short"], quote=False)
    img = ""
    if t.get("diagram"):
        size = svg_size(t["diagram"], article or f'glossary:{t["id"]}')
        wh = f' width="{size[0]}" height="{size[1]}"' if size else ""
        img = (f'<img src="{{rel}}assets/diagrams/{t["diagram"]}.svg" alt="" loading="lazy"{wh}>')
    more = (f'<a class="term-more" href="{{rel}}glossary/#term-{escape(t["id"])}">用語辞典で見る</a>'
            if link else "")
    return (f'<span class="term" tabindex="0" role="button" aria-expanded="false" data-term="{escape(t["id"])}">'
            f'{{text}}<span class="term-tip" role="tooltip">{tip}{img}{more}</span></span>')


def apply_glossary(html, terms, rel="", max_terms=GLOSSARY_MAX_PER_ARTICLE, article="", glossary_link=False):
    """本文HTML中、各用語の最初の出現1か所だけを .term で包む。"""
    if not terms:
        return html
    by_form = {}
    for t in terms:
        for form in [t["term"], *t.get("aliases", [])]:
            by_form.setdefault(escape(form, quote=False), t)
    forms = sorted(by_form, key=len, reverse=True)
    pat = re.compile("|".join(re.escape(f) for f in forms))
    used, stack, out, pos = set(), [], [], 0

    def convert(text):
        res, last = [], 0
        for m in pat.finditer(text):
            t = by_form[m.group(0)]
            if t["id"] in used or len(used) >= max_terms or not _edge_ok(text, m.start(), m.end()):
                continue
            used.add(t["id"])
            span = _term_span(t, article, glossary_link).replace("{rel}", rel)
            res.append(text[last:m.start()])
            res.append(span.replace("{text}", m.group(0)))
            last = m.end()
        res.append(text[last:])
        return "".join(res)

    for m in _TAG_RE.finditer(html):
        text = html[pos:m.start()]
        if text:
            ok = any(x in _TEXT_ANCESTORS for x in stack) and not any(x in _SKIP_ANCESTORS for x in stack)
            out.append(convert(text) if ok else text)
        tag = m.group(0)
        out.append(tag)
        pos = m.end()
        tm = re.match(r"<(/?)([A-Za-z][A-Za-z0-9]*)", tag)
        if tm:
            name = tm.group(2).lower()
            if tm.group(1):
                if name in stack:
                    while stack and stack.pop() != name:
                        pass
            elif name not in _VOID and not tag.endswith("/>"):
                stack.append(name)
    out.append(html[pos:])
    return "".join(out)


def md_to_html(md, rel="", article=""):
    out, para = [], []
    in_ul = in_ol = in_table = False

    def close_blocks():
        nonlocal in_ul, in_ol, in_table
        if in_ul:
            out.append("</ul>")
            in_ul = False
        if in_ol:
            out.append("</ol>")
            in_ol = False
        if in_table:
            out.append("</tbody></table></div>")
            in_table = False

    def flush_para():
        nonlocal para
        if para:
            out.append("<p>" + md_inline(" ".join(para)) + "</p>")
            para = []

    for line in md.splitlines():
        s = line.strip()
        dm = DIAGRAM_RE.match(s)
        if dm:
            flush_para(); close_blocks()
            out.append(diagram_figure(dm.group(1), dm.group(2), rel, article))
            continue
        if s.startswith("|") and s.endswith("|") and len(s) > 1:
            flush_para()
            if in_ul or in_ol:
                close_blocks()
            cells = [c.strip() for c in s.strip("|").split("|")]
            if all(re.fullmatch(r"[-: ]+", c) for c in cells):
                continue
            if not in_table:
                out.append('<div class="tbl"><table><thead><tr>'
                           + "".join(f"<th>{md_inline(c)}</th>" for c in cells)
                           + "</tr></thead><tbody>")
                in_table = True
            else:
                out.append("<tr>" + "".join(f"<td>{md_inline(c)}</td>" for c in cells) + "</tr>")
            continue
        if in_table:
            out.append("</tbody></table></div>")
            in_table = False
        if not s:
            flush_para()
            close_blocks()
        elif s.startswith("### "):
            flush_para(); close_blocks()
            out.append(f"<h3>{md_inline(s[4:])}</h3>")
        elif s.startswith("## "):
            flush_para(); close_blocks()
            out.append(f"<h2>{md_inline(s[3:])}</h2>")
        elif s.startswith("- "):
            flush_para()
            if not in_ul:
                close_blocks()
                out.append("<ul>")
                in_ul = True
            out.append(f"<li>{md_inline(s[2:])}</li>")
        elif re.match(r"^\d+\.\s", s):
            flush_para()
            if not in_ol:
                close_blocks()
                out.append("<ol>")
                in_ol = True
            item = re.sub(r"^\d+\.\s", "", s)
            out.append(f"<li>{md_inline(item)}</li>")
        else:
            para.append(s)
    flush_para()
    close_blocks()
    return "\n".join(out)


# ---------------------------------------------------------------- page shell

def _gtag_onclick(event, position, **extra):
    """クリック計測の onclick 属性。設置場所(position)とページ種別(body の data-page-type)を付ける。"""
    params = "".join(f"{k}:'{v}'," for k, v in extra.items())
    return (f'onclick="window.gtag&&gtag(\'event\',\'{event}\',{{{params}position:\'{position}\','
            'page_type:document.body.dataset.pageType})"')


def contact_feature_cta(rel):
    """チーム・大学ページ向け: 部の紹介記事（無料）の依頼導線。location=team-feature で計測。"""
    return ('<p class="contact-cta">この部の関係者の方へ：部の紹介記事を無料で作成します。'
            f'<a href="{rel}contact/index.html?type=feature" data-cta="contact_click" data-cta-location="team-feature" '
            + _gtag_onclick("contact_click", "contact_team-feature", location="team-feature") + '>依頼する →</a></p>')


def contact_cta(rel, location):
    """データページ末尾の問い合わせ案内（自サイト内リンクのためPR表記なし）。
    location: standings|schedule|match|team|result。クリックはGA4 contact_clickで計測。"""
    return ('<p class="contact-cta">掲載内容の誤りや、試合・チームに関する情報提供は編集部までお知らせください。'
            f'<a href="{rel}contact/index.html" data-cta="contact_click" data-cta-location="{location}" '
            + _gtag_onclick("contact_click", f"contact_{location}", location=location) + '>編集部に連絡する →</a></p>')


NAV_ITEMS = [
    ("index.html#match-center", "試合・結果"),
    ("index.html#leagues", "リーグ"),
    ("articles/index.html", "読みもの"),
    ("archive/index.html", "データベース"),
    ("index.html#my-team", "マイチーム"),
    ("contact/index.html", "お問い合わせ"),
]


def league_subnav(lg, L):
    items = [("index.html", "リーグトップ"), ("schedule/index.html", "日程・結果"),
             ("standings/index.html", "順位表"), ("teams/index.html", "チーム")]
    if lg["has_records"]:
        items.append(("records/index.html", "記録室"))
    links = "".join(f'<a href="{L}{href}">{label}</a>' for href, label in items)
    return ('<div class="league-nav"><div class="league-nav-inner">'
            f'<span class="league-name">{escape(lg["label"])}</span>{links}</div></div>')


CTA_VIEW_SCRIPT = """<script>
(function () {
  var KEY = 'gakuchika_sticky_dismissed';
  var bar = document.getElementById('sticky-cta');
  window.__dismissStickyCta = function () {
    if (bar) { bar.style.display = 'none'; }
    try { sessionStorage.setItem(KEY, '1'); } catch (e) {}
  };
  if (bar) {
    try {
      if (sessionStorage.getItem(KEY)) { bar.style.display = 'none'; }
    } catch (e) {}
  }
  if ('IntersectionObserver' in window) {
    var seen = new WeakSet();
    var io = new IntersectionObserver(function (entries) {
      entries.forEach(function (entry) {
        if (entry.isIntersecting && !seen.has(entry.target)) {
          seen.add(entry.target);
          var el = entry.target;
          window.gtag && gtag('event', 'cta_view', {
            cta: el.dataset.cta,
            position: el.dataset.position || el.dataset.ctaLocation,
            page_type: document.body.dataset.pageType
          });
        }
      });
    }, { threshold: 0.5 });
    document.querySelectorAll('[data-cta]').forEach(function (el) { io.observe(el); });
  }
})();
</script>"""


def page(rel, title, body, meta, *, path="", desc="", extra_head="", og_type="website",
         subnav="", sitemap=True, sticky="", page_type="other"):
    if sitemap:
        _sitemap_paths.append(path)
    else:
        extra_head = '<meta name="robots" content="noindex, nofollow">\n' + extra_head
    desc = desc or "全国の大学ラグビーの試合結果・日程・順位表・チーム戦績を毎日更新する情報メディア。"
    url = SITE_BASE + path
    og_image = ""
    if (ASSETS / "ogp.png").exists():
        og_image = (f'<meta property="og:image" content="{SITE_BASE}assets/ogp.png">\n'
                    '<meta name="twitter:card" content="summary_large_image">\n')
    ga = ""
    if GA_MEASUREMENT_ID:
        ga = (f'<script async src="https://www.googletagmanager.com/gtag/js?id={GA_MEASUREMENT_ID}"></script>'
              '<script>window.dataLayer=window.dataLayer||[];function gtag(){dataLayer.push(arguments);}'
              f"gtag('js',new Date());gtag('config','{GA_MEASUREMENT_ID}');</script>")
    body_cls = ' class="has-sticky-cta"' if sticky else ""
    nav = "".join(f'<a href="{rel}{href}">{label}</a>' for href, label in NAV_ITEMS)
    if "sources" in meta:
        src_html = " / ".join(
            f'<a href="{escape(s["url"])}">{escape(s["label"])}</a>' for s in meta["sources"])
    else:
        src_html = f'<a href="{escape(meta["source_url"])}">{escape(meta["source"])}</a>'
    return f"""<!DOCTYPE html>
<html lang="ja">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<meta name="google-site-verification" content="{GSC_VERIFICATION}">
<title>{escape(title)}</title>
<meta name="description" content="{escape(desc)}">
<meta property="og:title" content="{escape(title)}">
<meta property="og:description" content="{escape(desc)}">
<meta property="og:type" content="{og_type}">
<meta property="og:url" content="{escape(url)}">
<meta property="og:site_name" content="ラグビーマニア">
{og_image}<link rel="icon" href="{rel}assets/favicon.svg" type="image/svg+xml">
<link rel="canonical" href="{escape(url)}">
{extra_head}{ga}
<link rel="stylesheet" href="{rel}style.css">
<link rel="stylesheet" href="{rel}assets/clubhouse.css">
<script defer src="{rel}assets/clubhouse.js"></script>
</head>
<body{body_cls} data-page-type="{page_type}">
<header class="site-header">
  <div class="header-inner">
    <a class="brand" href="{rel}index.html"><span class="brand-tick"></span>ラグビーマニア<span class="brand-sub">JAPAN COLLEGE RUGBY</span></a>
    <nav class="global-nav">{nav}</nav>
  </div>
</header>
{subnav}
<main>
{body}
</main>
<footer class="site-footer">
  <div class="footer-inner">
    <p class="footer-brand">ラグビーマニア</p>
    <nav class="footer-nav">{nav}</nav>
    <p>試合データ出典: {src_html}
    （情報更新日: {escape(meta['fetched_at'][:10])}）</p>
    <p>ラグビーマニアは大学ラグビーの情報メディアです。掲載の順位・成績の集計値は編集部の集計によるものです。確定情報は各協会公式の発表をご確認ください。</p>
    <p>運営：株式会社PieceTimes</p>
  </div>
</footer>
{sticky}
<nav class="mobile-dock" aria-label="クイックメニュー"><a href="{rel}index.html#match-center">試合・結果</a><a href="{rel}archive/index.html">過去の記録</a><a href="{rel}index.html#my-team">マイチーム</a></nav>
{CTA_VIEW_SCRIPT}
{standings_nav.NAV_CLICK_SCRIPT}
</body>
</html>"""


def write_page(path, html):
    out = SITE / path / "index.html" if path else SITE / "index.html"
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(html, encoding="utf-8")


# ---------------------------------------------------------------- components

def team_with_tag(m, side):
    """入替戦では校名の後ろに今季の所属・順位（"1部7位"）を補足として付ける。"""
    tag = m.get(f"{side}_tag")
    return escape(m[side]) + (f"（{escape(tag)}）" if tag else "")


def relegation_section(matches, L):
    """リーグの順位・試合数に含めない入替戦の枠。"""
    rel = [m for m in matches if is_relegation(m)]
    if not rel:
        return ""
    return ('<section><h2>入替戦</h2><p class="note">リーグ戦の順位・試合数には含みません。校名の括弧内は今季の所属と順位です。</p>'
            + match_table("".join(match_row(m, L) for m in rel)) + '</section>')


def match_row(m, L, league_label=None, league_code=None):
    link = f'{L}matches/{m["id"]}/index.html' if league_code is None else f'{league_code}/matches/{m["id"]}/index.html'
    lg_cell = f'<td><span class="cat">{escape(league_label)}</span></td>' if league_label else ""
    d = date_jp(m["date"]) if m["date"] else "未定"
    return (f'<tr><td>{d}</td>{lg_cell}<td>{escape(m["time"])}</td>'
            f'<td><a href="{link}">{team_with_tag(m, "home")} vs {team_with_tag(m, "away")}</a></td>'
            f'<td class="score">{score_str(m)}</td>'
            f'<td class="venue">{escape(m["venue"])}</td></tr>')


def match_table(rows, with_league=False):
    lg_th = "<th>リーグ</th>" if with_league else ""
    return (f'<div class="tbl"><table><thead><tr><th>日付</th>{lg_th}<th>時間</th>'
            '<th>対戦</th><th>スコア</th><th>会場</th></tr></thead>'
            f'<tbody>{rows}</tbody></table></div>')


def standings_table(block, entries, L):
    rows = "".join(
        f'<tr><td class="rank">{e["rank"]}</td>'
        f'<td><a href="{L}clubs/{e["slug"]}/index.html">{escape(e["team"])}</a></td>'
        f'<td><strong>{e["points"]}</strong></td><td>{e["games"]}</td>'
        f'<td>{e["wins"]}-{e["draws"]}-{e["losses"]}</td>'
        f'<td>{escape(str(e["goal_diff"]))}</td></tr>'
        for e in entries)
    return ('<div class="tbl"><table><thead><tr><th>順位</th><th>チーム</th><th>勝点</th>'
            '<th>試合</th><th>勝-分-敗</th><th>得失</th></tr></thead>'
            f'<tbody>{rows}</tbody></table></div>')


def standings_waiting_official(meta):
    """公式の順位表の消化試合数が、取り込んだ試合結果より少ない（公式の更新待ち）か。"""
    return (meta.get("standings_kind") == "official" and meta.get("standings_official_played") is not None
            and meta["standings_official_played"] < meta.get("standings_result_played", 0))


def standings_asof(lg):
    """順位表の上に出す、結果が入っている最新の試合日（入替戦は除く）。"""
    dates = [m["date"] for m in league_matches(lg["matches"]) if m["status"] == "played" and m["date"]]
    if not dates:
        return ""
    d = date.fromisoformat(max(dates))
    if standings_waiting_official(lg["meta"]):
        return (f'<p class="note">試合結果は{d.month}月{d.day}日の試合まで反映。'
                '順位・勝点は公式の順位表の更新を待っている試合があります。</p>')
    return f'<p class="note">{d.month}月{d.day}日の試合まで反映</p>'


def standings_note(lg):
    """順位表の出どころの注記。公式の順位表を使っているときと、計算値のときで出し分ける。"""
    meta = lg["meta"]
    if meta.get("standings_kind") == "official" and meta.get("standings_asof"):
        d = date.fromisoformat(meta["standings_asof"])
        return (f'<p class="note">※順位・勝ち点は{escape(meta["source"])}の公式発表（{d.month}月{d.day}日取得）の値です。'
                + ('関東の試合数・勝敗と得失は試合結果からの集計のため、公式の更新待ちの試合があるあいだは勝点と釣り合わないことがあります。'
                   if standings_waiting_official(meta) and meta.get("region") == "関東" else
                   '得失は試合結果からの集計です。') +
                f'（出典：<a href="{escape(meta["standings_source_url"])}" rel="noopener" target="_blank">{escape(meta["source"])}の順位表</a>）</p>')
    return '<p class="note">※順位・勝ち点は試合結果（勝ち点3・分け1）から編集部が算出した参考値です。公式のボーナスポイント制度とは異なる場合があります。</p>'


def standings_nav_blocks(lg, L, today):
    """順位表ページの回遊ブロック（星取表・直近の結果と次の試合・ほかのリーグ・目的別の入口）。共通部品 standings_nav に
    このサイトのデータを正規化して渡す。入替戦など順位表の計算に入っていない試合は渡さない。L はこのページから見たリーグ直下。"""
    standings = {b: es for b, es in lg["standings"].items() if es}
    blocks = []
    for name, entries in standings.items():
        slugs = {e["slug"] for e in entries}
        teams = [{"slug": e["slug"], "name": e["team"], "url": f'{L}clubs/{e["slug"]}/index.html'} for e in entries]
        ms = []
        for m in league_matches(lg["matches"]):
            if m["home_slug"] not in slugs or m["away_slug"] not in slugs:
                continue   # 順位表に載らない学校の試合（棄権校など）
            status = "played" if m["status"] == "played" else "scheduled" if m["status"] == "scheduled" else "void"
            ms.append({"date": m["date"] or None, "home": m["home_slug"], "away": m["away_slug"],
                       "home_score": m.get("home_score"), "away_score": m.get("away_score"), "status": status,
                       "url": f'{L}matches/{m["id"]}/index.html', "label": m.get("note") or None})
        blocks.append({"name": name, "teams": teams, "matches": ms})
    meta = lg["meta"]
    leagues = [{"label": o["label"], "url": f'{L}../{o["code"]}/standings/index.html',
                "family": (o["meta"].get("region"), o["meta"].get("group")), "self": o["code"] == lg["code"]}
               for o in _standings_leagues]
    shukatsu = (f'<p>{escape(SHUKATSU_BAND_SUB)}</p><p>'
                + cv_link(SHUKATSU_ENTRY_URL, SHUKATSU_BAND_LABEL, "cv_shukatsu_click",
                          position=position_for("standings_entry", "cv_shukatsu_click")) + '</p>')
    sponsor = '<p>' + cv_link(SPONSOR_ENTRY_URL, "ツナカレで協賛募集中の部活を探す", "cv_sponsor_click",
                              position=position_for("standings_entry", "cv_sponsor_click")) + '</p>'
    return standings_nav.standings_blocks(blocks, today=today, schedule_url=f"{L}schedule/index.html",
                                          leagues=leagues, entry_shukatsu=shukatsu, entry_sponsor=sponsor)


def standings_link_missing(body, L):
    """本文（main の中）に、そのリーグの順位表ページ（L は本文のページから見たリーグ直下）へのリンクが1本も無いか。"""
    return not re.search(rf'href="{re.escape(L)}standings/(?:index\.html)?"', body)


def add_standings_back_link(body, kind, L, code, path):
    """試合ページ・チームページの本文から、そのリーグの順位表ページへ戻る道（F）。リンクが既にあれば足さない。
    比較中のページには足さない。kind は "match" または "team"。"""
    if standings_nav.in_holdout(path, related.holdout()) or not standings_link_missing(body, L):
        return body
    pos = "match_to_standings" if kind == "match" else "team_to_standings"
    link = f'<p><a href="{L}standings/index.html" data-position="{pos}">順位表を見る →</a></p>'
    if kind == "match":
        i = body.find("</p>")
        return body[:i + 4] + link + body[i + 4:] if i >= 0 else link + body
    marker = '所属。</p>'
    i = body.find(marker)
    if i >= 0:
        i += len(marker)
        return body[:i] + link + body[i:]
    i = body.find("</p>")
    return body[:i + 4] + link + body[i + 4:] if i >= 0 else link + body


def article_card(a, rel):
    return (f'<div class="digest-card"><p class="cat-line"><span class="cat">{escape(a["category"])}</span>'
            f' <span class="note">{escape(a["date"])}</span></p>'
            f'<h3><a href="{rel}articles/{a["slug"]}/index.html">{escape(a["title"])}</a></h3>'
            f'<p class="note">{escape(a["description"])}</p></div>')


def cv_link(url, label, event, *, outline=False, position=None, observe=True):
    """CV導線リンク。position はクリック計測の設置場所。observe=False は、親要素が data-cta を持ち
    cta_view を親で数える場合（リンク側では数えない）。"""
    cls = "cta cta-outline" if outline else "cta"
    attrs = f' data-cta="{event}" data-position="{position}"' if (position and observe) else ""
    return (f'<a class="{cls}"{attrs} href="{escape(url)}" target="_blank" rel="noopener sponsored" '
            + _gtag_onclick(event, position or "link") + '>'
            f'<span class="pr-tag">PR</span>{escape(label)} →</a>')


# 計測の position は「設置場所_種類」。種類はクリックイベント（cv_<種類>_click）に対応する
POSITION_KIND = {"cv_sponsor_click": "sponsor", "cv_gakuchika_click": "gakuchika", "cv_shukatsu_click": "shukatsu",
                 "cv_guide_click": "guide", "cv_listing_click": "listing", "cv_media_pr_click": "media",
                 "cv_career_click": "career"}


def position_for(place, event):
    return f"{place}_{POSITION_KIND[event]}"


def sponsor_block():
    """チームページの応援ブロック（D2改訂版）。全チーム共通の汎用3導線を表示する。

    個別部活への協賛ページ直リンク・団体名表示は行わない（募集中の部活はツナカレに
    遷移して初めてわかる設計。案件には締切・停止があり静的サイト側に募集状況を持つと
    管理不能になるため）。
    """
    primary = (
        f'<p>この部活・競技を応援したい方へ：{cv_link(SPONSOR_SEARCH_URL, "ツナカレで協賛募集中の部活を探す", "cv_sponsor_click", position=position_for("sponsor_block", "cv_sponsor_click"))}</p>'
        f'<p>この部の学生の方へ：{cv_link(GAKUCHIKA_URL, f"{SPORT_NAME}部のガクチカ、書き方テンプレ＆例文集（無料PDF）を受け取る", "cv_gakuchika_click", position=position_for("sponsor_block", "cv_gakuchika_click"))}</p>'
        f'<p>この部の学生の方へ：{cv_link(SHUKATSU_URL, "部活と両立できる就活相談（無料・メールで回答）", "cv_shukatsu_click", outline=True, position=position_for("sponsor_block", "cv_shukatsu_click"))}</p>'
        f'<p>体育会学生の採用を検討中の企業の方へ：{cv_link(BIZ_GUIDE_URL, "体育会学生採用ガイド2026（無料資料）", "cv_guide_click", outline=True, position=position_for("sponsor_block", "cv_guide_click"))}</p>'
        f'<p>この部の関係者の方へ：{cv_link(LISTING_LP_URL, "協賛募集を無料で掲載", "cv_listing_click", outline=True, position=position_for("sponsor_block", "cv_listing_click"))}</p>'
    )
    media_pr = f'<p>{cv_link(MEDIA_CONTACT_URL, "取材してほしい部活を募集中", "cv_media_pr_click", outline=True, position=position_for("sponsor_block", "cv_media_pr_click"))}</p>'
    return f'<section class="sponsor"><h2>この部活を応援する</h2>{primary}{media_pr}</section>'


ARTICLE_CTA = {
    "shukatsu": (f"{SPORT_NAME}部のガクチカ、書き方テンプレ＆例文集（無料PDF）を受け取る",
                 "テンプレ＆例文集を受け取る", GAKUCHIKA_URL, "cv_gakuchika_click"),
    "career": ("体育会出身の転職・キャリアに関心のある方へ", "キャリア相談を見る", CAREER_URL, "cv_career_click"),
    "listing": ("遠征費・運営資金にお困りの部活の方へ", "協賛募集を無料で掲載する", LISTING_LP_URL, "cv_listing_click"),
    "sponsor": ("この部活・競技を応援したい方へ", "ツナカレで協賛募集中の部活を探す", SPONSOR_SEARCH_URL, "cv_sponsor_click"),
}

# cta: sponsor 記事の副帯（2026-09-09決定：学生向け就活相談→取材募集に変更）
_MEDIA_PR_BAND = ("取材してほしい部活を募集中", "取材を希望する", MEDIA_CONTACT_URL, "cv_media_pr_click")


# 部員（プレーヤー）が読む分類の記事は、応援者向けの帯の代わりにガクチカ資料の帯を出す
PLAYER_CATEGORIES = {"技術", "怪我と予防", "ポジション別", "トレーニング", "栄養", "道具"}


def article_cta_band(article):
    """記事CTA帯（D3）。frontmatterのcta値で出し分け。未指定/noneなら帯なし。

    cta: sponsor の記事は読者の大半が学生・保護者・OBのため、sponsor帯の直後に
    取材募集の副帯（outlineスタイル）を必ず追加する。
    """
    kind = article.get("cta", "none")
    player = kind == "sponsor" and article.get("category") in PLAYER_CATEGORIES
    cfg = ARTICLE_CTA.get("shukatsu" if player else kind)
    if not cfg:
        return ""
    headline, label, url, event = cfg
    pos = position_for("cta_band", event) + ("_player" if player else "")
    band = (f'<section class="article-cta" data-cta="{event}" data-position="{pos}">'
            f'<p>{escape(headline)}</p>'
            f'<p>{cv_link(url, label, event, position=pos, observe=False)}</p></section>')
    if kind == "sponsor":
        s_headline, s_label, s_url, s_event = _MEDIA_PR_BAND
        s_pos = position_for("cta_band", s_event)
        band += (f'<section class="article-cta cta-band-sub" data-cta="{s_event}" data-position="{s_pos}">'
                 f'<p>{escape(s_headline)}</p>'
                 f'<p>{cv_link(s_url, s_label, s_event, outline=True, position=s_pos, observe=False)}</p></section>')
    return band


SHUKATSU_BAND_SUB = "体育会の学生のための就活相談です。45分のオンラインで、無料で相談できます。"
SHUKATSU_BAND_LABEL = "無料で就活相談を始める"


def shukatsu_cta_band(position="shukatsu_cta_band"):
    """記事末尾・チームページ末尾に1つ表示する、就活相談の登録ページ（shukatsu.tunakare.jp）への導線CTA帯。
    記事ページでは article_cta_band()（記事frontmatterのcta:に応じた既存CTA）とは独立・常時表示で、その直後に置く。
    左の縦線装飾（article-cta等のborder-left）は使わず、紺地の帯で視覚的に区別する。
    2026-11-15決定: 記事末尾とチームページ末尾の帯は就活相談の登録
    """
    heading = "部活を続けながら、就活も進めたい方へ"
    sub = SHUKATSU_BAND_SUB
    return (f'<section class="shukatsu-cta-band" data-cta="cv_shukatsu_click" data-position="{position}">'
            '<span class="pr-tag pr-tag-light">PR</span>'
            f'<p class="shukatsu-cta-band-text"><strong>{escape(heading)}</strong><br>{escape(sub)}</p>'
            f'<a class="cta" href="{escape(SHUKATSU_BAND_URL)}" rel="noopener" '
            + _gtag_onclick("cv_shukatsu_click", position) + f'>{SHUKATSU_BAND_LABEL} →</a></section>')


SHUKATSU_BANNER_URL_TMPL = "https://shukatsu.tunakare.jp/register?utm_source=rugbymania&utm_medium=banner&utm_campaign=shukatsu_banner_{kind}"
SHUKATSU_BANNER_ALT = {
    "player": "PR ツナカレ就活　ラグビー部の学生へ　部活も、就活も、あきらめない。　45分・オンライン・日時を選んで予約　無料で就活相談する",
    "career": "PR ツナカレ就活　就活が気になりはじめた大学生へ　ガクチカも自己PRも、無料で相談。　45分・オンライン・日時を選んで予約　無料で就活相談する",
    "manage": "PR ツナカレ就活　主務・幹部・マネージャーの学生へ　運営した経験を、ガクチカに。　45分・オンライン・日時を選んで予約　無料で就活相談する",
    "general": "PR ツナカレ就活　ラグビーが好きな大学生へ　部活に入っていなくても大丈夫。　45分・オンライン・日時を選んで予約　無料で就活相談する",
}

BANNER_CAREER_WORDS = ("就活", "キャリア", "引退")
BANNER_MANAGE_WORDS = ("運営", "資金調達", "マネージャー", "マネジメント", "スタッフ", "新歓")
BANNER_PLAYER_WORDS = ("技術", "怪我", "ポジション", "トレーニング", "栄養", "道具", "用具", "練習", "戦術",
                       "コンディショ", "生活", "メンタル", "基礎スキル", "分析", "部員向け", "体調", "安全",
                       "入部準備", "学生生活", "部活ライフ", "遠征", "合宿")


def banner_kind(category):
    """記事のカテゴリから、記事の終わりに出す就活相談バナーの種類を決める（設計書7章）。
    上から順に見て、どれにも当たらなければ general（結果・記録・観戦・ルール・進路など）。"""
    c = category or ""
    if any(w in c for w in BANNER_CAREER_WORDS):
        return "career"
    if any(w in c for w in BANNER_MANAGE_WORDS):
        return "manage"
    if any(w in c for w in BANNER_PLAYER_WORDS):
        return "player"
    return "general"


def shukatsu_banner(rel, kind):
    """記事末尾の就活相談の画像バナー（PR）。rel はそのページから見たサイトの根元への相対パス。kind は banner_kind() の値。
    チームページの帯は shukatsu_cta_band("shukatsu_cta_band_team") のまま。"""
    pos = f"shukatsu_banner_{kind}"
    return (f'<aside class="shukatsu-banner" data-cta="cv_shukatsu_click" data-position="{pos}" aria-label="PR 就活相談のご案内">'
            f'<a href="{escape(SHUKATSU_BANNER_URL_TMPL.format(kind=kind))}" rel="noopener" '
            + _gtag_onclick("cv_shukatsu_click", pos) + '>'
            f'<picture><source media="(max-width: 600px)" srcset="{rel}assets/shukatsu-banner-{kind}-sp.webp" width="1080" height="720">'
            f'<img src="{rel}assets/shukatsu-banner-{kind}-pc.webp" width="1440" height="360" alt="{escape(SHUKATSU_BANNER_ALT[kind])}" loading="lazy" decoding="async">'
            '</picture></a></aside>')


def tournament_related(label, articles, R, page_html):
    """大会ページ末尾の「関連する読みもの」。リーグに紐づかないので news_key・scope は使わない。"""
    picks = related.for_data_page("match", label, articles, 4, exclude=related.linked_slugs(page_html))
    if not picks:
        return ""
    cards = "".join(article_card(a, R) for a in picks)
    return ('<section class="related-reads"><h2>関連する読みもの</h2>'
            f'<div class="digest">{cards}</div>'
            f'<p class="more"><a href="{R}articles/index.html">読みもの一覧へ →</a></p></section>')


def sticky_bar():
    """スマホ専用の画面下固定バー（2026-09-09決定 C）。768px未満のときのみCSSで表示する。

    チーム/大学ページと記事ページの page() 呼び出しにのみ渡す。閉じた状態は
    CTA_VIEW_SCRIPT側でsessionStorageに保存し、同一セッション中は再表示しない。
    """
    label = f"{SPORT_NAME}部のガクチカ テンプレ＆例文集（無料PDF）"
    return (
        '<div class="sticky-cta" id="sticky-cta" data-cta="cv_gakuchika_click" data-position="sticky">'
        '<span class="pr-tag">PR</span>'
        f'<span class="sticky-cta-text">{escape(label)}</span>'
        f'<a class="cta" href="{escape(GAKUCHIKA_URL)}" target="_blank" rel="noopener sponsored" '
        + _gtag_onclick("cv_gakuchika_click", "sticky") + '>受け取る</a>'
        '<button type="button" class="sticky-cta-close" aria-label="閉じる" '
        'onclick="window.__dismissStickyCta&&window.__dismissStickyCta()">×</button>'
        '</div>'
    )


def support_section():
    """トップページ支援セクション（D4）。応援する/無料で掲載/取材募集の3カード。"""
    cards = [
        ("部活を応援する", "気になる部活の協賛募集を探して支援できます。",
         SPONSOR_SEARCH_URL, "応援できる部活を探す →", "cv_sponsor_click"),
        ("無料で掲載する", "部活の運営者の方へ。遠征費・運営資金の協賛募集を無料で掲載できます。",
         LISTING_LP_URL, "協賛募集を掲載する（無料） →", "cv_listing_click"),
        ("取材を希望する", "取材してほしい部活・エピソードを募集しています。",
         MEDIA_CONTACT_URL, "取材を希望する →", "cv_media_pr_click"),
    ]
    card_html = "".join(
        f'<div class="digest-card support-card"><span class="pr-tag">PR</span>'
        f'<h3>{escape(title)}</h3><p class="note">{escape(desc)}</p>'
        f'<p><a class="cta cta-outline" href="{escape(url)}" target="_blank" rel="noopener sponsored" '
        + _gtag_onclick(event, "support_card") + f'>{escape(label)}</a></p></div>'
        for title, desc, url, label, event in cards)
    return ('<section class="support"><h2>ツナカレと連携しています</h2>'
            '<p class="lead">ラグビーマニアは学生スポーツ支援プラットフォーム'
            '「ツナカレ」と連携し、部活動への応援・掲載・取材の窓口を提供しています。</p>'
            f'<div class="digest">{card_html}</div></section>')


def gakuchika_data_band(kind):
    """データページ（トップ・リーグトップ・順位表・日程・試合）の学生向け帯。1ページに1つ、主データの直後に置く。
    kind: home / league / standings / schedule / match。クリックは cv_gakuchika_click（position=data_<kind>）。"""
    heading = f"{SPORT_NAME}部の学生の方へ"
    sub = "入力は1分。送信後、その場でダウンロードできます。"
    label = f"{SPORT_NAME}部のガクチカ、書き方テンプレ＆例文集（無料PDF）を受け取る"
    return (f'<section class="shukatsu-cta-band data-cta-band" data-cta="cv_gakuchika_click" data-position="data_{kind}">'
            '<span class="pr-tag pr-tag-light">PR</span>'
            f'<p class="shukatsu-cta-band-text"><strong>{escape(heading)}</strong><br>{escape(sub)}</p>'
            f'<a class="cta" href="{escape(GAKUCHIKA_DATA_URL)}" target="_blank" rel="noopener sponsored" '
            + _gtag_onclick("cv_gakuchika_click", f"data_{kind}") + f'>{escape(label)} →</a></section>')


def related_scope(lg):
    """リーグのページに出す関連記事の絞り込み条件（別地域・別方式の記事を出さない）と加点語。"""
    region, group = lg["meta"]["region"], lg["meta"].get("group", "")
    scope = [(region, [r for r in REGION_ORDER if r != region])]
    if group in ("対抗戦", "リーグ戦"):
        scope.append((group, [x for x in ("対抗戦", "リーグ戦") if x != group]))
    grade = re.search(r"\d部|[A-D]グループ|[A-D]リーグ|リーグ[A-D]", lg["meta"]["league"])
    return scope, ([grade.group(0)] if grade else [])


def related_block(kind, label, articles, R, lg, page_html):
    """データページ末尾の「関連する読みもの」。ページにすでにある記事リンクは重複させない。"""
    scope, terms = related_scope(lg)
    picks = related.for_data_page(kind, label, articles, 4, news_key=lg["code"], scope=scope,
                                  terms=terms, exclude=related.linked_slugs(page_html))
    if not picks:
        return ""
    cards = "".join(article_card(a, R) for a in picks)
    return ('<section class="related-reads"><h2>関連する読みもの</h2>'
            f'<div class="digest">{cards}</div>'
            f'<p class="more"><a href="{R}articles/index.html">読みもの一覧へ →</a></p></section>')


def h2h_section(m, matches_by_year):
    pair = [(y, x) for y, x in h2h_list(m["home"], m["away"], matches_by_year)
            if x["id"] != m["id"]]
    if not pair:
        return ""
    a = m["home"]
    wins = sum(1 for _, x in pair if result_mark(x, a) == "○")
    draws = sum(1 for _, x in pair if result_mark(x, a) == "△")
    losses = len(pair) - wins - draws
    rows = "".join(
        f'<tr><td>{y}年</td><td>{date_jp(x["date"]) if x["date"] else "—"}</td>'
        f'<td>{escape(x["home"])} {x["home_score"]} - {x["away_score"]} {escape(x["away"])}</td>'
        f'<td>{badge(result_mark(x, a))}</td></tr>'
        for y, x in pair[:6])
    return ('<section><h2>過去の対戦</h2>'
            f'<p>直近の直接対決は{escape(a)}から見て'
            f'<strong>{wins}勝{draws}分{losses}敗</strong>（過去{len(pair)}試合）。</p>'
            '<div class="tbl"><table><thead><tr><th>年度</th><th>日付</th><th>結果</th>'
            f'<th>{escape(a)}</th></tr></thead><tbody>{rows}</tbody></table></div></section>')


def preview_sections(m, matches, standings):
    body = ""
    rows = ""
    for t in (m["home"], m["away"]):
        e = next((x for x in standings.get(m["category"], []) if x["team"] == t), None)
        if e:
            rows += (f'<tr><td>{escape(t)}</td><td>{e["rank"]}位</td>'
                     f'<td>{e["points"]}</td><td>{e["wins"]}-{e["draws"]}-{e["losses"]}</td>'
                     f'<td>{escape(str(e["goal_diff"]))}</td></tr>')
    if rows:
        body += ('<section><h2>両チームの今季成績</h2>'
                 '<div class="tbl"><table><thead><tr><th>チーム</th><th>順位</th><th>勝点</th>'
                 '<th>勝-分-敗</th><th>得失</th></tr></thead>'
                 f'<tbody>{rows}</tbody></table></div></section>')
    for t in (m["home"], m["away"]):
        rec = recent_results(t, matches)
        if not rec:
            continue
        rows = "".join(
            f'<tr><td>{date_jp(x["date"])}</td><td>{badge(result_mark(x, t))}</td>'
            f'<td>{escape(x["home"])} {x["home_score"]} - {x["away_score"]} {escape(x["away"])}</td></tr>'
            for x in rec)
        body += (f'<section><h2>{escape(t)}の直近の試合</h2>'
                 '<div class="tbl"><table><thead><tr><th>日付</th><th>勝敗</th><th>結果</th></tr></thead>'
                 f'<tbody>{rows}</tbody></table></div></section>')
    return body


# ---------------------------------------------------------------- portal

def build_portal(leagues, articles, meta):
    rel = ""
    total_teams = sum(len(lg["teams"]) for lg in leagues)
    regions_present = [r for r in REGION_ORDER if any(lg["meta"]["region"] == r for lg in leagues)]
    region_kicker = "・".join(regions_present) + "の大学ラグビー"
    body = ('<div class="hero">'
            '<img class="hero-img" src="assets/hero.jpg" alt="" width="1440" height="810">'
            '<div class="hero-text">'
            f'<p class="hero-kicker">{escape(region_kicker)}</p>'
            '<h1>大学ラグビーの試合結果・日程・順位を毎日更新</h1>'
            f'<p class="hero-sub">全{len(leagues)}カテゴリ・{total_teams}チームの結果・順位・過去の対戦データを掲載　|　最終更新 {escape(meta["fetched_at"][:10])}</p>'
            '</div>'
            '</div>')
    for region in REGION_ORDER:
        region_leagues = [lg for lg in leagues if lg["meta"]["region"] == region]
        if not region_leagues:
            continue
        groups = list(dict.fromkeys(lg["meta"]["group"] for lg in region_leagues))
        body += f'<section><h2>{escape(region)}の大学ラグビー</h2>'
        for group in groups:
            cards = ""
            for lg in region_leagues:
                if lg["meta"]["group"] != group:
                    continue
                played = sum(1 for m in league_matches(lg["matches"]) if m["status"] == "played")
                cards += (f'<div class="digest-card"><h3><a href="{lg["code"]}/index.html">'
                          f'{escape(lg["label"])}</a></h3>'
                          f'<p class="cat-line"><span class="cat">チーム {len(lg["teams"])}</span> '
                          f'<span class="cat">消化 {played}/{len(league_matches(lg["matches"]))}試合</span></p></div>')
            if cards:
                if len(groups) > 1:
                    body += f'<h3>{escape(group)}</h3>'
                body += f'<div class="digest">{cards}</div>'
        body += '</section>'
    body += support_section()
    recent = []
    for lg in leagues:
        for m in lg["matches"]:
            if m["status"] == "played" and m["date"]:
                recent.append((m["date"], lg, m))
    recent.sort(key=lambda x: x[0], reverse=True)
    rows = "".join(match_row(m, "", league_label=lg["label"], league_code=lg["code"])
                   for _, lg, m in recent[:10])
    if rows:
        body += ('<section><h2>最新結果</h2>' + match_table(rows, with_league=True)
                 + '</section>')
    if articles:
        body += ('<section><h2>読みもの</h2><div class="digest">'
                 + "".join(article_card(a, rel) for a in articles[:3])
                 + f'</div><p class="more"><a class="cta" href="articles/index.html">読みもの一覧へ →</a></p></section>')
    write_page("", page(rel, "ラグビーマニア | 大学ラグビーの試合結果・順位・データ", body, meta,
                        path="",
                        desc=f"{region_kicker}の試合結果・日程・順位表を毎日更新。過去の対戦データも掲載。"))


# ---------------------------------------------------------------- league pages

def build_league(lg, articles):
    code = lg["code"]
    meta, matches, standings = lg["meta"], lg["matches"], lg["standings"]
    league_name = meta["league"]
    today = related.today_jst().isoformat()

    # ---- league top
    R, L = "../", ""
    sub = league_subnav(lg, L)
    all_matches, matches = matches, league_matches(matches)  # 入替戦は専用の枠に分ける
    played = [m for m in matches if m["status"] == "played"]
    scheduled = [m for m in matches if m["status"] == "scheduled"]
    announcements = [m for m in matches if m["status"] not in ("played", "scheduled")]
    upcoming = [m for m in scheduled if m["date"] and m["date"] >= today][:8]
    awaiting = [m for m in scheduled if m["date"] and m["date"] < today]
    recent = list(reversed([m for m in played if m["date"]]))[:8]

    body = f'<h1>{escape(league_name)}</h1>'
    body += f'<p class="lead">試合結果・日程・順位表を毎日更新。チーム{len(lg["teams"])}・全{len(league_matches(matches))}試合。</p>'
    if recent:
        body += ('<section><h2>最新の試合結果</h2>'
                 + match_table("".join(match_row(m, L) for m in recent))
                 + f'<p class="more"><a class="cta" href="{L}schedule/index.html">全試合の日程・結果 →</a></p></section>')
    if upcoming:
        body += ('<section><h2>今後の試合</h2>'
                 + match_table("".join(match_row(m, L) for m in upcoming)) + '</section>')
    if awaiting:
        body += ('<section><h2>結果反映待ちの試合</h2>'
                 '<p class="note">協会の公表データにまだスコアが入っていない日程（延期の可能性あり）。</p>'
                 + match_table("".join(match_row(m, L) for m in awaiting)) + '</section>')
    body += relegation_section(all_matches, L)
    for block, entries in standings.items():
        if entries:
            body += '<section><h2>順位表</h2>' + standings_asof(lg) + standings_table(block, entries, L) + '</section>'
    o_title, o_desc, o_intro = override_for(f"{code}/", L, R, articles)
    if o_intro:
        body = body.replace('</p>', '</p>' + o_intro, 1)
    body += tournament_note(R, code)
    body += gakuchika_data_band("league")
    body += related_block("league", league_name, articles, R, lg, body)
    write_page(code, page(R, o_title or f'{league_name} 試合結果・日程・順位表 | ラグビーマニア', body, meta,
                          path=f"{code}/",
                          desc=o_desc or f'{league_name}の試合結果・日程・順位表・チーム戦績を毎日更新。',
                          subnav=sub, page_type="league"))

    # ---- schedule / standings / teams
    R, L = "../../", "../"
    sub = league_subnav(lg, L)
    o_title, o_desc, o_intro = override_for(f"{code}/schedule/", L, R, articles)
    body = f'<h1>試合日程・結果</h1><p class="lead">{escape(league_name)}</p>' + o_intro
    upcoming_all = [m for m in scheduled if m["date"] and m["date"] >= today]
    if upcoming_all:
        body += ('<section><h2>今後の試合</h2>'
                 + match_table("".join(match_row(m, L) for m in upcoming_all)) + "</section>")
    body += ('<section><h2>試合結果</h2>'
             + match_table("".join(match_row(m, L) for m in reversed(played))) + "</section>")
    if awaiting:
        body += ('<section><h2>結果反映待ちの試合</h2>'
                 + match_table("".join(match_row(m, L) for m in awaiting)) + "</section>")
    body += relegation_section(all_matches, L)
    undated = [m for m in scheduled if not m["date"]]
    if undated:
        body += '<section><h2>日程未確定</h2>' + match_table("".join(match_row(m,L) for m in undated)) + '</section>'
    if announcements:
        body += '<section><h2>不戦・中止等の公式発表</h2>' + match_table("".join(match_row(m,L) for m in announcements)) + '</section>'
    body += gakuchika_data_band("schedule")
    body += related_block("schedule", league_name, articles, R, lg, body)
    body += contact_cta(R, "schedule")
    write_page(f"{code}/schedule",
               page(R, o_title or f'試合日程・結果 | {league_name} | ラグビーマニア', body, meta,
                    path=f"{code}/schedule/", desc=o_desc or f'{league_name}の全試合日程と結果の一覧。',
                    subnav=sub, page_type="schedule"))

    o_title, o_desc, o_intro = override_for(f"{code}/standings/", L, R, articles)
    body = f'<h1>順位表</h1><p class="lead">{escape(league_name)}</p>' + o_intro
    # 新ブロック（回遊用）は、比較中のページ（holdout）では出さない。期限（holdout.json の until）後は自動で出る
    nav = None if standings_nav.in_holdout(f"/{code}/standings/", related.holdout()) else standings_nav_blocks(lg, L, today)
    first = True
    for block, entries in standings.items():
        if entries:
            body += standings_asof(lg)
            if nav is not None and first:
                body += tournament_note(R, code, page=f"/{code}/standings/", today=today, position=standings_nav.POS_TOURNAMENT)
            first = False
            body += standings_table(block, entries, L)
    body += standings_note(lg)
    if nav is not None:
        body += nav["hoshitori"] + nav["recent"] + nav["switch"] + nav["entry"]
    body += gakuchika_data_band("standings")
    body += related_block("standings", league_name, articles, R, lg, body)
    body += contact_cta(R, "standings")
    write_page(f"{code}/standings",
               page(R, o_title or f'順位表 | {league_name} | ラグビーマニア', body, meta,
                    path=f"{code}/standings/", desc=o_desc or f'{league_name}の順位表。勝点・得失点差を毎日更新。',
                    subnav=sub, page_type="standings"))

    body = f'<h1>チーム一覧</h1><p class="lead">{escape(league_name)}</p>'
    links = "".join(
        f'<li><a href="{L}clubs/{t["slug"]}/index.html">{escape(t["team"])}</a></li>'
        for t in sorted(lg["teams"].values(), key=lambda x: x["team"]))
    body += f'<ul class="team-list">{links}</ul>'
    write_page(f"{code}/teams",
               page(R, f'チーム一覧 | {league_name} | ラグビーマニア', body, meta,
                    path=f"{code}/teams/", desc=f'{league_name}参加全チームの一覧。',
                    subnav=sub, page_type="teams"))

    # ---- club pages
    R, L = "../../../", "../../"
    sub = league_subnav(lg, L)
    for team, info in lg["teams"].items():
        slug, block = info["slug"], info["block"]
        name = club_label(team)
        my_matches = [m for m in all_matches if team in (m["home"], m["away"])]
        my_played = [m for m in my_matches if m["status"] == "played"]
        my_upcoming = [m for m in my_matches if m["status"] == "scheduled"]
        entry = next((e for e in standings.get(block, []) if e["team"] == team), None)

        body = (f'<p class="breadcrumb"><a href="{R}index.html">トップ</a> › '
                f'<a href="{L}index.html">{escape(lg["label"])}</a> › {escape(name)}</p>')
        body += f'<h1>{escape(name)}</h1>'
        body += f'<p><a href="{R}archive/index.html?team={quote(team)}">全年度の成績・過去の対戦を調べる →</a></p>'
        body += f'<p class="lead">{escape(league_name)} 所属。</p>'
        if entry:
            body += ('<section><h2>現在の戦績</h2><div class="stat-row">'
                     f'<div class="stat"><span class="num">{entry["rank"]}</span>位</div>'
                     f'<div class="stat"><span class="num">{entry["points"]}</span>勝ち点</div>'
                     f'<div class="stat"><span class="num">{entry["wins"]}-{entry["draws"]}-{entry["losses"]}</span>勝-分-敗</div>'
                     f'<div class="stat"><span class="num">{escape(str(entry["goal_diff"]))}</span>得失点差</div>'
                     '</div></section>')
        if my_played:
            body += ('<section><h2>試合結果</h2>'
                     + match_table("".join(match_row(m, L) for m in reversed(my_played)))
                     + "</section>")
        if my_upcoming:
            body += ('<section><h2>今後の日程</h2>'
                     + match_table("".join(match_row(m, L) for m in my_upcoming))
                     + "</section>")
        season_rows = ""
        for h in lg["hist"]:
            for hblock, entries in h["standings"].items():
                e = next((x for x in entries if x["team"] == team), None)
                if e:
                    season_rows += (f'<tr><td>{h["year"]}年</td>'
                                    f'<td>{e["rank"]}位</td>'
                                    f'<td>{e["wins"]}-{e["draws"]}-{e["losses"]}</td>'
                                    f'<td>{e["gf"]} - {e["ga"]}</td></tr>')
        if season_rows:
            body += ('<section><h2>年度別成績</h2>'
                     '<div class="tbl"><table><thead><tr><th>年度</th><th>順位</th>'
                     '<th>勝-分-敗</th><th>総得点-総失点</th></tr></thead>'
                     f'<tbody>{season_rows}</tbody></table></div>'
                     '<p class="note">※順位は試合結果から編集部が算出した参考値です。</p></section>')
        # index-lane: 未クロール記事へ該当クラブページから1リンク（2026-10-05）
        lane = [a for a in articles
                if a["slug"] in INDEX_LANE_SEASON_SLUGS
                and a["slug"].rsplit("-", 1)[0].endswith(f"-{slug}")]
        if lane:
            lane_links = "".join(
                f'<li><a href="{R}articles/{a["slug"]}/index.html">{escape(a["title"])}</a></li>'
                for a in lane)
            body += ('<!-- index-lane-link -->'
                     f'<section><h2>過去のシーズン記録</h2><ul>{lane_links}</ul></section>')
        body = add_standings_back_link(body, "team", L, code, f"{code}/clubs/{slug}/")
        body += related_block("team", team, articles, R, lg, body)
        body += contact_cta(R, "team")
        body += contact_feature_cta(R)
        body += sponsor_block()
        body += shukatsu_cta_band("shukatsu_cta_band_team")
        write_page(f"{code}/clubs/{slug}",
                   page(R, f'{name} 試合結果・日程・戦績 | ラグビーマニア', body, meta,
                        path=f"{code}/clubs/{slug}/",
                        desc=f'{name}の試合結果・今後の日程・戦績。{league_name}所属。',
                        subnav=sub, sticky=sticky_bar(), page_type="team"))

    # ---- match pages
    for m in all_matches:
        report = match_report(m, standings, league_name)
        body = (f'<p class="breadcrumb"><a href="{R}index.html">トップ</a> › '
                f'<a href="{L}index.html">{escape(lg["label"])}</a> › '
                f'<a href="{L}schedule/index.html">日程・結果</a></p>')
        body += f'<h1>{escape(match_headline(m))}</h1>'
        body += f'<p class="report">{escape(report)}</p>'
        if m["status"] == "scheduled":
            body += preview_sections(m, all_matches, standings)
        body += h2h_section(m, lg["matches_by_year"])
        d = date_jp(m["date"], with_year=True) if m["date"] else "未定"
        body += ('<div class="tbl"><table class="detail"><tbody>'
                 f'<tr><th>日付</th><td>{d}</td></tr>'
                 f'<tr><th>時間</th><td>{escape(m["time"])}</td></tr>'
                 f'<tr><th>会場</th><td>{escape(m["venue"])}</td></tr>'
                 f'<tr><th>スコア</th><td>{score_str(m)}</td></tr>'
                 + ('<tr><th>区分</th><td>入替戦（' + team_with_tag(m, "home") + ' vs ' + team_with_tag(m, "away") + '）</td></tr>'
                    if is_relegation(m) else '') +
                 '</tbody></table></div>')
        league_slugs = {t["slug"] for t in lg["teams"].values()}  # 入替戦の相手校など、他リーグの校のページは当リーグに無い
        club_links = [f'<a href="{L}clubs/{slug}/index.html">{escape(name)}のページ</a>'
                      for name, slug in ((m["home"], m["home_slug"]), (m["away"], m["away_slug"])) if slug in league_slugs]
        if club_links:
            body += '<p class="links">' + ' / '.join(club_links) + '</p>'
        body = add_standings_back_link(body, "match", L, code, f"{code}/matches/{m['id']}/")
        body += gakuchika_data_band("match")
        body += related_block("match", [m["home"], m["away"]], articles, R, lg, body)
        body += contact_cta(R, "match")
        write_page(f"{code}/matches/{m['id']}",
                   page(R, match_headline(m) + f' | {lg["label"]} | ラグビーマニア', body, meta,
                        path=f"{code}/matches/{m['id']}/", desc=report[:120], og_type="article",
                        extra_head=jsonld_sports_event(m, league_name),
                        subnav=sub, page_type="match"))

    # ---- records
    if lg["has_records"]:
        build_records(lg)


def build_records(lg):
    code, meta = lg["code"], lg["meta"]
    R, L = "../../", "../"
    sub = league_subnav(lg, L)
    all_played = [(y, m) for y, ms in lg["matches_by_year"] for m in ms if m["status"] == "played"]
    total_goals = sum(m["home_score"] + m["away_score"] for _, m in all_played)

    def match_label(m):
        return f'{m["home"]} {m["home_score"]} - {m["away_score"]} {m["away"]}'

    body = (f'<h1>記録室</h1>'
            f'<p class="lead">{escape(lg["label"])} 過去{len(lg["matches_by_year"])}シーズン・'
            f'全{len(all_played)}試合（総得点{total_goals}）のデータから記録を集計しています。</p>')

    high = sorted(all_played, key=lambda ym: ym[1]["home_score"] + ym[1]["away_score"], reverse=True)[:5]
    rows = "".join(
        f'<tr><td>{y}年</td><td>{date_jp(m["date"]) if m["date"] else "—"}</td>'
        f'<td>{escape(match_label(m))}</td><td class="score">{m["home_score"] + m["away_score"]}</td></tr>'
        for y, m in high)
    body += ('<section><h2>最多合計得点試合 TOP5</h2>'
             '<div class="tbl"><table><thead><tr><th>年度</th><th>日付</th>'
             f'<th>試合</th><th>合計</th></tr></thead><tbody>{rows}</tbody></table></div></section>')

    blow = sorted(all_played, key=lambda ym: abs(ym[1]["home_score"] - ym[1]["away_score"]), reverse=True)[:5]
    rows = "".join(
        f'<tr><td>{y}年</td><td>{date_jp(m["date"]) if m["date"] else "—"}</td>'
        f'<td>{escape(match_label(m))}</td><td class="score">{abs(m["home_score"] - m["away_score"])}</td></tr>'
        for y, m in blow)
    body += ('<section><h2>最大得点差試合 TOP5</h2>'
             '<div class="tbl"><table><thead><tr><th>年度</th><th>日付</th>'
             f'<th>試合</th><th>点差</th></tr></thead><tbody>{rows}</tbody></table></div></section>')

    rec: dict[str, dict] = {}
    for _, m in all_played:
        for team, gf, ga in ((m["home"], m["home_score"], m["away_score"]),
                             (m["away"], m["away_score"], m["home_score"])):
            e = rec.setdefault(team, {"games": 0, "wins": 0, "draws": 0, "losses": 0,
                                      "gf": 0, "ga": 0})
            e["games"] += 1
            e["gf"] += gf
            e["ga"] += ga
            if gf > ga:
                e["wins"] += 1
            elif gf == ga:
                e["draws"] += 1
            else:
                e["losses"] += 1
    ranked = sorted(
        ((t, e) for t, e in rec.items() if e["games"] >= 10),
        key=lambda te: te[1]["wins"] / te[1]["games"], reverse=True)[:15]
    rows = ""
    for i, (t, e) in enumerate(ranked, 1):
        name = (f'<a href="{L}clubs/{lg["teams"][t]["slug"]}/index.html">{escape(t)}</a>'
                if t in lg["teams"] else escape(t))
        rows += (f'<tr><td class="rank">{i}</td><td>{name}</td><td>{e["games"]}</td>'
                 f'<td>{e["wins"]}-{e["draws"]}-{e["losses"]}</td>'
                 f'<td><strong>{e["wins"] / e["games"]:.3f}</strong></td>'
                 f'<td>{e["gf"]} - {e["ga"]}</td></tr>')
    if rows:
        body += ('<section><h2>通算勝率ランキング（10試合以上）</h2>'
                 '<div class="tbl"><table><thead><tr><th>#</th><th>チーム</th><th>試合</th>'
                 '<th>勝-分-敗</th><th>勝率</th><th>総得点-総失点</th></tr></thead>'
                 f'<tbody>{rows}</tbody></table></div></section>')

    rows = ""
    for h in lg["hist"]:
        for block, entries in h["standings"].items():
            top = next((e for e in entries if e["rank"] == 1), None)
            if top:
                name = (f'<a href="{L}clubs/{lg["teams"][top["team"]]["slug"]}/index.html">{escape(top["team"])}</a>'
                        if top["team"] in lg["teams"] else escape(top["team"]))
                rows += (f'<tr><td>{h["year"]}年</td><td>{name}</td>'
                         f'<td>{top["wins"]}-{top["draws"]}-{top["losses"]}</td></tr>')
    if rows:
        body += ('<section><h2>年度別優勝</h2>'
                 '<div class="tbl"><table><thead><tr><th>年度</th><th>チーム</th>'
                 f'<th>成績</th></tr></thead><tbody>{rows}</tbody></table></div>'
                 '<p class="note">※順位は試合結果から編集部が算出した参考値です。公式記録は'
                 f'<a href="{escape(meta["source_url"])}">{escape(meta["source"])}</a>をご確認ください。</p></section>')

    rows = "".join(
        f'<tr><td><a href="{L}clubs/{entries[0]["slug"]}/index.html">{escape(entries[0]["team"])}</a></td>'
        f'<td>{entries[0]["points"]}</td></tr>'
        for block, entries in lg["standings"].items() if entries)
    if rows:
        body += ('<section><h2>今シーズンの首位（進行中）</h2>'
                 '<div class="tbl"><table><thead><tr><th>首位</th><th>勝点</th></tr></thead>'
                 f'<tbody>{rows}</tbody></table></div></section>')

    write_page(f"{code}/records",
               page(R, f'記録室（歴代記録・通算成績） | {lg["label"]} | ラグビーマニア', body, meta,
                    path=f"{code}/records/",
                    desc=f'{meta["league"]}の歴代記録。最多得点試合、通算勝率ランキング、年度別優勝を試合データから集計。',
                    subnav=sub))


# ---------------------------------------------------------------- global pages

def build_articles(articles, meta):
    if not articles:
        return
    rel = "../"
    cards = "".join(article_card(a, rel) for a in articles)
    body = ('<h1>読みもの</h1>'
            '<p class="lead">戦術・練習・チーム運営・分析 ― 大学ラグビーの現場で使える知見をまとめています。</p>'
            f'<div class="digest">{cards}</div>')
    write_page("articles",
               page(rel, "読みもの（戦術・練習・チーム運営・分析） | ラグビーマニア", body, meta,
                    path="articles/",
                    desc="大学ラグビーの戦術・練習メニュー・チーム運営・映像分析の実践的なノウハウ記事。",
                    page_type="article_index"))
    rel = "../../"
    glossary_terms = load_glossary_terms()
    for a in articles:
        others = related.pick(a, articles, n=6)
        related_html = "".join(
            f'<li><a href="../{x["slug"]}/index.html">{escape(x["title"])}</a></li>'
            for x in others)
        body = (f'<p class="breadcrumb"><a href="{rel}index.html">トップ</a> › '
                f'<a href="{rel}articles/index.html">読みもの</a> › {escape(a["category"])}</p>')
        body += (f'<p class="cat-line"><span class="cat">{escape(a["category"])}</span>'
                 f' <span class="note">{escape(a["date"])}</span></p>')
        body += f'<h1>{escape(a["title"])}</h1>'
        if a.get("level") == "入門":
            body += '<p class="level-badge">はじめての方向け</p>'
        art_html = md_to_html(a["body"], rel, a["slug"])
        if glossary_terms and a.get("glossary", "").lower() != "off":
            art_html = apply_glossary(art_html, glossary_terms, rel, article=a["slug"], glossary_link=True)
        body += f'<div class="article">{art_html}</div>'
        body += article_cta_band(a)
        body += shukatsu_banner(rel, banner_kind(a.get("category")))
        body += f'<section><h2>あわせて読む</h2><ul>{related_html}</ul></section>'
        jsonld = postprocess.article_jsonld(
            a, site_name="ラグビーマニア", site_url=SITE_BASE, canonical=f'{SITE_BASE}articles/{a["slug"]}/',
            image=f"{SITE_BASE}assets/ogp.png" if (ASSETS / "ogp.png").exists() else None)
        write_page(f"articles/{a['slug']}",
                   page(rel, f'{a["title"]} | ラグビーマニア', body, meta,
                        path=f'articles/{a["slug"]}/', desc=a["description"], og_type="article",
                        extra_head=jsonld + "\n", sticky=sticky_bar(), page_type="article"))


def _glossary_entries():
    """用語辞典ページ用の (分類, id, 用語, 説明, 図slug) 一覧。data/glossary.json（新形式）優先、無ければ content/glossary.json（旧形式）。"""
    terms = load_glossary_terms()
    if terms:
        return [(t.get("category") or "用語", t["id"], t["term"], t["short"], t.get("diagram"))
                for t in terms]
    gfile = ROOT / "content" / "glossary.json"
    if not gfile.exists():
        return []
    return [(t["category"], "", t["term"], t["def"], None)
            for t in json.loads(gfile.read_text(encoding="utf-8"))]


def build_glossary(meta):
    entries = _glossary_entries()
    if not entries:
        return
    rel = "../"
    cats: dict[str, list] = {}
    for e in entries:
        cats.setdefault(e[0], []).append(e)
    body = ('<h1>ラグビー用語辞典</h1>'
            f'<p class="lead">試合観戦や部活動で使われるラグビー用語{len(entries)}語を分野別にまとめました。</p>')
    for cat, items in cats.items():
        rows = ""
        for _, tid, term, desc, diagram in items:
            img = ""
            if diagram:
                size = svg_size(diagram, f"glossary:{tid}")
                wh = f' width="{size[0]}" height="{size[1]}"' if size else ""
                img = (f'<img class="gloss-fig" src="{rel}assets/diagrams/{diagram}.svg" alt="{escape(term)}の図" '
                       f'loading="lazy"{wh}>')
            anchor = f' id="term-{escape(tid)}"' if tid else ""
            rows += f'<tr{anchor}><th>{escape(term)}</th><td>{escape(desc)}{img}</td></tr>'
        body += (f'<section><h2>{escape(cat)}</h2>'
                 f'<div class="tbl"><table class="detail"><tbody>{rows}</tbody></table></div></section>')
    write_page("glossary",
               page(rel, "ラグビー用語辞典（ルール・ポジション・技術用語） | ラグビーマニア", body, meta,
                    path="glossary/",
                    desc="大学ラグビーの用語を分野別に解説。観戦・新入生・保護者向けの用語集。"))


# ---------------------------------------------------------------- contact

CONTACT_FORM_HTML = """<noscript><p class="form-message">このフォームのご利用にはJavaScriptの有効化が必要です。</p></noscript>
<form id="contact-form" class="contact-form">
  <div class="form-row">
    <label for="cf-name">お名前<span class="req">必須</span></label>
    <input type="text" id="cf-name" name="name" required autocomplete="name">
  </div>
  <div class="form-row">
    <label for="cf-affiliation">ご所属</label>
    <input type="text" id="cf-affiliation" name="affiliation" autocomplete="organization">
  </div>
  <div class="form-row">
    <label for="cf-email">メールアドレス<span class="req">必須</span></label>
    <input type="email" id="cf-email" name="email" required autocomplete="email">
  </div>
  <div class="form-row">
    <label for="cf-type">種別<span class="req">必須</span></label>
    <select id="cf-type" name="type" required>
      <option value="">選択してください</option>
      <option value="取材・情報提供">取材・情報提供</option>
      <option value="掲載・広告のご相談">掲載・広告のご相談</option>
      <option value="その他">その他</option>
    </select>
  </div>
  <div class="form-row">
    <label for="cf-body">内容<span class="req">必須</span></label>
    <textarea id="cf-body" name="body" rows="7" required></textarea>
  </div>
  <div class="hp-field" aria-hidden="true">
    <label for="cf-website">ウェブサイト</label>
    <input type="text" id="cf-website" name="website" tabindex="-1" autocomplete="off">
  </div>
  <button type="submit" id="cf-submit" class="cta">送信する</button>
</form>
<p id="cf-message" class="form-message" role="status" aria-live="polite"></p>"""

CONTACT_OFFER_HTML = """<div class="contact-offer">
<h2>部・チームの紹介記事を無料で作成します</h2>
<p>部員・マネージャー・OBOGの方からのご依頼を受け付けています。いただいた情報をもとに編集部が紹介記事を作成し、当サイトに掲載します。費用はかかりません。ご依頼は順次対応します。</p>
<p class="note">下のフォームで種別『取材・情報提供』を選び、大学名・部名と『紹介記事希望』とお書きください。</p>
</div>"""

CONTACT_FORM_JS = """<script>
(function () {
  var form = document.getElementById('contact-form');
  if (!form) return;
  var msg = document.getElementById('cf-message');
  var offerFeature = false;
  try { offerFeature = new URLSearchParams(window.location.search).get('type') === 'feature'; } catch (e) {}
  if (offerFeature) {
    form.type.value = '取材・情報提供';
    if (!form.body.value) { form.body.value = '【紹介記事希望】\\n大学名・部名：\\n'; }
  }
  form.addEventListener('submit', function (ev) {
    ev.preventDefault();
    var payload = {
      mediaKey: '__MEDIA_KEY__',
      name: form.name.value,
      affiliation: form.affiliation.value,
      email: form.email.value,
      type: form.type.value,
      body: form.body.value,
      website: form.website.value
    };
    var elements = form.elements;
    var i;
    for (i = 0; i < elements.length; i++) { elements[i].disabled = true; }
    var submitBtn = document.getElementById('cf-submit');
    var submitLabel = submitBtn ? submitBtn.textContent : '';
    if (submitBtn) { submitBtn.textContent = '送信中…'; }
    msg.textContent = '';
    msg.className = 'form-message';
    fetch('__RELAY_URL__', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify(payload)
    }).then(function (res) {
      return res.json().catch(function () { return { ok: false }; });
    }).then(function (data) {
      if (data && data.ok) {
        if (typeof gtag === 'function') {
          var lead = { form: 'contact', inquiry_type: payload.type };
          if (offerFeature) { lead.offer = 'feature'; }
          gtag('event', 'generate_lead', lead);
        }
        form.style.display = 'none';
        msg.textContent = '送信しました。3営業日以内にご返信します。';
        msg.className = 'form-message form-message-ok';
      } else {
        throw new Error('failed');
      }
    }).catch(function () {
      if (typeof gtag === 'function') { gtag('event', 'contact_submit_error'); }
      msg.textContent = '送信に失敗しました。時間をおいてお試しください。';
      msg.className = 'form-message form-message-error';
      for (i = 0; i < elements.length; i++) { elements[i].disabled = false; }
      if (submitBtn) { submitBtn.textContent = submitLabel; }
    });
  });
})();
</script>"""


def build_contact(meta):
    rel = "../"
    body = ('<h1>お問い合わせ</h1>'
            '<p class="lead">取材・情報提供、掲載・広告のご相談を受け付けています。'
            '3営業日以内にメールでご返信します。</p>')
    body += CONTACT_OFFER_HTML
    body += CONTACT_FORM_HTML
    body += CONTACT_FORM_JS.replace("__MEDIA_KEY__", CONTACT_MEDIA_KEY).replace("__RELAY_URL__", CONTACT_RELAY_URL)
    write_page("contact",
               page(rel, "お問い合わせ | ラグビーマニア", body, meta,
                    path="contact/",
                    desc="ラグビーマニアへの取材・情報提供、掲載・広告のご相談はこちらから。"))


def build_videos(meta):
    vfile = DATA / "videos.json"
    if not vfile.exists():
        return
    rel = "../"
    vids = json.loads(vfile.read_text(encoding="utf-8"))
    if not vids:
        return
    cats: dict[str, list] = {}
    for v in vids:
        cats.setdefault(v["category"], []).append(v)
    body = ('<h1>動画インデックス</h1>'
            '<p class="lead">大学ラグビーの試合映像・配信を公式ソースから探せるリンク集です。</p>')
    for cat, items in cats.items():
        cards = "".join(
            f'<div class="digest-card"><h3><a href="{escape(v["url"])}">{escape(v["title"])}</a></h3>'
            f'<p class="note">{escape(v["note"])}</p>'
            f'<p class="cat-line"><span class="cat">{escape(v["source"])}</span></p></div>'
            for v in items)
        body += f'<h2>{escape(cat)}</h2><div class="digest">{cards}</div>'
    write_page("videos",
               page(rel, "動画インデックス（試合映像・ライブ配信） | ラグビーマニア", body, meta,
                    path="videos/",
                    desc="大学ラグビーの試合映像・ライブ配信を公式ソースから探せるリンク集。"))


DASHBOARD_PATH = "dash-rm-ops"  # 非公開運用ダッシュボード（noindex・sitemap非掲載）


def build_dashboard(leagues, articles, meta):
    from datetime import datetime, timedelta
    rel = "../"
    today = related.today_jst()
    week_ago = (today - timedelta(days=7)).isoformat()

    total_teams = sum(len(lg["teams"]) for lg in leagues)
    total_matches = sum(len(league_matches(lg["matches"])) for lg in leagues)
    total_played = sum(1 for lg in leagues for m in league_matches(lg["matches"]) if m["status"] == "played")
    recent_results = sum(1 for lg in leagues for m in lg["matches"]
                         if m["status"] == "played" and m["date"] and m["date"] >= week_ago)

    body = ('<h1>運営ダッシュボード</h1>'
            f'<p class="lead">ラグビーマニアの定点観測。毎朝の自動更新で最新化されます。'
            f'ビルド: {today.isoformat()} / データ取得: {escape(meta["fetched_at"][:16].replace("T", " "))}</p>')

    body += ('<section><h2>サイト全体</h2><div class="stat-row">'
             f'<div class="stat"><span class="num">{len(_sitemap_paths)}</span>公開ページ</div>'
             f'<div class="stat"><span class="num">{len(leagues)}</span>カテゴリ</div>'
             f'<div class="stat"><span class="num">{total_teams}</span>チーム</div>'
             f'<div class="stat"><span class="num">{total_played}/{total_matches}</span>消化試合</div>'
             f'<div class="stat"><span class="num">{recent_results}</span>直近7日の結果</div>'
             '</div></section>')

    mfile = DATA / "metrics.json"
    if mfile.exists():
        mx = json.loads(mfile.read_text(encoding="utf-8"))
        ga = mx.get("ga", {})
        gsc = mx.get("gsc", {})
        body += (f'<section><h2>リリース後の実績（{escape(mx.get("release_date", ""))}〜）</h2>'
                 '<div class="stat-row">'
                 f'<div class="stat"><span class="num">{ga.get("total_users", "—")}</span>ユーザー</div>'
                 f'<div class="stat"><span class="num">{ga.get("total_pageviews", "—")}</span>ページビュー</div>'
                 f'<div class="stat"><span class="num">{gsc.get("total_clicks", "—")}</span>検索クリック</div>'
                 '</div>'
                 f'<p class="note">最終取得: {escape(mx.get("updated_at", ""))}</p></section>')
    else:
        body += ('<section><h2>リリース後の実績</h2>'
                 '<p class="note">GA4/Search Console 未連携。連携が完了すると数値が表示されます。</p></section>')

    rows = ""
    for lg in leagues:
        played = sum(1 for m in league_matches(lg["matches"]) if m["status"] == "played")
        total = len(league_matches(lg["matches"]))
        pct = round(played / total * 100) if total else 0
        upd = lg["meta"]["source_updated_at"] or "—"
        rows += (f'<tr><td><a href="{rel}{lg["code"]}/index.html">{escape(lg["label"])}</a></td>'
                 f'<td>{len(lg["teams"])}</td><td>{played}/{total}（{pct}%）</td>'
                 f'<td>{escape(upd)}</td></tr>')
    body += ('<section><h2>カテゴリ別の状況</h2>'
             '<div class="tbl"><table><thead><tr><th>カテゴリ</th><th>チーム</th>'
             '<th>消化試合</th><th>取得日</th></tr></thead>'
             f'<tbody>{rows}</tbody></table></div></section>')

    body += ('<section><h2>外部ツール（クリックで開く）</h2><ul>'
             '<li><a href="https://search.google.com/search-console">Search Console</a></li>'
             '<li><a href="https://analytics.google.com/">GA4</a></li>'
             '</ul></section>')

    write_page(DASHBOARD_PATH,
               page(rel, "運営ダッシュボード | ラグビーマニア", body, meta,
                    path=f"{DASHBOARD_PATH}/", desc="運営用の内部ダッシュボード。",
                    sitemap=False))


# ---------------------------------------------------------------- misc output

def write_sitemap_and_robots(articles=(), initial_dates=None):
    """sitemap.xml を書く。lastmod は、ページの中身が変わった日（pipeline/lastmod.py の記録で決める）。"""
    paths = list(dict.fromkeys(_sitemap_paths))
    today = related.today_jst()
    fixed = {}
    for a in articles:
        d = lastmod.article_date(a, today)
        if d:
            fixed[f'articles/{a["slug"]}/'] = d
    dates, stats = lastmod.resolve_with_stats(
        SITE, paths, state_path=DATA / "lastmod.json", today=today, fixed_dates=fixed,
        initial_dates=initial_dates, baseline_url=SITE_BASE + "lastmod.json")
    print(lastmod.summary_line(stats))
    urls = "".join(
        f"<url><loc>{SITE_BASE}{p}</loc><lastmod>{dates[p]}</lastmod></url>"
        for p in paths)
    (SITE / "sitemap.xml").write_text(
        '<?xml version="1.0" encoding="UTF-8"?>'
        '<urlset xmlns="http://www.sitemaps.org/schemas/sitemap/0.9">'
        + urls + "</urlset>", encoding="utf-8")
    (SITE / "robots.txt").write_text(
        f"User-agent: *\nAllow: /\n\nSitemap: {SITE_BASE}sitemap.xml\n", encoding="utf-8")


FAVICON = """<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 64 64">
<rect width="64" height="64" rx="14" fill="#173a2e"/>
<rect x="10" y="40" width="44" height="8" rx="4" fill="#d97706"/>
<text x="32" y="36" font-family="Arial, sans-serif" font-size="26" font-weight="bold"
 fill="#ffffff" text-anchor="middle">RM</text>
</svg>
"""

STYLE = """
:root {
  --navy:#071a33; --navy-2:#1d3a63; --accent:#c8442e; --accent-dark:#9c3220;
  --accent-soft:#fbe9e5; --ink:#0f1f33; --sub:#5b6b7b; --line:#dfe5ec;
  --bg:#f8f8f6; --surface:#fff;
  --win:#15803d; --draw:#b45309; --loss:#b91c1c;
}
* { box-sizing:border-box; }
body { margin:0; font-family:"Hiragino Kaku Gothic ProN","Yu Gothic",Meiryo,sans-serif;
  color:var(--ink); background:var(--bg); line-height:1.7; }
a { color:var(--navy-2); }
a:hover { color:var(--accent-dark); }

.site-header { background:var(--surface); border-bottom:1px solid var(--line); }
.header-inner { max-width:960px; margin:0 auto; padding:.7rem 1rem .5rem;
  display:flex; flex-wrap:wrap; align-items:center; gap:.3rem 1.5rem; }
.brand { display:flex; align-items:baseline; gap:.5rem; font-weight:800;
  color:var(--navy); text-decoration:none; font-size:1.25rem; letter-spacing:.02em; }
.brand-tick { width:.55em; height:.55em; background:var(--accent);
  border-radius:2px; align-self:center; }
.brand-sub { font-size:.6rem; color:var(--accent); font-weight:700; letter-spacing:.15em;
  text-transform:uppercase; }
.global-nav { display:flex; gap:.2rem; overflow-x:auto; margin-left:auto; }
.global-nav a { color:var(--navy); text-decoration:none; font-size:.85rem; font-weight:600;
  padding:.35em .7em; border-radius:6px; white-space:nowrap;
  border-bottom:2px solid transparent; }
.global-nav a:hover { border-bottom-color:var(--accent); }

.league-nav { background:var(--navy); }
.league-nav-inner { max-width:960px; margin:0 auto; padding:.3rem 1rem;
  display:flex; gap:.15rem; align-items:center; overflow-x:auto; }
.league-nav .league-name { color:#fff; font-weight:700; font-size:.85rem;
  margin-right:.6rem; white-space:nowrap; }
.league-nav a { color:#d7e0ea; text-decoration:none; font-size:.8rem;
  padding:.3em .6em; border-radius:6px; white-space:nowrap; }
.league-nav a:hover { background:var(--accent); color:var(--navy); }

.hero { max-width:960px; margin:0 auto; padding:1.6rem 1rem 0; }
.hero-img { width:100%; height:auto; display:block; border-radius:12px; margin-bottom:1.1rem; }
.hero-text { padding-bottom:1.8rem; }
.hero-kicker { color:var(--accent); font-weight:700; font-size:.85rem;
  letter-spacing:.2em; text-transform:uppercase; margin:0 0 .4rem; }
.hero h1 { font-size:1.5rem; line-height:1.45; margin:0 0 .6rem; color:var(--navy);
  font-weight:900; }
.hero-sub { color:var(--sub); font-size:.85rem; margin:0; }

main { max-width:960px; margin:0 auto; padding:0 1rem 3rem; }
h1 { font-size:1.35rem; line-height:1.45; }
h2 { font-size:1.08rem; border-left:4px solid var(--accent); padding-left:.55em;
  margin-top:2.4em; color:var(--navy); }
h3 { font-size:.95rem; margin-top:1.6em; }

.tbl { overflow-x:auto; background:var(--surface); border:1px solid var(--line);
  border-radius:12px; box-shadow:0 1px 3px rgba(7,26,51,.06); }
table { width:100%; border-collapse:collapse; font-size:.85rem; }
th, td { border-bottom:1px solid var(--line); padding:.5em .7em; text-align:left;
  white-space:nowrap; }
tbody tr:last-child td { border-bottom:none; }
thead th { background:var(--navy); color:#fff; font-weight:600; font-size:.78rem; }
tbody tr:nth-child(even) { background:var(--bg); }
tbody tr:hover { background:var(--accent-soft); }
td.score { font-weight:700; color:var(--navy); }
td.venue { color:var(--sub); font-size:.78rem; max-width:16em; overflow:hidden;
  text-overflow:ellipsis; }
td.rank { font-weight:700; text-align:center; }
/* 全国大会ページの表: 日付・対戦・スコアをスマホの最初の画面に収める（対戦は折り返す） */
.tour th, .tour td { padding:.5em .45em; }
.tour td.when { white-space:nowrap; line-height:1.4; }
.tour td.vs { white-space:normal; min-width:9em; }
.tour td.score { white-space:normal; min-width:4.2em; }
.tour td.stage { white-space:normal; min-width:8em; }
.tour-st td:nth-child(2) { white-space:normal; min-width:7em; }
.cat { background:var(--accent-soft); color:var(--navy-2); font-size:.72rem; font-weight:700;
  padding:.15em .5em; border-radius:999px; }
table.detail th { background:#eef2f6; color:var(--ink); width:9em; white-space:normal; }
table.detail td { white-space:normal; }

.mk { font-weight:700; }
.mk-w { color:var(--win); }
.mk-d { color:var(--draw); }
.mk-l { color:var(--loss); }

.breadcrumb { font-size:.8rem; color:var(--sub); margin-top:1rem; }
.breadcrumb a { color:var(--sub); }
.lead { color:var(--sub); }
.note { color:var(--sub); font-size:.8rem; }
.contact-cta { margin:1.4rem 0 .6rem; padding:.55rem .8rem; border:1px solid var(--line); border-radius:6px; font-size:.8rem; color:var(--sub); }
.contact-cta a { margin-left:.5em; white-space:nowrap; }
.contact-offer { margin:1.2rem 0; padding:.7rem .9rem; border:1px solid var(--line); border-radius:6px; font-size:.9rem; }
.contact-offer h2 { font-size:1rem; margin:0 0 .4rem; }
.contact-offer p { margin:.3rem 0; }
.more { margin:.9rem 0 0; }
.cta { display:inline-block; background:var(--accent); color:var(--navy); font-weight:700;
  font-size:.85rem; text-decoration:none; padding:.5em 1.1em; border-radius:8px; }
.cta:hover { background:var(--accent-dark); color:#fff; }
.cta-outline { background:transparent; color:var(--navy-2); border:1.5px solid var(--navy-2); }
.cta-outline:hover { background:var(--navy-2); color:#fff; }
.pr-tag { display:inline-block; background:#8a8f8c; color:#fff; font-size:.62rem;
  font-weight:800; letter-spacing:.05em; padding:.1em .45em; border-radius:4px;
  margin-right:.4em; vertical-align:.1em; }
.cta .pr-tag, .cta-outline .pr-tag { background:rgba(255,255,255,.25); }
.cta-outline .pr-tag { background:rgba(29,58,99,.12); color:var(--navy-2); }

.stat-row { display:flex; gap:.8rem; flex-wrap:wrap; }
.stat { background:var(--surface); border:1px solid var(--line); border-radius:12px;
  padding:.7rem 1.1rem; font-size:.75rem; color:var(--sub); min-width:100px;
  text-align:center; box-shadow:0 1px 3px rgba(7,26,51,.06); }
.stat .num { display:block; font-size:1.35rem; font-weight:800; color:var(--navy); }

.report { background:var(--surface); border:1px solid var(--line);
  border-left:4px solid var(--accent); border-radius:12px; padding:1rem 1.2rem;
  box-shadow:0 1px 3px rgba(7,26,51,.06); }

.digest { display:grid; grid-template-columns:repeat(auto-fill, minmax(260px, 1fr));
  gap:1rem; }
.digest-card { background:var(--surface); border:1px solid var(--line);
  border-radius:12px; padding:.9rem 1rem 1rem; box-shadow:0 1px 3px rgba(7,26,51,.06); }
.digest-card h3 { margin:.1em 0 .6em; }
.digest-card h3 a { text-decoration:none; color:var(--navy); }
.digest-card h3 a:hover { color:var(--accent-dark); }
.digest-card .tbl { border:none; box-shadow:none; }
.team-list { list-style:none; margin:0; padding:0; columns:2; font-size:.9rem; }
.team-list li { margin:.25em 0; break-inside:avoid; }

.sponsor p { margin:.6rem 0; }
.standings-entry-row { margin:.8rem 0; }
.standings-entry-row p { margin:.3rem 0; }
.hoshitori-table td { text-align:center; line-height:1.5; }
.hoshitori-table th[scope="row"] { position:sticky; left:0; background:var(--surface); z-index:1; }
.hoshitori-table thead th:first-child { position:sticky; left:0; z-index:2; }
.hoshitori-table tbody tr:nth-child(even) th[scope="row"] { background:var(--bg); }
.hoshitori-table tbody tr:hover th[scope="row"] { background:var(--accent-soft); }
.standings-recent ul { margin:.3rem 0 .8rem; padding-left:1.2rem; }
.support-card { text-align:left; }
.support-card h3 { margin:.5em 0 .4em; }
.article-cta { background:var(--surface); border:1px solid var(--line);
  border-left:4px solid var(--navy-2); border-radius:12px; padding:1rem 1.2rem;
  margin-top:2.4em; box-shadow:0 1px 3px rgba(7,26,51,.06); }
.article-cta p:first-child { font-weight:700; margin-top:0; }

.shukatsu-cta-band { display:flex; flex-wrap:wrap; align-items:center; gap:.6rem 1.2rem;
  background:var(--navy); border-radius:12px; padding:1.1rem 1.3rem; margin-top:1.6rem; }
.shukatsu-cta-band-text { margin:0; font-size:.85rem; flex:1 1 220px; color:#fff; }
.shukatsu-banner{max-width:720px;margin:1.6rem auto 0}
.shukatsu-banner a{display:block;border-radius:8px}
.shukatsu-banner a:focus-visible{outline:3px solid #0a7f4f;outline-offset:3px}
.shukatsu-banner img{display:block;width:100%;height:auto;border-radius:8px}
.shukatsu-banner a:hover img{opacity:.92}
@media (max-width:600px){.shukatsu-banner{max-width:none}}
.pr-tag-light { background:var(--accent); color:var(--navy); }
.data-cta-band { padding:.8rem 1.1rem; margin:1.4rem 0 0; }
.data-cta-band .cta { max-width:100%; }
.related-reads .digest-card h3 { font-size:.9rem; }

.cat-line { font-size:.8rem; margin:.4rem 0; }
.article { background:var(--surface); border:1px solid var(--line); border-radius:12px;
  padding:1.4rem 1.6rem 1.6rem; box-shadow:0 1px 3px rgba(7,26,51,.06); }
.article h2 { margin-top:1.8em; }
.article h2:first-child { margin-top:.4em; }
.article li { margin:.3em 0; }

.site-footer { background:var(--navy); color:#9fb2c8; font-size:.75rem;
  margin-top:3rem; }
.footer-inner { max-width:960px; margin:0 auto; padding:1.4rem 1rem 2rem; }
.footer-brand { color:#fff; font-weight:800; font-size:.95rem; margin:0 0 .3rem; }
.footer-nav { display:flex; gap:1rem; margin:.2rem 0 .8rem; }
.footer-nav a { color:#c3d1e0; text-decoration:none; }
.site-footer a { color:#c3d1e0; }

.contact-form { max-width:32rem; margin-top:1.2rem; }
.form-row { margin-bottom:1.1rem; display:flex; flex-direction:column; gap:.35rem; }
.form-row label { font-weight:700; font-size:.85rem; color:var(--navy); }
.form-row .req { display:inline-block; margin-left:.4em; font-size:.68rem; font-weight:700;
  color:#fff; background:var(--accent-dark); border-radius:4px; padding:.05em .4em; vertical-align:middle; }
.form-row input, .form-row select, .form-row textarea {
  font:inherit; padding:.55em .7em; border:1px solid var(--line); border-radius:8px;
  background:var(--surface); color:var(--ink); width:100%; }
.form-row textarea { resize:vertical; }
.form-row input:focus, .form-row select:focus, .form-row textarea:focus {
  outline:2px solid var(--accent); outline-offset:1px; }
.hp-field { position:absolute; left:-9999px; top:-9999px; width:1px; height:1px; overflow:hidden; }
button.cta { border:none; font:inherit; cursor:pointer; }
button.cta:disabled { opacity:.55; cursor:default; }
.form-message { margin-top:1rem; font-weight:700; }
.form-message-ok { color:var(--win, #15803d); }
.form-message-error { color:var(--loss, #b91c1c); }

.sticky-cta { display:none; }
@media (max-width:767px) {
  body.has-sticky-cta { padding-bottom:3.8rem; }
  .sticky-cta { display:flex; align-items:center; gap:.5rem; position:fixed;
    left:0; right:0; bottom:0; z-index:60; background:var(--surface);
    border-top:1px solid var(--line); padding:.55em .7em;
    box-shadow:0 -2px 10px rgba(7,26,51,.15); }
  .sticky-cta-text { flex:1 1 auto; font-size:.72rem; font-weight:700; color:var(--ink); }
  .sticky-cta .cta { flex-shrink:0; padding:.45em .9em; font-size:.78rem; white-space:nowrap; }
  .sticky-cta-close { flex-shrink:0; background:none; border:none; font-size:1.15rem;
    color:var(--sub); cursor:pointer; }
}
"""


def build_legacy_team_pages(leagues):
    legacy_path = DATA / 'legacy-team-urls.json'
    if not legacy_path.exists():
        return
    for item in json.loads(legacy_path.read_text(encoding='utf8')):
        path = f"{item['code']}/clubs/{item['slug']}"
        if (SITE/path/'index.html').exists():
            continue
        lg = next((lg for lg in leagues if lg['code']==item['code']), None)
        if lg is None:
            continue
        team = item['team']
        body = f'<h1>{escape(team)}の過去の記録</h1><p>このURLは過去の所属リーグのページです。年度ごとの所属・対戦記録はデータベースでご確認ください。</p><p><a class="cta" href="../../../archive/index.html?team={quote(team)}">{escape(team)}の全年度の記録を見る →</a></p>'
        write_page(path,page('../../../',f'{team}の過去の記録 | ラグビーマニア',body,lg['meta'],path=path+'/'))


def main():
    initial_dates = lastmod.read_sitemap_dates(SITE / "sitemap.xml", SITE_BASE)
    if SITE.exists():
        shutil.rmtree(SITE)
    SITE.mkdir(parents=True)
    _sitemap_paths.clear()

    leagues = load_leagues()
    articles = load_articles()
    if not leagues:
        raise SystemExit("リーグデータがありません（fetch_rugby.pyを先に実行）")
    global_meta = dict(leagues[0]["meta"])
    global_meta["fetched_at"] = max(lg["meta"]["fetched_at"] for lg in leagues)
    global_meta["source_updated_at"] = max(lg["meta"]["source_updated_at"] for lg in leagues)
    seen_sources: dict[str, str] = {}
    for lg in leagues:
        seen_sources.setdefault(lg["meta"]["source"], lg["meta"]["source_url"])
    global_meta["sources"] = [{"label": k, "url": v} for k, v in seen_sources.items()]

    (SITE / "style.css").write_text(STYLE, encoding="utf-8")
    (SITE / "assets").mkdir()
    (SITE / "assets" / "favicon.svg").write_text(FAVICON, encoding="utf-8")
    if ASSETS.exists():
        for f in ASSETS.iterdir():
            if f.is_dir():
                shutil.copytree(f, SITE / "assets" / f.name)
            else:
                shutil.copy(f, SITE / "assets" / f.name)

    import clubhouse, sys
    load_tournaments(leagues)
    _standings_leagues[:] = [lg for lg in leagues if not lg["meta"].get("archive_only")]
    clubhouse.build(sys.modules[__name__], leagues, articles, global_meta)
    for lg in leagues:
        if not lg["meta"].get("archive_only"):
            build_league(lg, articles)
    build_legacy_team_pages(leagues)
    build_tournaments(articles, global_meta)
    build_articles(articles, global_meta)
    build_videos(global_meta)
    build_glossary(global_meta)
    build_contact(global_meta)
    build_dashboard([lg for lg in leagues if not lg["meta"].get("archive_only")], articles, global_meta)
    postprocess.run(SITE, site_base=SITE_BASE)
    write_sitemap_and_robots(articles, initial_dates)
    if articles:
        print(related.report(articles))

    print(f"OK: {len(_sitemap_paths)} pages ({len(leagues)} leagues) in {SITE}")


if __name__ == "__main__":
    main()
