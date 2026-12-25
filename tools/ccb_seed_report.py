"""Read-only LAN evidence aggregation. Compare the actual maps, not only their status."""
import argparse
import csv
import json
import hashlib
import math
from itertools import combinations
from pathlib import Path
from compare_sync_logs import differences, parse_audit

def plot_distance(a,left,right):
    # Odd rows shift east. Inland Sea and Tilted Axis do not wrap.
    (y,x),(v,u)=[divmod(plot,a.width) for plot in (left,right)]
    dq=(x-y//2)-(u-v//2)
    dr=y-v
    if a.map_script.lower() in ('inlandsea.lua','tilted_axis.lua'):
        return max(abs(dq),abs(dr),abs(dq+dr))
    return min(max(abs(d),abs(dr),abs(d+dr)) for d in (dq,dq+a.width,dq-a.width))

def distance(a):
    return plot_distance(a,a.starts['major',0],a.starts['major',1])

def inspect_changes(a,band):
    """Replay both clients' common edit log against the actual plot snapshots."""
    layer=[p[:3] for p in a.plots['before']]
    by_seat={seat:0 for seat in a.order}
    sequence=[]
    touched=set()
    topology=0
    for row in a.rules:
        if row[0]!='edit': continue
        seat,idx,cost=map(int,row[1:4])
        if seat not in by_seat or not 0<=idx<len(layer):
            raise ValueError('invalid edit seat/plot')
        sequence.append(a.order.index(seat))
        if plot_distance(a,a.starts['major',seat],idx)>6:
            raise ValueError('edit beyond six rings')
        for (kind,_),start in a.starts.items():
            if start>=0 and (idx==start or (kind=='minor' and plot_distance(a,start,idx)<=2)):
                raise ValueError(f'protected plot changed: {idx}')
        before,after=tuple(map(int,row[6:9])),tuple(map(int,row[9:12]))
        if layer[idx]!=before or cost!=sum(x!=y for x,y in zip(before,after)) or cost<=0:
            raise ValueError(f'edit log/cost mismatch at {idx}')
        by_seat[seat]+=cost
        topology+=int(row[5]=='true')
        touched.add(idx)
        layer[idx]=after
    if sequence!=sorted(sequence): raise ValueError('out-of-order edit')
    for i,actual in enumerate(a.plots['after']):
        if layer[i]!=actual[:3] or (i not in touched and actual!=a.plots['before'][i]):
            raise ValueError(f'unexplained plot difference at {i}')
    for seat in a.order:
        who,=[r for r in a.rules if r[:2]==('slot',str(seat))]
        n=0
        for row in a.rules:
            if row[:2]!=('audit',str(seat)): continue
            data=dict(zip(row[4::2],map(float,row[5::2])))
            n+=int(data['before_tiles'])
            for name,base in [('food',1.65),('prod',1.25)]:
                expected=base+(band-2)*.1-(int(row[3])-1)*.1
                if not (math.isclose(data['target_'+name],expected) and
                        math.isclose(data['floor_'+name],expected-.05)):
                    raise ValueError('wrong thresholds')
        budget=min(50,max(12,math.ceil(n*(.25,.30,.35)[band-1])))
        used=by_seat[seat]
        if used>budget+20 or list(map(int,who[10:17:2]))!=[used,budget+20,budget,max(0,used-budget)]:
            raise ValueError(f'wrong budget for {seat}')
    return len(touched),topology

REQUIRED = {
    '86b6a3f8-9ca8-58de-8428-781e5a326c39', '9a977b25-b87a-5153-a7bd-be575da25290',
    '45bd7c77-20d1-4e96-9c89-5dbb22835c43', 'c8f7761c-66cf-446c-b1ea-a818a760a3fb',
    'bbb41843-ef82-463f-81cd-5209e4fb40a1',
}

def expected_profiles(sql,leaders):
    import sqlite3
    with sqlite3.connect(':memory:') as con:
        schema=Path(__file__).resolve().parents[1]/"Gameplay/CCB_StartProfiles.sql"
        con.executescript(schema.read_text('utf-8-sig')+sql.decode('utf-8-sig'))
        result={}
        for leader in leaders:
            if not con.execute("SELECT 1 FROM CCB_StartProfiles WHERE Scope='LEADER' AND Subject=? AND ReplaceTerrain=1",(leader,)).fetchone():
                raise ValueError('missing explicit profile '+leader)
            rows=con.execute("SELECT RuleType,Target,Radius,Minimum,Core FROM CCB_StartConditions WHERE Scope='LEADER' AND Subject=? ORDER BY RuleID",(leader,)).fetchall()
            result[leader]=dict(conditions=sum(r[0]!='RESOURCE' for r in rows),
                resources=[list(r[1:]) for r in rows if r[0]=='RESOURCE'])
        return result

def check_profile(profile,expected,bound,relaxed):
    resources=expected['resources']
    if profile[2:5]!=['configured',str(expected['conditions']),str(len(resources))] or len(bound)!=len(resources):
        raise ValueError('incorrect profile counts')
    for row,(resource,radius,minimum,core) in zip(bound,resources):
        if not core and resource in relaxed: minimum=0
        if row[:2]!=[resource,str(radius)] or int(row[3])!=minimum or int(row[2])<minimum:
            return False
    return profile[6]=='true'

def read_case(root):
    case=json.loads((root/'case.json').read_text('utf8'))
    sync=json.loads((root/'sync.json').read_text('utf8'))
    if not sync['synchronized'] or any(sync['lua_errors']) or not sync.get('research_traffic'):
        raise ValueError('incomplete gameplay evidence')
    layout=case.get('layout')
    human_slots=layout['seats'] if layout else (0,1)
    if layout and not case.get('advance'):
        raise ValueError('seat layouts require in-game turn receipts')
    if [case['leaders'][slot] for slot in human_slots]!=sync['leaders']:
        raise ValueError('unexpected human roster')
    required=REQUIRED
    if case.get('pack'):
        required=REQUIRED.difference({'bbb41843-ef82-463f-81cd-5209e4fb40a1'})|{case['pack']}
    if not required.issubset(sync['active']):
        raise ValueError('incomplete CCB or QA package set')
    audits=[]
    profile_sets=[]
    for side,seat in zip('AB',human_slots):
        database=(root/side/'Database.log').read_text('utf8',errors='replace')
        if '[Gameplay] ERROR:' in database or '[Gameplay]: Passed Validation.' not in database:
            raise ValueError(f'{side} gameplay database not validated')
        lines=(root/side/'Lua.log').read_text('utf8',errors='replace').splitlines()
        audits.append(parse_audit(lines))
        profile_sets.append([line.split('[CCB_PROFILE]')[-1].split() for line in lines if '[CCB_PROFILE]' in line])
        if layout:
            room=json.loads((root/'lan.json').read_text('utf8'))
            if room.get('human_slots')!=human_slots:
                raise ValueError('lobby plan reports other human slots')
            tag="LLQA|LAN|"+sync['room']+"|LAYOUT|"
            expected="|".join((str(seat),",".join(map(str,layout['teams'])),"v1",
                str(human_slots[0]),str(case['seed'])+':'+str(case['game_seed']),
                ",".join(map(str,layout['order']))))
            seen=[line.split(tag,1)[1].strip() for line in lines if tag in line]
            if seen!=[expected]:
                raise ValueError(f"{side} did not confirm the actual native lobby layout")
            if side=="A":
                events=[line.split(f"LLQA|LAN|{sync['room']}|",1)[1].strip() for line in lines
                        if f"LLQA|LAN|{sync['room']}|" in line]
                slot_event=f"HOST_SLOT|{seat}"
                if events.count(slot_event)!=1:
                    raise ValueError("missing native host seat readback")
                if seat and events[:events.index(slot_event)].count(f"HOST_SWAP|0|{seat}")!=1:
                    raise ValueError("missing native host slot change")
    a,b=audits
    diff=list(differences(a,b))
    if diff or profile_sets[0]!=profile_sets[1]:
        raise ValueError(f'clients differ: {diff[:2]}')
    if a.seeds!=str(case['seed'])+':'+str(case['game_seed']) or a.map_script.lower()!=case['script'].lower():
        raise ValueError('unexpected game or map seed/script')
    order=tuple(layout['order']) if layout else (0,1)
    slots=range(len(case['leaders']))
    if a.order!=order or len(profile_sets[0])!=len(slots) or {i for kind,i in a.starts if kind=='major'}!=set(slots):
        raise ValueError('unexpected seat order or missing profile evidence')
    if case.get("advance"):
        first=sync["turn"]
        start_list=','.join(str(a.starts['major',i]) for i in slots)
        suffix=""
        if layout:
            project_parts=sync["project"].split(";")
            if len(project_parts)!=4:
                raise ValueError("missing native team, axis or landmass receipt")
            areas=tuple(map(int,project_parts[3].split(",")))
            if len(areas)!=len(slots) or any(area<0 for area in areas):
                raise ValueError("invalid native starting landmass")
            suffix=";"+','.join(map(str,layout['teams']))+";"+str(layout['team_axis'])+";"+','.join(map(str,areas))
            if layout["team_axis"]==1:
                east=[a.starts["major",slot]%a.width >= a.width/2 for slot in slots]
                for left,right in combinations(slots,2):
                    same_team=layout["teams"][left]==layout["teams"][right]
                    if same_team != (east[left]==east[right]):
                        raise ValueError("team starts do not match the east/west split")
                    if (same_team and a.map_script.lower()=="continents.lua"
                            and areas[left]!=areas[right]):
                        raise ValueError("allies started on different landmasses")
        expected_turns=[f"{t},{start_list}{suffix}" for t in range(first,first+case['advance']+1)]
        if sync.get("project")!=expected_turns[-1]:raise ValueError("peer turn proof missing")
        for seat,side in zip(human_slots,"AB"):
            text=(root/side/"Lua.log").read_text("utf8",errors="replace")
            receipts=[s.split("[CCB_LAN_TURN]")[1].split() for s in text.splitlines() if "[CCB_LAN_TURN]" in s]
            if receipts!=[[str(seat),r] for r in expected_turns]:raise ValueError("advance or starting plot mismatch")
    final,=[r for r in a.rules if r[0]=='final']
    info=dict(zip(final[2::2],final[3::2]))
    band=int(info['richness'])
    if band not in (1,2,3) or band!=case.get('band',2):
        raise ValueError('wrong richness')
    spacing=case.get('spacing',0)
    closest=min(plot_distance(a,a.starts['major',x],a.starts['major',y])
                for x,y in combinations(slots,2))
    if spacing and (closest<spacing or not any('BBMDistance = ' in l and l.split()[-1]==str(spacing) for l in lines)):
        raise ValueError('spacing was not applied')
    distinct,topology=inspect_changes(a,band)
    overlap=sum(int(row[3]) for row in a.rules if row[0]=='overlap')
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
        start=a.starts['major',slot]
        if start!=int(who[5])+a.width*int(who[6]):
            raise ValueError('different starting plot')
        bound=[r for r in a.rules if r[:2]==('binding',str(slot))]
        if case.get('pack'):
            expected=case['profiles'][leader]
            relaxed={r[3] for r in a.rules if r[:2]==('resource_relaxation',str(slot))}
            valid=check_profile(prof,expected,[list(r[2:]) for r in bound],relaxed)
            if layout:
                rules=[r for r in a.rules if r[:2]==('condition',str(slot))]
                valid=valid and len(rules)==expected['conditions'] and all(
                    r[-1]=='true' and (r[-3]!='T1' or r[-2]=='true') for r in rules)
            kind=''.join(str(int(int(n)>0)) for n in prof[3:5])
            resource=','.join(r[2] for r in bound)
            minimum=','.join(r[5] for r in bound)
        else:
            kind,terrain,resource={
                'LEADER_MANSA_MUSA':('10','TERRAIN_DESERT',None),
                'LEADER_MER_MANNERHEIM':('11','TERRAIN_TUNDRA','RESOURCE_DEER'),
                'LEADER_AMBIORIX':('01',None,'RESOURCE_STONE'),
                'LEADER_TRAJAN':('00',None,None)}[leader]
            if ''.join(prof[3:5])!=kind:
                raise ValueError('wrong profile')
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
            if not all(map(math.isfinite,fields.values())):
                raise ValueError('non-finite yield audit')
            def meets(prefix):
                return fields[prefix+'tiles']>0 and all(fields[prefix+k]+1e-8>=fields['floor_'+k] for k in ('food','prod'))
            if a.outcome[0]=='target' and any(fields[k]+1e-8<fields['target_'+k] for k in ('food','prod')):
                raise ValueError('target status below the actual target')
            rows.append(dict(case=signature,run=root.name,seed=case['seed'],game=case['game_seed'],leader=leader,
                seat=slot,terrain=prof[5],binding=bool(valid),resource=resource or '',count=','.join(r[4] for r in bound),
                x=who[5],y=who[6],profile={'10':'A','01':'B','11':'AB','00':'none'}[kind],
                minimum=minimum if resource else '',resource_edits=resource_edits,
                order='>'.join(map(str,a.order)),research=sync['research_traffic'],turn=sync['turn'],end_turn=sync['turn']+case.get('advance',0),
                zone='R1-3' if row[3]=='1' else 'R4-6',before=meets('before_'),after=meets(''),
                **fields,edits=who[10],budget=who[12],status=a.outcome[0],plots=a.width*a.height,
                map_script=a.map_script,width=a.width,height=a.height,band=band,spacing=spacing,
                overlap=overlap,distinct_plots=distinct,topology_edits=topology,contacts=info['climate_contacts'],
                distance=closest,attempts=attempts,failed_attempts=failed,relaxation=who[8],
                base_budget=who[14],extra_used=who[16],fallback=fallback,
                layout=layout['name'] if layout else 'duel', host=human_slots[0],
                team=layout['teams'][slot] if layout else '', area=areas[slot] if layout else '',
                city_states=sum(kind=='minor' and pos>=0 for (kind,_),pos in a.starts.items())))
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
