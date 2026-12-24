"""Cross-check native eight-seat CCB receipts with the corresponding offline cases."""
import argparse
import csv
from itertools import combinations
import json
from pathlib import Path
import sqlite3
import hashlib
import math

from ccb_single import verify, settled
from ccb_seed_report import plot_distance, expected_profiles

def read(file):
    return json.loads(file.read_text("utf-8-sig"))

def water_audit(audit, lines):
    from collections import Counter
    width,height=audit.width,audit.height
    rows=[s.split('[CCB_WATER]')[1].split() for s in lines if '[CCB_WATER]' in s]
    if len(rows)!=height or any(int(y)!=i or len(row)!=width or set(row)-set('.LS') for i,(y,row) in enumerate(rows)):
        raise ValueError("incomplete native water evidence")
    grid=''.join(r for _,r in rows)
    def neighbors(i):
        y,x=divmod(i,width)
        for u,v in ((x-1,y),(x+1,y),(x-1+y%2,y-1),(x+y%2,y-1),(x-1+y%2,y+1),(x+y%2,y+1)):
            if 0<=v<height:
                yield v*width+u%width
    pending={i for i,c in enumerate(grid) if c!='.'}
    groups=Counter()
    errors=0
    while pending:
        region=[pending.pop()]
        for i in region:
            for j in neighbors(i):
                if j in pending:
                    pending.remove(j)
                    region.append(j)
        expected='L' if len(region)<=9 else 'S'
        groups[len(region)]+=1
        errors+=sum(grid[i]!=expected for i in region)
    coasts=[i for (kind,i),start in audit.starts.items() if kind=='major' and start>=0
            and grid[start]=='.' and any(grid[q]=='S' for q in neighbors(start))]
    return dict(lake=grid.count('L'),sea=grid.count('S'),areas=dict(sorted(groups.items())),
                mismatches=errors,coastal_seats=sorted(coasts))

def inspect_sql(root,pack):
    profile=Path(read(root/'A/profile-location.json')['path'])
    db=profile/"AppData/Local/Firaxis Games/Sid Meier's Civilization VI/Cache/DebugGameplay.sqlite"
    if not db.is_file(): raise ValueError('missing private gameplay database')
    with sqlite3.connect(db.as_uri()+'?mode=ro&immutable=1',uri=True) as native, sqlite3.connect(':memory:') as wanted:
        for name in ['Schema.sql','Profiles.sql']:
            wanted.executescript((pack/name).read_text('utf-8-sig'))
        for name in ['CCB_StartProfiles','CCB_StartConditions']:
            sql='SELECT * FROM '+name+' ORDER BY 1,2,3'
            if native.execute(sql).fetchall()!=wanted.execute(sql).fetchall():
                raise ValueError('different active rows: '+name)
        if int(native.execute("SELECT Value FROM GlobalParameters WHERE Name='LAKE_MAX_AREA_SIZE'").fetchone()[0])!=9:
            raise ValueError('unexpected native lake threshold')
        return [r[0] for r in native.execute('SELECT ResourceType FROM Resources ORDER BY rowid')]

def compare(root, pack, offline, check_db):
    case=read(root/'case.json')
    raw=(pack/'Profiles.sql').read_bytes()
    if (case['sql']!=hashlib.sha256(raw).hexdigest() or case['sql']!=offline['sha256']['Profiles.sql']
        or case['leaders']!=[pair[0] for pair in offline['lineup']]
        or case['profiles']!=expected_profiles(raw,case['leaders'])):
        raise ValueError('mismatched profile inputs or lineup')
    sample,=[c for c in offline['cases'] if (c['map'],c['seed'],c['richness'])==
             (case['script'],case['seed'],case['band'])]
    if sample['status'] not in ('target','within_tolerance') or sample['fallback'] or sample['starts']!=20:
        raise ValueError('invalid preview result')
    if verify(root): raise ValueError('failed native result')
    resources=inspect_sql(root,pack) if check_db else None
    lines=(root/'A/Lua.log').read_text('utf8',errors='replace').splitlines()
    attempts,a,section=settled(lines,case)
    if len(attempts)!=1 or (a.width,a.height,a.start_counts)!=(84,54,(8,12)):
        raise ValueError('retry, map size or seat count mismatch')
    if any(start<0 for start in a.starts.values()): raise ValueError('missing start')
    receipt=read(root/'A/behavior.json')
    for key,turn in [('before',1),('after',3),('uiAfter',3)]:
        step=receipt[key]
        if (step['turn'],step['player'],step['w'],step['h'])!=(turn,0,84,54):
            raise ValueError('unexpected gameplay or UI turn')
    spacing,={int(s.split()[-1]) for s in lines if 'BBMDistance = ' in s}
    majors=[a.starts['major',i] for i in a.order]
    closest=min(plot_distance(a,x,y) for x,y in combinations(majors,2))
    if spacing!=15 or closest<spacing or not any('BBM Placement Algorithm successful' in s for s in lines):
        raise ValueError('placement or spacing')
    water=water_audit(a,section)
    japan=case['leaders'].index('LEADER_HOJO')
    norway=case['leaders'].index('LEADER_HARALD_ALT')
    if water['mismatches'] or not {japan,norway}<=set(water['coastal_seats']):
        raise ValueError('native water or coastal mismatch: '+str(water))
    if resources:
        # Check the native tile and resource coordinates, excluding lakes and land amber.
        choices,radius,minimum,core=case['profiles'][case['leaders'][japan]]['resources'][0]
        allowed=set(choices.removeprefix('SEA:').split('|'))
        grid=''.join(s.split()[-1] for s in section if '[CCB_WATER]' in s)
        hits=[resources[tile[2]] for idx,tile in enumerate(a.plots['after'])
              if tile[2]>=0 and grid[idx]=='S' and resources[tile[2]] in allowed
              and plot_distance(a,majors[japan],idx)<=radius]
        if not core or max((hits.count(key) for key in allowed),default=0)<minimum:
            raise ValueError('missing sea luxury on actual sea')
        water['japan_sea_resources']=hits
    details=[]
    hard=0
    for i,leader in enumerate(case['leaders']):
        rules=[r for r in a.rules if r[:2]==('condition',str(i))]
        if len(rules)!=case['profiles'][leader]['conditions'] or any(
            r[-1]!='true' or (r[-3]=='T1' and r[-2]!='true') for r in rules):
            raise ValueError('missing or failed terrain rule')
        hard+=sum(r[-3]=='T1' for r in rules)
        for z in (1,2):
            row,=[r for r in a.rules if r[:4]==('audit',str(i),'zone',str(z))]
            m=dict(zip(row[4::2],map(float,row[5::2]),strict=True))
            def passes(pre):
                return m[pre+'tiles']>0 and all(m[pre+k]+1e-6>=m['floor_'+k] for k in ('food','prod'))
            if not all(map(math.isfinite,m.values())) or not passes(''):
                raise ValueError('failed yield floor')
            details.append(dict(map=case['script'],seed=case['seed'],slot=i,leader=leader,zone=z,
                                before_pass=passes('before_'),after_pass=passes(''),**m))
    return dict(run=root.name,script=a.map_script,seed=case['seed'],offline=sample['status'],native=a.outcome[0],
                sql_checked=check_db,minimum=closest,coast_distance=plot_distance(a,majors[japan],majors[norway]),
                terrain_T1=hard,water=water,turn=receipt['after']['turn']),details

def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--preview',type=Path,required=True)
    parser.add_argument('--pack',type=Path,required=True)
    parser.add_argument('--out',type=Path,required=True)
    parser.add_argument('--check-db',action='store_true',help='Requires retained private gameplay caches')
    parser.add_argument('runs',nargs='+',type=Path)
    args=parser.parse_args()
    results=[]; rows=[]
    offline=read(args.preview/'summary.json')
    for root in args.runs:
        value,details=compare(root,args.pack,offline,args.check_db)
        results.append(value)
        rows.extend(details)
    if len({(x['script'],x['seed']) for x in results})!=len(results):
        raise ValueError('duplicate case')
    args.out.mkdir(parents=True,exist_ok=True)
    (args.out/'cases.json').write_text(json.dumps(results,indent=2),'utf8')
    with (args.out/'zones.csv').open('w',encoding='utf-8-sig',newline='') as f:
        w=csv.DictWriter(f,fieldnames=list(rows[0]))
        w.writeheader()
        w.writerows(rows)
    print('Native cases',len(results),'zones',len(rows),'below before',sum(not r['before_pass'] for r in rows))

if __name__=='__main__':
    main()
