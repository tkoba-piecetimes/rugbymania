# -*- coding: utf-8 -*-
"""関東ラグビーフットボール協会（rugby.or.jp）から大学ラグビーの日程・結果・順位を取得し、
data/leagues/<code>/ に正規化JSONとして保存する（当シーズン）。
過去シーズンは data/leagues/<code>/history/<year>.json に保存する。

データ出典: 関東ラグビーフットボール協会 (https://www.rugby.or.jp/)
カテゴリのURL数値IDは年度ごとに変わるため、毎回シーズントップページから動的に解決する。
"""
import json
import re
import sys
from datetime import date, datetime, timedelta, timezone
from pathlib import Path

from common import fetch, match_date_iso, compute_standings, build_teams, league_matches
from official_standings import parse_kanto_sheet, apply_official
from team_slugs import slug_for

BASE = "https://www.rugby.or.jp"
CURRENT_SEASON = 2026        # 表示中の「現シーズン」（開幕直後で薄いことがある）
HISTORY_SEASONS = [2025, 2024, 2023, 2022, 2021]
DATA_DIR = Path(__file__).resolve().parent.parent / "data" / "leagues"

# (大分類, 小分類) -> (リーグコード, 表示名)
# 対抗戦A/B・リーグ戦1/2部はHTML掲載。リーグ戦3部以下はPDF配布のみで
# 構造化データが取れないため対象外（data/rugby-sources.md参照）。
TARGET_CATEGORIES = {
    ("関東大学対抗戦", "Aグループ"): ("kanto-taiko-a", "関東大学対抗戦Aグループ"),
    ("関東大学対抗戦", "Bグループ"): ("kanto-taiko-b", "関東大学対抗戦Bグループ"),
    ("関東大学リーグ戦", "1部"): ("kanto-league-1", "関東大学リーグ戦1部"),
    ("関東大学リーグ戦", "2部"): ("kanto-league-2", "関東大学リーグ戦2部"),
}

# 入替戦のページ -> 表示先の上位リーグ。順位・試合数・結果まとめには入れず、上位リーグの
# 「入替戦」の枠に出す。対戦校が確定するまで（"対抗戦Aグループ 7位" 等の枠のまま）は取り込まない。
RELEGATION_CATEGORIES = {
    ("関東大学対抗戦", "A・Bグループ入替戦"): "kanto-taiko-a",
    ("関東大学リーグ戦", "1部・2部入替戦"): "kanto-league-1",
}
RELEGATION_SUFFIX = ":relegation"

CATEGORY_BLOCK_RE = re.compile(
    r"<li><span>([^<]+)</span>\s*<ul>(.*?)</ul>\s*</li>", re.DOTALL)
SUBLINK_RE = re.compile(r'<a href="/univ/result/(\d+)/">([^<]+)</a>')
DATE_BLOCK_RE = re.compile(
    r'<h3 class="middle">(\d{1,2})月(\d{1,2})日[^<]*</h3>\s*'
    r'<ul class="gameSche">(.*?)</ul>', re.DOTALL)
MATCH_RE = re.compile(
    r'<li>\s*<div class="kotime">([^<]*)</div>\s*'
    r'<div class="team( win)?">([^<]*)</div>\s*'
    r'<div class="result">.*?'
    r'(?:<span>(\d+)</span><span>-</span><span>(\d+)</span>|<div class="score">-</div>)'
    r'.*?'
    r'<div class="team( win)?">([^<]*)</div>\s*'
    r'<div class="stadium">([^<]*)</div>',
    re.DOTALL)


def discover_categories(season_year: int) -> dict[str, dict]:
    """シーズントップページから対象カテゴリのIDを動的に解決する。"""
    html = fetch(f"{BASE}/univ/result/nendo-{season_year}/")
    found = {}
    for major, block in CATEGORY_BLOCK_RE.findall(html):
        for cat_id, minor in SUBLINK_RE.findall(block):
            key = (major.strip(), minor.strip())
            if key in TARGET_CATEGORIES:
                code, label = TARGET_CATEGORIES[key]
                found[code] = {"id": cat_id, "label": label}
            elif key in RELEGATION_CATEGORIES:
                found[RELEGATION_CATEGORIES[key] + RELEGATION_SUFFIX] = {"id": cat_id, "label": minor.strip()}
    return found


TEAM_TAG_RE = re.compile(r'\s*[（(]([^）)]*位[^）)]*)[）)]')


def split_team(raw: str) -> tuple[str, str]:
    """"法政大 （1部7位）" -> ("法政大", "1部7位")。入替戦では校名の後ろに所属と順位が付く。"""
    tag = TEAM_TAG_RE.search(raw)
    return TEAM_TAG_RE.sub('', raw).strip(), tag.group(1).strip() if tag else ''


def parse_matches(html: str, category_label: str, season_start_year: int) -> list[dict]:
    from html_tables import text, score
    matches=[]
    for mo,dd,block in DATE_BLOCK_RE.findall(html):
        d=match_date_iso(int(mo),int(dd),season_start_year)
        for item in re.findall(r'<li\b[^>]*>(.*?)</li>',block,re.S):
            teams=re.findall(r'<div class="team(?: win)?">(.*?)</div>',item,re.S)
            if len(teams)!=2:continue
            (home,home_tag),(away,away_tag)=(split_team(text(t)) for t in teams)
            ko=re.search(r'<div class="kotime">(.*?)</div>',item,re.S)
            venue=re.search(r'<div class="stadium">(.*?)</div>',item,re.S)
            field=re.search(r'<div class="score">(.*?)</div>',item,re.S)
            if field is None:
                field=re.search(r'<span class="noscore">(.*?)</span>',item,re.S)
            if field is None:raise ValueError('Missing score field')
            hs,as_,status,note=score(field[1])
            memo=re.search(r'<div class="memo">(.*?)</div>',item,re.S)
            if memo and any(w in text(memo[1]) for w in ('中止','棄権','不戦','延期')):
                hs,as_,status,note=score(memo[1])
            matches.append(dict(id=f'{d}-{slug_for(home)}-vs-{slug_for(away)}',date=d,time=text(ko[1]) if ko else '未定',
                category=category_label,home=home,away=away,home_slug=slug_for(home),away_slug=slug_for(away),
                venue=text(venue[1]) if venue else '未定',status=status,home_score=hs,away_score=as_,note=note,
                **({'home_tag':home_tag} if home_tag else {}),**({'away_tag':away_tag} if away_tag else {})))
    return matches


def parse_relegation(html: str, upper_label: str, season_start_year: int, source_url: str) -> list[dict]:
    """入替戦ページの試合。対戦校が確定した試合だけを、上位リーグの入替戦として返す。"""
    out = []
    for m in parse_matches(html, upper_label, season_start_year):
        if not all(re.search(r'大(学)?$', name) for name in (m["home"], m["away"])):
            continue  # "対抗戦Aグループ 7位" のように校名が未確定の枠
        m.update(stage="入替戦", relegation=True, source_url=source_url)
        out.append(m)
    return out


SHEET_LINK_RE = re.compile(r'href="/univ/sheet/(\d+)/"')
JST = timezone(timedelta(hours=9))


def official_standings(html: str, matches: list[dict], computed: dict, teams: dict):
    """カテゴリページ内の星取表リンクをたどり、公式の順位・勝点を重ねる。取れなければ None。"""
    link = SHEET_LINK_RE.search(html)
    if not link:
        return None
    url = f"{BASE}/univ/sheet/{link.group(1)}/"
    try:
        sheet = parse_kanto_sheet(fetch(url))
    except Exception as exc:  # 取得失敗は計算値に戻す
        print(f"[warn] 星取表の取得に失敗（計算値を使用）: {url} ({exc})", file=sys.stderr)
        return None
    played = sum(1 for m in league_matches(matches) if m["status"] == "played")
    applied = apply_official(computed, sheet, slug_for, played, teams)
    if applied is None:
        print(f"[warn] 星取表の校名・校数・順位が合わない（計算値を使用）: {url}", file=sys.stderr)
        return None
    return applied[0], url, applied[1]


def fetch_season(season_year: int) -> dict[str, dict]:
    """1シーズン分、全カテゴリの matches/standings/teams/meta をまとめて返す。
    当シーズンは星取表の公式の順位・勝点を使い、取れないときは計算値にする。"""
    categories = discover_categories(season_year)
    result = {}
    relegation = {c: i for c, i in categories.items() if c.endswith(RELEGATION_SUFFIX)}
    for code, info in categories.items():
        if code in relegation:
            continue
        html = fetch(f"{BASE}/univ/result/{info['id']}/")
        matches = parse_matches(html, info["label"], season_year)
        if not matches:
            continue
        for match in matches:
            match["source_url"] = f"{BASE}/univ/result/{info['id']}/"
        teams = build_teams(matches, slug_for)
        standings = compute_standings(matches, slug_for)
        entry = {
            "matches": matches,
            "standings": standings,
            "teams": teams,
            "label": info["label"],
            "source_url": f"{BASE}/univ/result/{info['id']}/",
        }
        official = official_standings(html, matches, standings, teams) if season_year == CURRENT_SEASON else None
        if official:
            entry["standings"] = official[0]
            entry["standings_kind"] = "official"
            entry["standings_source_url"] = official[1]
            entry["standings_asof"] = datetime.now(JST).date().isoformat()
            entry.update(official[2])
        result[code] = entry
    if len(result)!=len(TARGET_CATEGORIES):
        raise ValueError(f"{season_year}: incomplete league import")
    if season_year == CURRENT_SEASON:
        for key, info in relegation.items():
            upper = result[key[:-len(RELEGATION_SUFFIX)]]
            url = f"{BASE}/univ/result/{info['id']}/"
            try:
                extra = parse_relegation(fetch(url), upper["label"], season_year, url)
            except Exception as exc:  # 入替戦の取得失敗でリーグ本体の取り込みは止めない
                print(f"[warn] 入替戦の取得に失敗: {url} ({exc})", file=sys.stderr)
                continue
            upper["matches"] = sorted(upper["matches"] + extra, key=lambda m: (m["date"] or "9999", m["time"]))
    return result


def main() -> None:
    from season_sync import sync
    sync(fetch_season, [CURRENT_SEASON] + HISTORY_SEASONS, CURRENT_SEASON, "関東", "関東ラグビーフットボール協会")


if __name__ == "__main__":
    main()
