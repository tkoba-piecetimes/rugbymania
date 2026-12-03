# -*- coding: utf-8 -*-
"""関西ラグビーフットボール協会（rugby-kansai.or.jp）から大学ラグビーの日程・結果・
順位を取得し、data/leagues/<code>/ に正規化JSONとして保存する。

データ出典: 関西ラグビーフットボール協会 (https://rugby-kansai.or.jp/)
対象: 関西大学Aリーグ・Bリーグ・Cリーグ（C1のみ。C2A/C2Bは下位ブロックのため対象外）。
年度別ページが `/gameuniversity`（当年度）`/gameuniversity{year}`（過去年度）として
固定URLで存在するため、rugby.or.jpと違い動的なID解決は不要。
試合は節ごとの日程グリッド（class="sche_cont7"）で、スコアは
`<a class="score-link">NN - NN</a>` として埋め込まれている（未消化はプレーンテキスト"vs"）。
"""
import json
import re
from datetime import date, datetime, timedelta, timezone
from pathlib import Path

from common import fetch, match_date_iso, compute_standings, build_teams, league_matches
from official_standings import parse_kansai_standings, apply_official
from team_slugs import slug_for

BASE = "https://rugby-kansai.or.jp"
CURRENT_SEASON = 2026
JST = timezone(timedelta(hours=9))
# 2023年度以前はCSSグリッド（sche_cont7）ではなく旧<table>形式（列構成が別物）で
# 配信されており本パーサーでは非対応のため、取得できる直近2シーズンのみとする。
HISTORY_SEASONS = [2025, 2024, 2023, 2022, 2021]
DATA_DIR = Path(__file__).resolve().parent.parent / "data" / "leagues"

# 見出しテキストの末尾で判定（年度によって先頭にスポンサー名が付くことがあるため）。
# Cリーグ以下はC1/C2の区分が年度によってグリッドが分かれていたり結合されていたり
# 一貫しない（data/rugby-sources.md参照）ため対象外とし、A/Bリーグのみを扱う。
LEAGUE_SUFFIXES = {
    "Aリーグ": ("kansai-a", "関西大学ラグビーAリーグ"),
    "Bリーグ": ("kansai-b", "関西大学ラグビーBリーグ"),
}

# 見出しタグはh4のこともpのこともある（年度・リーグによって揺れる）
HEADING_RE = re.compile(r'<(?:h4|p) class="daiji">([^<]+)</(?:h4|p)>', re.DOTALL)
DATE_RE = re.compile(r"(\d{1,2})月(\d{1,2})日")
MATCH_RE = re.compile(
    r'<div style="background:[^"]*;">([^<]*)</div>'          # 1 節
    r'<div style="background:[^"]*;">([^<]*)</div>'          # 2 日程
    r'<div style="background:[^"]*;">([^<]*)</div>'          # 3 K.O.
    r'<div style="background:[^"]*;">([^<]*)</div>'          # 4 team1
    r'<div style="background:[^"]*;">(vs|<div class="score-cell">.*?</div></div>)</div>'  # 5
    r'<div style="background:[^"]*;">([^<]*)</div>'          # 6 team2
    r'<div style="background:[^"]*;">([^<]*)</div>',         # 7 venue
    re.DOTALL)
# スコアは <a class="score-link"> のことも <span class="score-text"> のことも
# あるため、score-main の中身をテキストとして取り出してから数字を拾う。
SCORE_MAIN_RE = re.compile(r'<div class="score-main"[^>]*>(.*?)</div>', re.DOTALL)
SCORE_NUM_RE = re.compile(r"(\d+)\s*[-－ー−]\s*(\d+)")


def clean(s: str) -> str:
    s = re.sub(r"<[^>]+>", "", s or "")
    return re.sub(r"\s+", " ", s).strip()


def only_first_grid(html: str) -> str:
    """1節に複数の sche_cont7 グリッドが並ぶ場合（例: Cリーグ内のC1・C2）、
    最初のグリッドだけに絞る。"""
    first = html.find('class="sche_cont7"')
    if first == -1:
        return html
    second = html.find('class="sche_cont7"', first + 1)
    return html[first:second] if second != -1 else html[first:]


def season_url(year: int) -> str:
    return f"{BASE}/gameuniversity" if year == CURRENT_SEASON else f"{BASE}/gameuniversity{year}"


def split_sections(html: str) -> dict[str, str]:
    """<h4 class="daiji">見出しごとにHTMLを分割する。"""
    heads = list(HEADING_RE.finditer(html))
    sections = {}
    for i, m in enumerate(heads):
        end = heads[i + 1].start() if i + 1 < len(heads) else len(html)
        sections[m.group(1).strip()] = html[m.end():end]
    return sections


def parse_matches(section_html: str, category_label: str, season_start_year: int) -> list[dict]:
    matches = []
    for round_, nittei, ko, team1, field5, team2, venue in MATCH_RE.findall(section_html):
        team1, team2, venue = team1.strip(), team2.strip(), venue.strip()
        if not team1 or not team2 or "位" in team1 or "位" in team2:
            continue  # 入替戦の未確定枠（"A8位" 等）はスキップ
        dm = DATE_RE.search(nittei)
        if not dm:
            continue  # 日程未定（"未定"）の枠はスキップ
        d_iso = match_date_iso(int(dm.group(1)), int(dm.group(2)), season_start_year)
        main_m = SCORE_MAIN_RE.search(field5)
        sm = SCORE_NUM_RE.search(clean(main_m.group(1))) if main_m else None
        played = bool(sm)
        hs, as_ = (int(sm.group(1)), int(sm.group(2))) if played else (None, None)
        matches.append({
            "id": f"{d_iso or 'tbd'}-{slug_for(team1)}-vs-{slug_for(team2)}",
            "date": d_iso,
            "time": ko.strip() or "未定",
            "category": category_label,
            "home": team1,
            "away": team2,
            "home_slug": slug_for(team1),
            "away_slug": slug_for(team2),
            "venue": venue or "未定",
            "status": "played" if played else "scheduled",
            "home_score": hs,
            "away_score": as_,
            "note": "",
        })
    return matches


def fetch_season(season_year: int) -> dict[str, dict]:
    html = fetch(season_url(season_year))
    return parse_season(html, season_year)


def parse_season(html: str, season_year: int) -> dict[str, dict]:
    import table_kansai
    result = {}
    if table_kansai.has_rows(html):
        # 2026-09リニューアル後の構造（全年度ページ共通）
        url = season_url(season_year)
        grouped = table_kansai.parse_all(html, url)
        official_tables = parse_kansai_standings(html)
        for code, (_, label) in zip(("kansai-a", "kansai-b"), LEAGUE_SUFFIXES.values()):
            matches = grouped.get(table_kansai.LEAGUE_KEYS[code], [])
            for m in matches:
                m["category"] = label
            if matches:
                teams = build_teams(matches, slug_for)
                computed = compute_standings(matches, slug_for)
                result[code] = {"matches": matches, "standings": computed,
                                "teams": teams, "label": label, "source_url": url}
                if season_year == CURRENT_SEASON:
                    played = sum(1 for m in league_matches(matches) if m["status"] == "played")
                    official = apply_official(computed, official_tables.get(table_kansai.LEAGUE_KEYS[code]),
                                              slug_for, played, teams)
                    if official:
                        result[code].update(standings=official[0], standings_kind="official", standings_source_url=url,
                                            standings_asof=datetime.now(JST).date().isoformat(), **official[1])
                    else:
                        print(f"[warn] {code}: 公式の順位表が取れない・校名や校数が合わないため計算値を使用")
        if set(result) != {"kansai-a", "kansai-b"}:
            raise ValueError(f"{season_year}: incomplete league import")
        return result
    sections = split_sections(html)
    for heading, body in sections.items():
        code = label = None
        for suffix, (c, lbl) in LEAGUE_SUFFIXES.items():
            if heading.endswith(suffix):
                code, label = c, lbl
                break
        if code is None:
            continue
        # Cリーグ節にはC1本体の下にC2A/C2Bのグリッドも続くことがあるため、
        # 最初の日程グリッド（=C1）だけに絞る。A/Bはグリッドが1つだけなので影響なし。
        # Preserve all stages of A/B schedules.
        if not re.search(r'class="sche_cont[78]"', body):
            from legacy_kansai import parse
            matches = parse(body, label, season_year, season_url(season_year))
        else:
            from grid_kansai import parse
            matches = parse(body, label, season_year, season_url(season_year))
        for match in matches:
            match.setdefault("source_url", season_url(season_year))
        if not matches:
            continue
        result[code] = {
            "matches": matches,
            "standings": compute_standings(matches, slug_for),
            "teams": build_teams(matches, slug_for),
            "label": label,
            "source_url": season_url(season_year),
        }
    if set(result) != {"kansai-a", "kansai-b"}:
        raise ValueError(f"{season_year}: incomplete league import")
    return result


def main() -> None:
    from season_sync import sync
    sync(fetch_season, [CURRENT_SEASON] + HISTORY_SEASONS, CURRENT_SEASON, "関西", "関西ラグビーフットボール協会")


if __name__ == "__main__":
    main()
