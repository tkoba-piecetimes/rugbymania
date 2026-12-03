# -*- coding: utf-8 -*-
"""協会公式の順位表（関東=星取表、関西=リーグ順位表）を読み取り、自前の集計に重ねる。

順位と勝点は公式の値を使い、試合数・勝分敗・得失は試合結果からの集計を使う
（関西は公式の試合数・勝分敗も使う）。公式の表が取れない・校名や校数が合わない・
試合結果と食い違うときは None を返し、呼び出し側は計算値のままにする。
"""
import re

from html_tables import text

SHEET_ROW_RE = re.compile(r'<tr\b[^>]*>(.*?)</tr>', re.S | re.I)
SHEET_CELL_RE = re.compile(r'<(t[dh])\b([^>]*)>(.*?)</\1>', re.S | re.I)
SCORE_CELL_RE = re.compile(r'\d+\s*-\s*\d+')
KANSAI_SECTION_RE = re.compile(
    r'<section class="league-standings-section" data-standings-league="([a-z0-9]+)"[^>]*>(.*?)</section>', re.S)
KANSAI_CELL_RE = re.compile(r'<td class="col-([a-z]+)">(.*?)</td>', re.S)


def _int(value):
    value = text(value)
    return int(value) if re.fullmatch(r'\d+', value) else None


def parse_kanto_sheet(html: str) -> dict | None:
    """星取表（table.scoresheet）から [{team, points, rank}] と、表に載る消化済み試合数を返す。"""
    m = re.search(r'<table\b[^>]*class="[^"]*scoresheet[^"]*"[^>]*>(.*?)</table>', html, re.S | re.I)
    if not m:
        return None
    rows, scored_cells = [], 0
    for row in SHEET_ROW_RE.findall(m.group(1)):
        cells = SHEET_CELL_RE.findall(row)
        if not cells or cells[0][0].lower() != 'th' or 'points' in cells[0][1]:
            continue
        points = rank = None
        for tag, attrs, val in cells[1:]:
            if 'class="points"' in attrs and tag.lower() == 'td':
                points = _int(val)
            elif 'class="rank"' in attrs and tag.lower() == 'td':
                rank = _int(val)
            elif SCORE_CELL_RE.search(text(val)):
                scored_cells += 1
        team = text(cells[0][2])
        if team and (points is not None or rank is not None):
            rows.append({"team": team, "points": points, "rank": rank})
    return {"rows": rows, "played": scored_cells // 2} if rows else None


def parse_kansai_standings(html: str) -> dict[str, dict]:
    """リーグ順位表 → {リーグ記号: {"rows": [{team, rank, games, wins, draws, losses, points}]}}。"""
    out = {}
    for key, body in KANSAI_SECTION_RE.findall(html):
        rows = []
        for tr in re.findall(r'<tr>(.*?)</tr>', body, re.S):
            cells = {k: text(v) for k, v in KANSAI_CELL_RE.findall(tr)}
            if "name" not in cells:
                continue
            rows.append({"team": cells["name"], "rank": _int(cells.get("rank", "")),
                         "games": _int(cells.get("played", "")), "wins": _int(cells.get("win", "")),
                         "draws": _int(cells.get("draw", "")), "losses": _int(cells.get("loss", "")),
                         "points": _int(cells.get("points", ""))})
        if rows:
            out[key] = {"rows": rows, "played": sum(r["games"] or 0 for r in rows) // 2}
    return out


def apply_official(computed: dict, official: dict | None, slug_for, played_matches: int, teams: dict):
    """計算値の順位表に公式の順位・勝点を重ねる。使えないときは None。

    teams は当リーグの全チーム（build_teams の結果）。公式の校の集合がこれと一致し、
    順位・勝点がすべて整数のときに採用する。公式の消化試合数が試合結果より少ない
    （公式の更新待ち）・多い（結果の取り込み待ち）ときも公式を使い、
    戻り値の "official_played" と "result_played" で差を呼び出し側に伝える。
    """
    if not official or not official.get("rows"):
        return None
    rows = official["rows"]
    if any(r["rank"] is None or r["points"] is None for r in rows):
        return None
    by_slug = {slug_for(r["team"]): r for r in rows}
    if len(by_slug) != len(rows) or set(by_slug) != {t["slug"] for t in teams.values()}:
        return None
    mine = {e["slug"]: e for e in computed.get("総合", [])}
    entries = []
    for slug, r in by_slug.items():
        e = dict(mine.get(slug) or {"team": r["team"], "slug": slug, "points": 0, "games": 0, "wins": 0,
                                    "draws": 0, "losses": 0, "gf": 0, "ga": 0, "goal_diff": "0", "goals_for": 0})
        e["rank"], e["points"] = r["rank"], r["points"]
        if r.get("games") is not None and None not in (r["wins"], r["draws"], r["losses"]):
            e["games"], e["wins"], e["draws"], e["losses"] = r["games"], r["wins"], r["draws"], r["losses"]
        entries.append(e)
    entries.sort(key=lambda e: (e["rank"], mine.get(e["slug"], {}).get("rank", 99)))
    return {"総合": entries}, {"standings_official_played": official.get("played"),
                              "standings_result_played": played_matches}
