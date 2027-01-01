"""Persist validated seasons; never erase a successful import after fetch failure."""
import json
from datetime import datetime, timezone
from pathlib import Path

DATA=Path(__file__).resolve().parent.parent/'data'/'leagues'

def read_json(path, default):
    return json.loads(path.read_text(encoding='utf8')) if path.exists() else default

def shrink_reason(target, year, current, d):
    """前回より大きく減っていれば理由を返す。前回が無い・シーズンが替わった直後は比べない。"""
    if year==current:
        if read_json(target/'meta.json',{}).get('season_year',current)!=current:return None
        old={'matches':read_json(target/'matches.json',[]),'standings':read_json(target/'standings.json',{})}
    else:
        old=read_json(target/'history'/f'{year}.json',{})
    rows=lambda s:sum(len(v) for v in s.values())
    scored=lambda ms:sum(1 for m in ms if m.get('home_score') is not None)
    for label,before,after in (('試合',len(old.get('matches',[])),len(d['matches'])),
                               ('順位表',rows(old.get('standings',{})),rows(d['standings'])),
                               ('結果',scored(old.get('matches',[])),scored(d['matches']))):
        if after*2<before:return f'{label}が{before}件から{after}件に減りました'
    before,after=(sum(1 for m in ms if m.get('relegation')) for ms in (old.get('matches',[]),d['matches']))
    if after<before:return f'入替戦が{before}件から{after}件に減りました'
    return None

def sync(fetch_season, years, current, region, source):
    failures=[]
    for year in years:
        try:
            result=fetch_season(year)
            if not result:raise ValueError('No season records parsed')
            for code,d in result.items():
                matches=d['matches']
                ids=[m['id'] for m in matches]
                if not matches or len(ids)!=len(set(ids)):raise ValueError(f'{code}: empty or duplicate matches')
                stamp=datetime.now(timezone.utc).isoformat(timespec='seconds')
                target=DATA/code
                reason=shrink_reason(target,year,current,d)
                if reason:
                    failures.append(f'{year}/{code}: {reason}')
                    continue
                target.mkdir(parents=True,exist_ok=True)
                common={'source_url':d['source_url'],'fetched_at':stamp,'import_version':2,
                        'coverage_note':d.get('coverage_note','公式日程ページの掲載試合。入替戦は対象外。'),
                        'standings_kind':d.get('standings_kind','reference')}
                for key in ('standings_source_url','standings_asof','standings_official_played','standings_result_played'):
                    if d.get(key) is not None:common[key]=d[key]
                if year==current:
                    meta=dict(common,code=code,region=region,gender='男子',group='対抗戦' if 'taiko' in code else 'リーグ戦',league=d['label'],season_year=year,source=source,source_updated_at=d.get('source_updated_at',stamp[:10]))
                    for name,value in [('matches',matches),('standings',d['standings']),('teams',d['teams']),('meta',meta)]:
                        (target/f'{name}.json').write_text(json.dumps(value,ensure_ascii=False,indent=1),encoding='utf8')
                else:
                    (target/'history').mkdir(exist_ok=True)
                    value=dict(common,year=year,league=d['label'],matches=matches,standings=d['standings'])
                    (target/'history'/f'{year}.json').write_text(json.dumps(value,ensure_ascii=False,indent=1),encoding='utf8')
                print(f"{year}/{code}: {len(matches)} matches / {sum(m['status']=='played' for m in matches)} scored")
        except Exception as exc:
            failures.append(f'{year}: {exc}')
    if failures:raise RuntimeError('; '.join(failures))
