"""Read-only LAN evidence aggregation. Compare the actual maps, not only their status."""
import argparse
import csv
import json
import hashlib
from pathlib import Path
from compare_sync_logs import differences, parse_audit

def distance(a):
    # Odd rows shift east. Pangaea wraps in X.
    (y,x),(v,u)=[divmod(a.starts['major',slot],a.width) for slot in (0,1)]
    dq=(x-y//2)-(u-v//2)
    dr=y-v
    return min(max(abs(d),abs(dr),abs(d+dr)) for d in (dq,dq+a.width,dq-a.width))

REQUIRED = {
    '86b6a3f8-9ca8-58de-8428-781e5a326c39', '9a977b25-b87a-5153-a7bd-be575da25290',
    '45bd7c77-20d1-4e96-9c89-5dbb22835c43', 'c8f7761c-66cf-446c-b1ea-a818a760a3fb',
    'bbb41843-ef82-463f-81cd-5209e4fb40a1',
}

def read_case(root):
    case=json.loads((root/'case.json').read_text('utf8'))
    sync=json.loads((root/'sync.json').read_text('utf8'))
    if not sync['synchronized'] or any(sync['lua_errors']) or not sync.get('research_traffic'):
        raise ValueError('incomplete gameplay evidence')
    if case['leaders']!=sync['leaders']:
        raise ValueError('unexpected roster')
    if not REQUIRED.issubset(sync['active']):
        raise ValueError('incomplete CCB or QA package set')
    audits=[]
    profile_sets=[]
    for side in 'AB':
        database=(root/side/'Database.log').read_text('utf8',errors='replace')
        if '[Gameplay] ERROR:' in database or '[Gameplay]: Passed Validation.' not in database:
            raise ValueError(f'{side} gameplay database not validated')
        lines=(root/side/'Lua.log').read_text('utf8',errors='replace').splitlines()
        audits.append(parse_audit(lines))
        profile_sets.append([line.split('[CCB_PROFILE]')[-1].split() for line in lines if '[CCB_PROFILE]' in line])
    a,b=audits
    diff=list(differences(a,b))
    if diff or profile_sets[0]!=profile_sets[1]:
        raise ValueError(f'clients differ: {diff[:2]}')
    if a.seeds!=str(case['seed'])+':'+str(case['game_seed']) or a.map_script.lower()!=case['script'].lower():
        raise ValueError('unexpected game or map seed/script')
    if a.order!=(0,1) or len(profile_sets[0])!=2:
        raise ValueError('unexpected seat order or missing profile evidence')
    signature=hashlib.sha256(json.dumps([case,sorted(sync['active'])],sort_keys=True).encode()).hexdigest()[:16]
    rows=[]
    attempts=sum('BBS_Success on try ' in line or 'Failed try number ' in line for line in lines)
    failed=sum('Failed try number ' in line for line in lines)
    fallback=any('using original placement fallback' in line or 'Go to Firaxis Placement' in line for line in lines)
    for slot,leader in enumerate(case['leaders']):
        prof,=[p for p in profile_sets[0] if p[0]==str(slot)]
        who,=[r for r in a.rules if r[:2]==('slot',str(slot))]
        if who[2]!=leader or prof[1:3]!=[leader,'configured']:
            raise ValueError('profile absent')
        kind,terrain,resource={
            'LEADER_MANSA_MUSA':('10','TERRAIN_DESERT',None),
            'LEADER_MER_MANNERHEIM':('11','TERRAIN_TUNDRA','RESOURCE_DEER'),
            'LEADER_AMBIORIX':('01',None,'RESOURCE_STONE'),
            'LEADER_TRAJAN':('00',None,None)}[leader]
        if ''.join(prof[3:5])!=kind:
            raise ValueError('wrong profile')
        start=a.starts['major',slot]
        if start!=int(who[5])+a.width*int(who[6]):
            raise ValueError('different starting plot')
        bound=[r for r in a.rules if r[:2]==('binding',str(slot))]
        minimum=case.get('minimum',1)
        if resource and (len(bound)!=1 or bound[0][2:4]!=(resource,'3') or bound[0][5]!=str(minimum)):
            raise ValueError('expected resource rule missing')
        if not resource and bound:
            raise ValueError('unexpected resource rule')
        valid=prof[6]=='true' and (not terrain or prof[5] in (terrain,terrain+'_HILLS')) and (not resource or int(bound[0][4])>=minimum)
        resource_edits=sum(r[:2]==('edit',str(slot)) and r[4]=='true' for r in a.rules)
        for row in a.rules:
            if row[:2]!=('audit',str(slot)):continue
            fields=dict(zip(row[4::2],map(float,row[5::2])))
            def meets(prefix):
                return fields[prefix+'tiles']>0 and all(fields[prefix+k]+1e-8>=fields['floor_'+k] for k in ('food','prod'))
            rows.append(dict(case=signature,run=root.name,seed=case['seed'],game=case['game_seed'],leader=leader,
                seat=slot,terrain=prof[5],binding=bool(valid),resource=resource or '',count=bound[0][4] if bound else '',
                x=who[5],y=who[6],profile={'10':'A','01':'B','11':'AB','00':'none'}[kind],
                minimum=minimum if resource else '',resource_edits=resource_edits,
                order='>'.join(map(str,a.order)),research=sync['research_traffic'],turn=sync['turn'],
                zone='R1-3' if row[3]=='1' else 'R4-6',before=meets('before_'),after=meets(''),
                **fields,edits=who[10],budget=who[12],status=a.outcome[0],plots=a.width*a.height,
                distance=distance(a),attempts=attempts,failed_attempts=failed,relaxation=who[8],
                base_budget=who[14],extra_used=who[16],fallback=fallback))
    return rows

if __name__=='__main__':
    p=argparse.ArgumentParser()
    p.add_argument('roots',type=Path,nargs='+')
    p.add_argument('--csv',type=Path,required=True)
    args=p.parse_args()
    rows=[r for root in args.roots for r in read_case(root)]
    rows.sort(key=lambda r:(r['binding'] and r['after'],r['seed'],r['seat'],r['zone']))
    with args.csv.open('w',encoding='utf-8-sig',newline='') as f:
        writer=csv.DictWriter(f,list(rows[0]))
        writer.writeheader()
        writer.writerows(rows)
    print(len(rows),'zone records;',sum(not r['before'] for r in rows),'below before;',sum(not r['after'] for r in rows),'below after')
    if any(not r['after'] or not r['binding'] or r['status'] not in ('target','within_tolerance') for r in rows):
        raise SystemExit(1)
