# -*- coding: utf-8 -*-
"""全国大学ラグビーフットボール選手権大会の組み合わせ・日程・結果・出場校を、日本ラグビーフットボール協会（JRFU）の
公式サイトから取得し、data/tournaments/university-championship-2026.json に保存する。

取得先（2ページ）:
  大会ページ https://www.rugby-japan.jp/tournament/8959   … 組み合わせが決まった試合（日時・会場・対戦・スコア）
  大会概要   https://www.rugby-japan.jp/news/54283        … 全ラウンドの日程・会場・キックオフ時刻、出場チーム（確定分）
大会ページには、対戦が決まった試合から順に載る。決まっていない試合は、大会概要の日程表から
日時と会場だけを出し、対戦は「未定」にする（校名を推測で入れない）。

失敗したとき（接続できない・形式が変わった・決まった対戦や結果が前回より減った）は、
既存のJSONを書き換えずに非0で終了する。
ページには最後に取得できた内容と、その確認日時（as_of）が表示される。
"""
import json
import re
import sys
from datetime import datetime, timedelta, timezone
from html import unescape
from pathlib import Path

from common import fetch, report_failure

JST = timezone(timedelta(hours=9))
TOURNAMENT_URL = "https://www.rugby-japan.jp/tournament/8959"
OUTLINE_URL = "https://www.rugby-japan.jp/news/54283"
KANTO_TAIKO_URL = "https://www.rugby.or.jp/univ/result/2904/"
OUT = Path(__file__).resolve().parent.parent / "data" / "tournaments" / "university-championship-2026.json"

ROUND_NAMES = ["1回戦", "2回戦", "3回戦", "準々決勝", "準決勝", "決勝"]
ROUND_NOTES = {
    "1回戦": "無料試合。",
    "2回戦": "無料試合。",
    "3回戦": "有料試合。2会場で各2試合。対戦が決まっていない試合は「未定」と表示している。",
    "準々決勝": "有料試合。シード枠の4校がここから登場する。",
    "準決勝": "有料試合。",
    "決勝": "有料試合。同点の場合は、トライ数・ゴール数にかかわらず両チーム優勝。",
}
PREFECTURES = {"北海道": "北海道", "東京": "東京都", "大阪": "大阪府", "京都": "京都府", "岐阜": "岐阜県", "福岡": "福岡県",
               "栃木": "栃木県", "埼玉": "埼玉県", "愛知": "愛知県", "神奈川": "神奈川県", "千葉": "千葉県", "兵庫": "兵庫県",
               "長野": "長野県", "静岡": "静岡県", "宮崎": "宮崎県", "熊本": "熊本県", "大分": "大分県", "佐賀": "佐賀県",
               "長崎": "長崎県", "鹿児島": "鹿児島県", "沖縄": "沖縄県", "山口": "山口県", "広島": "広島県", "岡山": "岡山県"}
UNDECIDED = "未定"
RANKED_LEAGUES = ("関東大学対抗戦Aグループ", "関東大学リーグ戦1部", "関西大学Aリーグ")
MAYBE_QF = "準々決勝または3回戦"   # 関東・関西の各リーグは、リーグ内の順位で登場ラウンドが決まる

# 出場枠（公式の大会概要「出場チーム」の並び）。(管轄, リーグ名, 枠数, 未確定のときの決まり方)
SLOTS = [
    ("関東", "関東大学対抗戦Aグループ", 5, "12月6日の対抗戦A最終日の結果で、1〜5位が決まる"),
    ("関東", "関東大学リーグ戦1部", 3, "リーグ戦1部の最終順位（1〜3位）で決まる"),
    ("関東", "北海道・東北地区代表", 1, "北日本大学ラグビーフットボール交流戦の1位チーム"),
    ("関西", "関西大学Aリーグ", 3, "関西Aリーグの最終順位（1〜3位）で決まる"),
    ("関西", "東海・北陸・中国・四国地区代表", 1, "東海・北陸地区代表と中国・四国地区代表の対戦の勝者"),
    ("九州", "九州学生ラグビーリーグ", 1, "九州学生ラグビーリーグの1位チーム"),
]
# 未確定の枠の説明に添える当サイトのページ（比較中のページは使わない）
PENDING_LINKS = {"関東大学対抗戦Aグループ": {"label": "対抗戦Aの順位表", "path": "kanto-taiko-a/standings/index.html"}}
SOURCES = [
    {"label": "日本ラグビーフットボール協会 第63回全国大学ラグビーフットボール選手権大会（試合・結果）", "url": TOURNAMENT_URL},
    {"label": "日本ラグビーフットボール協会 第63回全国大学ラグビーフットボール選手権大会 大会概要及び試合日程について",
     "url": OUTLINE_URL},
    {"label": "関東ラグビーフットボール協会 関東大学対抗戦Aグループ 日程・結果", "url": KANTO_TAIKO_URL},
]
# 公式の大会概要（2026年10月22日発表・11月29日更新）の要項から、出場枠とシードの決まり方
RULES = [
    {"title": "出場枠（全14チーム）", "items": [
        "関東ラグビーフットボール協会の管轄: 9チーム（関東大学対抗戦Aグループ5、関東大学リーグ戦1部3、北海道・東北地区代表1）",
        "関西ラグビーフットボール協会の管轄: 4チーム（関西大学Aリーグ3、東海・北陸・中国・四国地区代表1）",
        "九州ラグビーフットボール協会の管轄: 1チーム（九州学生ラグビーリーグ1位）",
        "関東大学対抗戦Aグループは3枠に加え、前回大会の優勝校と準優勝校がともに所属するため、4位・5位の2枠が追加される。",
        "北海道・東北地区代表は北日本大学ラグビーフットボール交流戦の1位、東海・北陸・中国・四国地区代表は"
        "東海・北陸地区代表と中国・四国地区代表の対戦の勝者。"]},
    {"title": "登場ラウンド", "items": [
        "準々決勝から: 関東大学対抗戦A 1位・2位、関西大学Aリーグ 1位、関東大学リーグ戦1部 1位（シードA〜D）",
        "3回戦から: 関東大学対抗戦A 3〜5位、関西大学Aリーグ 2位・3位、関東大学リーグ戦1部 2位・3位",
        "地区代表（九州・北海道東北・東海北陸中国四国）のうち、前回大会の結果が最上位の地区の代表は2回戦から、"
        "残り2チームは1回戦から。"]},
    {"title": "試合の方式", "items": [
        "トーナメント方式。試合時間は前後半40分ずつ。",
        "同点で次戦進出校が決まらない場合は、トライ数、トライ後のゴール数、抽選の順で決める。"]},
]


def _lines(html):
    body = html[html.find("</header>"):] if "</header>" in html else html
    body = re.sub(r"<script.*?</script>|<style.*?</style>", "", body, flags=re.S)
    body = re.sub(r"<(br|/p|/div|/tr|/li|/h\d|/td|/th|/span)[^>]*>", "\n", body)
    body = unescape(re.sub(r"<[^>]+>", "", body)).replace("\xa0", " ")
    return [ln.strip() for ln in body.split("\n") if ln.strip()]


def _year_for(month, term_start_year):
    """大会期間は11月下旬〜翌年1月。7月以降は開始年、それ以前は翌年。"""
    return term_start_year if month >= 7 else term_start_year + 1


def venue_key(venue):
    """会場名の比較用（「（大阪府）」などの県名を除く）。"""
    return re.sub(r"[（(].*$", "", venue or "").strip()


def _with_pref(venue, pref):
    """「MUFGスタジアム（国立競技場）」+「東京都」→「MUFGスタジアム（国立競技場・東京都）」。"""
    if not pref:
        return venue
    return venue[:-1] + f"・{pref}）" if venue.endswith("）") else f"{venue}（{pref}）"


def parse_outline_schedule(lines):
    """大会概要の日程表 → [{round, date, time, venue, pref}]（開催日・KO時間・試合会場の順に並ぶ表）。"""
    start = next((i for i, ln in enumerate(lines) if ln.startswith("■日程")), None)
    if start is None:
        raise ValueError("大会概要に日程表がありません")
    slots, cur_round, cur_date, times = [], None, None, []
    i = start + 1
    while i < len(lines) and not lines[i].startswith("※"):
        ln = lines[i]
        i += 1
        if ln in ("開催日", "KO時間", "試合会場"):
            continue
        d = re.match(r"(\d{4})年(\d{1,2})月(\d{1,2})日", ln)
        t = re.match(r"^(?:第\d試合\s*)?(\d{1,2}:\d{2})$", ln)
        if ln in ROUND_NAMES:
            cur_round, cur_date, times = ln, None, []
        elif d:
            cur_date, times = f"{int(d[1]):04d}-{int(d[2]):02d}-{int(d[3]):02d}", []
        elif t:
            times.append(t[1].zfill(5))
        else:
            pref = ""
            if i < len(lines) and lines[i] in PREFECTURES:
                pref = PREFECTURES[lines[i]]
                i += 1
            if not (cur_round and cur_date and times):
                raise ValueError(f"日程表の形式が想定と違います: {ln}")
            for tm in times:
                slots.append({"round": cur_round, "date": cur_date, "time": tm,
                              "venue": _with_pref(ln, pref)})
            times = []
    missing = [r for r in ROUND_NAMES if not any(s["round"] == r for s in slots)]
    if missing:
        raise ValueError(f"日程表にないラウンド: {missing}")
    return slots


def parse_outline_entrants(lines):
    """大会概要の「出場チーム」表 → {リーグ名: [校名]}。前回の優勝・準優勝校が所属するリーグの追加枠は、そのリーグに足す。"""
    try:
        start = next(i for i, ln in enumerate(lines) if ln == "出場チーム数") + 1
    except StopIteration:
        raise ValueError("大会概要に出場チーム表がありません")
    end = next((i for i, ln in enumerate(lines) if i > start and ln.startswith("①")), len(lines))
    out, cur = {}, None
    for i in range(start, end):
        ln = lines[i]
        nxt = lines[i + 1] if i + 1 < len(lines) else ""
        if re.fullmatch(r"\d+", ln):
            continue
        if re.fullmatch(r"\d+", nxt):   # 次の行が枠数 → リーグ名の行
            m = re.match(r"前回大会(?:優勝|準優勝)チーム所属リーグ・グループ（(.+)）", ln)
            cur = m[1] if m else ln
            out.setdefault(cur, [])
            continue
        m = re.match(r"^(.+?)（[^）]*[0-9０-９]+回目[^）]*）$", ln)
        if m and cur:
            out[cur].append(m[1])
    if not out:
        raise ValueError("出場チームを読み取れません")
    return out


def parse_term_start_year(lines):
    for ln in lines:
        m = re.match(r"(\d{4})\.\d{2}\.\d{2}\s*~", ln)
        if m:
            return int(m[1])
    raise ValueError("大会期間を読み取れません")


def parse_tournament_matches(html):
    """大会ページの試合カード → [{round, date(MM-DD), time, home, away, home_score, away_score, venue, id}]。"""
    out = []
    for card in re.findall(r'<div class="game-card">(.*?)</li>', html, flags=re.S):
        def one(pattern):
            m = re.search(pattern, card, flags=re.S)
            return unescape(re.sub(r"<[^>]+>", "", m[1])).strip() if m else ""
        date = one(r'<div class="date">(.*?)</div>')
        md = re.match(r"(\d{1,2})\.(\d{1,2})$", date)
        if not md:
            raise ValueError(f"試合の日付を読み取れません: {date!r}")
        names = re.findall(r'<span class="name">(.*?)</span>', card, flags=re.S)
        scores = [s.strip() for s in re.findall(r'<div class="score">(.*?)</div>', card, flags=re.S)]
        if len(names) != 2 or len(scores) != 2:
            raise ValueError("試合カードの形式が想定と違います")
        hs, as_ = (int(s) if re.fullmatch(r"\d+", s) else None for s in scores)
        link = re.search(r'href="/match/(\d+)"', card)
        out.append({"round": one(r'<div class="headline">(.*?)</div>'), "month": int(md[1]), "day": int(md[2]),
                    "time": one(r'<div class="start">(.*?)</div>').zfill(5) or None,
                    "home": unescape(names[0]).strip(), "away": unescape(names[1]).strip(),
                    "home_score": hs if hs is not None and as_ is not None else None,
                    "away_score": as_ if hs is not None and as_ is not None else None,
                    "venue": one(r'<div class="stadium">(.*?)</div>') or None,
                    "id": link[1] if link else None})
    return out


def _empty_match(no, slot):
    nxt = {"準決勝": "準々決勝の勝者", "決勝": "準決勝の勝者"}.get(slot["round"], UNDECIDED)
    return {"no": no, "stage": None, "group": None, "date": slot["date"], "time": slot["time"], "venue": slot["venue"],
            "home": None, "home_label": nxt, "away": None, "away_label": nxt,
            "home_score": None, "away_score": None, "extra_time": False, "pk": None}


def merge_matches(slots, official, term_year):
    """日程表の枠に、大会ページの試合（対戦・スコア）を日時と会場で対応づける。"""
    matches = [_empty_match(i + 1, s) for i, s in enumerate(slots)]
    by_round = {r: [m for m, s in zip(matches, slots) if s["round"] == r] for r in ROUND_NAMES}
    warnings = []
    for o in official:
        if o["round"] not in ROUND_NAMES:
            raise ValueError(f"想定外のラウンド名: {o['round']}")
        iso = f"{_year_for(o['month'], term_year):04d}-{o['month']:02d}-{o['day']:02d}"
        free = [m for m in by_round[o["round"]] if m["home"] is None and m["date"] == iso]
        same_venue = [m for m in free if venue_key(m["venue"]) == venue_key(o["venue"])]
        pick = ([m for m in same_venue if m["time"] == o["time"]]
                or [m for m in free if m["time"] == o["time"]][:1]
                # 時刻が概要と違う場合の予備: 同じラウンド・同じ日・同じ会場の空き枠を時刻の早い順に、
                # それも無ければ同じラウンド・同じ日の空き枠が1つだけのときそれを使う
                or sorted(same_venue, key=lambda m: m["time"])[:1]
                or (free if len(free) == 1 else []))
        if pick:
            m = pick[0]
        else:   # 要項の枠にない試合（日程変更など）。公式のとおり追加する
            m = _empty_match(len(matches) + 1, {"round": o["round"], "date": iso, "time": o["time"], "venue": o["venue"] or ""})
            matches.append(m)
            by_round[o["round"]].append(m)
            warnings.append(f"大会概要の日程にない試合を追加: {o['round']} {iso} {o['time']} {o['home']} vs {o['away']}")
        m.update(date=iso, time=o["time"], venue=o["venue"] or m["venue"], home=o["home"], home_label=None,
                 away=o["away"], away_label=None, home_score=o["home_score"], away_score=o["away_score"])
        if o["id"]:
            m["match_url"] = f"https://www.rugby-japan.jp/match/{o['id']}"
    return by_round, warnings


def build_entrants(by_league, matches_by_round):
    """出場校の行。確定していない枠は team=None で、決まり方を pending に入れる。"""
    first_round = {}
    for r in ROUND_NAMES:
        for m in matches_by_round[r]:
            for side in ("home", "away"):
                if m.get(side):
                    first_round.setdefault(m[side], r)
    rows = []
    for region, league, n, how in SLOTS:
        teams = by_league.get(league, [])
        known = [None] * max(n, len(teams))
        known[:len(teams)] = teams
        for team in known:
            start = first_round.get(team) if team else None
            if not start and league in RANKED_LEAGUES:
                start = MAYBE_QF
            row = {"team": team, "region": region, "slot": league, "qualification": league,
                   "start_round": start, "pending": None if team else how}
            if not team and league in PENDING_LINKS:
                row["pending_link"] = PENDING_LINKS[league]
            rows.append(row)
    return rows


def build_byes(entrants):
    out = []
    for e in entrants:
        if e["team"] and e["start_round"] in ROUND_NAMES[1:]:
            out.append({"team": e["team"], "skips": "・".join(ROUND_NAMES[:ROUND_NAMES.index(e["start_round"])]),
                        "starts": e["start_round"]})
    return out


def build(now, tournament_html=None, outline_html=None):
    tournament_html = tournament_html or fetch(TOURNAMENT_URL)
    outline_html = outline_html or fetch(OUTLINE_URL)
    t_lines, o_lines = _lines(tournament_html), _lines(outline_html)
    term_year = parse_term_start_year(t_lines)
    slots = parse_outline_schedule(o_lines)
    by_league = parse_outline_entrants(o_lines)
    official = parse_tournament_matches(tournament_html)
    by_round, warnings = merge_matches(slots, official, term_year)
    entrants = build_entrants(by_league, by_round)
    known_leagues = {s[1] for s in SLOTS}
    extra = sorted(set(by_league) - known_leagues)
    if extra:
        warnings.append(f"想定していない出場リーグ名: {extra}")
    rounds = []
    for r in ROUND_NAMES:
        ms = sorted(by_round[r], key=lambda m: (m["date"], m["time"], m["no"]))
        rounds.append({"id": f"r{ROUND_NAMES.index(r) + 1}", "name": r, "note": ROUND_NOTES[r], "groups": [], "knockout": ms})
    return {
        "id": "university-championship-2026",
        "name": "全国大学ラグビーフットボール選手権大会",
        "nickname": "大学選手権",
        "full_name": "第63回全国大学ラグビーフットボール選手権大会",
        "edition": "第63回", "year": 2026, "sport": "Rugby",
        "organizer": "日本ラグビーフットボール協会",
        "as_of": now.isoformat(timespec="seconds"),
        "sources": SOURCES,
        "rounds": rounds,
        "entrants": entrants,
        "byes": build_byes(entrants),
        "rules": RULES,
        "warnings": warnings,
    }


def finished(path):
    """決勝まで終わった大会は再取得しない。"""
    try:
        d = json.loads(path.read_text(encoding="utf-8"))
        return d["rounds"][-1]["knockout"][-1].get("home_score") is not None
    except Exception:
        return False


def check_not_regressed(path, data):
    """前回より、対戦が決まった試合か結果のある試合が減っていれば ValueError。
    大会ページの試合カードが読めなくなると、例外にならず全試合が「未定」になるため。"""
    if not path.exists():
        return
    old = json.loads(path.read_text(encoding="utf-8"))
    for label, key in (("対戦が決まった試合", "home"), ("結果のある試合", "home_score")):
        before, after = (sum(1 for r in d.get("rounds", []) for m in r["knockout"] if m.get(key) not in (None, ""))
                         for d in (old, data))
        if after < before:
            raise ValueError(f"{label}が{before}件から{after}件に減りました")


def main(now=None):
    if finished(OUT):
        print("[univ-championship] 決勝まで終了済みのため取得を省略")
        return
    now = now or datetime.now(JST)
    try:
        data = build(now)
        check_not_regressed(OUT, data)
    except Exception as e:  # 取得・解析の失敗時は既存のJSONを残す
        report_failure("大学選手権の取り込み失敗", f"大学選手権のデータ取得に失敗。前回の内容を残します: {e}")
        return 1
    OUT.parent.mkdir(parents=True, exist_ok=True)
    OUT.write_text(json.dumps(data, ensure_ascii=False, indent=1) + "\n", encoding="utf-8")
    decided = sum(1 for e in data["entrants"] if e["team"])
    played = sum(1 for r in data["rounds"] for m in r["knockout"] if m["home_score"] is not None)
    print(f"[univ-championship] {sum(len(r['knockout']) for r in data['rounds'])}試合（結果{played}）・"
          f"出場{decided}/{len(data['entrants'])}校を保存（確認 {data['as_of']}）")
    for w in data["warnings"]:
        print(f"[warn] {w}", file=sys.stderr)


if __name__ == "__main__":
    sys.exit(main())
