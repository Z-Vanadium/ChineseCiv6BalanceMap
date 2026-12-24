"""Single private XP2 client. Real map, no simulated peer or network claims."""
import argparse
from datetime import datetime
from pathlib import Path
import json, os, shutil, subprocess, time, uuid
import ccb_lan as lan
from ccb_lan import twins
from compare_sync_logs import parse_audit
from ccb_seed_report import inspect_changes, REQUIRED, distance
ll,pr=twins.ll,twins.pr

def private_stage(db,target,mods):
    group=lan.stage(db,target,mods)
    # Turn on the same detailed snapshot logging as LAN only in this copy.
    f=target/'CCB_Map_V11_Multiplayer_Test/Data/BBS Maps/Utility/CCB_RegionalCompensation.lua'
    old=b'local syncAudit = GameConfiguration and'
    src=f.read_bytes()
    if src.count(old)!=1: raise ValueError('unexpected map audit switch')
    f.write_bytes(src.replace(old,b'local syncAudit = true or GameConfiguration and'))
    # Query native IsLake before any six-ring edits, only in the isolated fixture.
    mark=b'logSyncPlots("before")'
    data=f.read_bytes()
    if data.count(mark)!=1: raise ValueError("unexpected snapshot hook")
    f.write_bytes(data.replace(mark,mark+b"""
        for y=0,height-1 do
            local cells={}
            for x=0,width-1 do
                local plot=Map.GetPlot(x,y)
                cells[x+1]=plot:IsWater() and (plot:IsLake() and "L" or "S") or "."
            end
            print("[CCB_WATER]", y, table.concat(cells))
        end"""))
    return group

def selection(script,group,case):
    roster=(ll.HERE/'lan_roster.lua').read_text('utf8')
    count=len(case['leaders'])
    requested='{"LOWLOAD_LEADER_A","LOWLOAD_LEADER_B"}'
    if requested not in roster or 'for id=0,1 do' not in roster:
        raise ValueError('changed roster template')
    roster=roster.replace(requested,'{'+','.join(map(json.dumps,case['leaders']))+'}')
    roster=roster.replace('for id=0,1 do','for id=0,#requested-1 do')
    if count==8:
        for key,value,expected in [('SetMaxMajorPlayers(2)','SetMaxMajorPlayers(8)',1),
                ('SetParticipatingPlayerCount(2)','SetParticipatingPlayerCount(8)',2),
                ('"CITY_STATE_COUNT", 2','"CITY_STATE_COUNT", 12',1)]:
            if script.count(key)!=expected:raise ValueError('changed fixture: '+key)
            script=script.replace(key,value)
    roster=roster.replace('SlotStatus.SS_OPEN','SlotStatus.SS_COMPUTER')
    first=script.index('    PlayerConfigurations[0]:SetSlotStatus(')
    last=script.index('    g_GameParameters:FullRefresh()',first)
    script=lan.fixture(script[:first]+roster+'\n'+script[last:],case['seed'],case['script'],
                       case['size'],case['band'],case['spacing'])
    return lan.setup(script,group)

def settled(lines,case):
    """Authenticate each new seed using the original retry request and the subsequent map audit."""
    starts=[i for i,l in enumerate(lines) if '[CCB_SYNC] begin' in l]
    if not starts or len(starts)>4: raise ValueError('missing map or too many retries')
    attempts=[]
    for j,i in enumerate(starts):
        section=lines[i:starts[j+1] if j+1<len(starts) else None]
        audit=parse_audit(section)
        seed,game=map(int,audit.seeds.split(':'))
        if (not j and (seed,game)!=(case['seed'],case['seed']-1)) or audit.map_script.lower()!=case['script'].lower():
            raise ValueError('wrong original seeds or map')
        if audit.order!=tuple(range(len(case["leaders"]))): raise ValueError('wrong single-player order')
        if any(seed == attempt[0] for attempt in attempts):
            raise ValueError('native retry reused a map seed')
        if j+1<len(starts):
            events=[l.split('[CCB_RETRY] restarting')[-1].split() for l in section if '[CCB_RETRY] restarting' in l]
            if audit.outcome[0]!='failed' or events!=[[str(j+1),str(seed)]]:
                raise ValueError('unverified native restart')
        else:
            result=[l.split('[CCB_RETRY] settled')[-1].split() for l in section if '[CCB_RETRY] settled' in l]
            exhausted=[l.split('[CCB_RETRY] exhausted')[-1].split() for l in section if '[CCB_RETRY] exhausted' in l]
            if audit.outcome[0] in ('target','within_tolerance'):
                if result!=[[audit.outcome[0]]] or exhausted:
                    raise ValueError('missing final native settlement')
            elif audit.outcome[0]!='failed' or result or j!=3 or exhausted!=[['3',str(seed)]]:
                raise ValueError('missing native retry exhaustion')
        attempts.append([seed,game,audit.outcome[0]])
    return attempts,audit,section

def await_turn(seat,watch,case):
    end=time.monotonic()+420
    while seat.game.alive() and time.monotonic()<end:
        watch.check()
        lines=(seat.logs/'Lua.log').read_text('utf8',errors='replace').splitlines()
        events=[l for l in lines if '[CCB_RETRY]' in l]
        if events and any(key in events[-1] for key in ('settled','exhausted')):
            attempts,audit,_=settled(lines,case)
            pr.record(seat.folder/'maps.json',attempts)
            seat.game.ready(time.monotonic()+25)
            return audit.seeds
        time.sleep(1)
    raise TimeoutError('single-player map did not settle')

def play(seat,seeds):
    # The shared probe uses a fixed pair. Specialize both expected seeds locally.
    src=(ll.HERE/'probe.cjs').read_text('utf8')
    expected='LLQA|CONFIG|RULESET_EXPANSION_2|12122027|12122026'
    if src.count(expected)!=1: raise ValueError('unexpected shared probe')
    script=src.replace(expected,'LLQA|CONFIG|RULESET_EXPANSION_2|'+seeds.replace(':','|'))
    script=script.replace("require('../A-C6-Mod/", "require('"+ll.HERE.parent.as_posix()+"/A-C6-Mod/")
    script=script.replace('path.join(__dirname,','path.join('+json.dumps(str(ll.HERE))+',')
    file=seat.folder/'ccb-probe.cjs'
    file.write_text(script,'utf8')
    seat.game.ready(time.monotonic()+20)
    env=dict(os.environ,CIV6_QA_OUT=str(seat.folder),CIV6_QA_PORT='4318',CIV6_QA_PID=str(seat.game.pid),
             CIV6_QA_PRIVATE_LOADER='1.5.5',CIV6_QA_IDLE='10',CIV6_QA_TURNS=str(seat.turns))
    with (seat.folder/'driver.log').open('wb') as log:
        subprocess.run(['node',str(file)],env=env,stdout=log,stderr=subprocess.STDOUT,check=True,
                       creationflags=subprocess.CREATE_NO_WINDOW,timeout=300)

def verify(root):
    case=ll.load(root/'case.json')
    receipt=ll.load(root/'single.json')
    if not ll.load(root/'background/restored.json')['restored'] or receipt['exit']['forced'] or receipt['exit']['exit_code']:
        raise ValueError('client did not exit cleanly')
    required=REQUIRED
    if case.get('pack'):
        required=REQUIRED.difference({'bbb41843-ef82-463f-81cd-5209e4fb40a1'})|{case['pack']}
    if receipt['lua_errors'] or not required.issubset(receipt['active']):
        raise ValueError('runtime errors or missing packages')
    db=(root/'A/Database.log').read_text('utf8',errors='replace')
    if '[Gameplay] ERROR:' in db or '[Gameplay]: Passed Validation.' not in db: raise ValueError('gameplay database')
    lines=(root/'A/Lua.log').read_text('utf8',errors='replace').splitlines()
    attempts,audit,lines=settled(lines,case)
    final,=[r for r in audit.rules if r[0]=='final']
    if int(final[final.index('richness')+1])!=case['band']: raise ValueError('wrong richness')
    edits,topology=inspect_changes(audit,case['band'])
    profiles=[l.split('[CCB_PROFILE]')[1].split() for l in lines if '[CCB_PROFILE]' in l]
    if [p[1] for p in profiles]!=case['leaders'] or any(p[2]!='configured' for p in profiles):
        raise ValueError('profile mismatch')
    if audit.outcome[0] in ('target','within_tolerance') and any(p[-1]!='true' for p in profiles):
        raise ValueError('passed audit with unsatisfied terrain')
    if case.get("pack") and audit.outcome[0] in ("target","within_tolerance"):
        from ccb_seed_report import check_profile
        for prof in profiles:
            bound=[list(r[2:]) for r in audit.rules if r[:2]==("binding",prof[0])]
            relaxed={r[3] for r in audit.rules if r[:2]==('resource_relaxation',prof[0])}
            if not check_profile(prof,case['profiles'][prof[1]],bound,relaxed):
                raise ValueError("resource check failed")
    result=dict(status=audit.outcome[0],mode='single',attempts=attempts,order=audit.order,edits=edits,topology=topology,
                profiles=profiles,distance=distance(audit),rows=[r for r in audit.rules if r[0]!='edit'])
    pr.record(root/'ccb-result.json',result)
    print(root.name,result['status'],profiles,flush=True)
    return int(result['status'] not in ('target','within_tolerance'))

def run(case,turns):
    root=ll.RUNS/('qa-'+datetime.now().strftime('%Y%m%d-%H%M%S-')+uuid.uuid4().hex[:6])
    required=REQUIRED
    if lan.pack:
        from ccb_seed_report import expected_profiles
        import hashlib
        case['pack']=lan.qa
        case['sql']=hashlib.sha256(lan.profile_sql()).hexdigest()
        case['profiles']=expected_profiles(lan.profile_sql(),case['leaders'])
        required=REQUIRED.difference({'bbb41843-ef82-463f-81cd-5209e4fb40a1'})|{lan.qa}
    args=twins.parse(['--profile','background','--loader','1.5.5','--turns',str(turns)]
                     +[v for guid in sorted(required) for v in ('--mod',guid)])
    twins.enable_selected=private_stage
    twins.separate_setup=lambda script,group:selection(script,group,case)
    info=ll.preflight()
    twins.lan_port.prerequisites(args.loader)
    ll.queue._resource_guard(ll.queue.probe_resources())
    failure=None
    with ll.leases.claim(['local'],ll.OWNER,run_root=root) as lease:
        ll.verify_external(ll.leases.status(),lease.token,os.getpid())
        ll.idle()
        root.mkdir()
        print(root,flush=True)
        pr.record(root/'batch.json',{**info,'token':lease.token,'owner':ll.OWNER,'action':'ccb-single'})
        pr.record(root/'case.json',case)
        guard=root/'background'
        guard.mkdir()
        pr.backup(ll.APP,ll.SAVES,guard)
        seats=[]
        watch=twins.twin_guard.Watch(seats,root)
        try:
            watch.start()
            try:
                seat=lan.ProfileSeat(root/'A','127.0.0.2',args)
                seats.append(seat)
                seat.launch(watch)
                seat.enter()
                play(seat,await_turn(seat,watch,case))
                watch.check()
            finally:
                watch.stop()
                for seat in seats: seat.game.stop()
        except BaseException as exc:
            pr.record(root/'failure.json',dict(reason=watch.error or str(exc)))
            failure=exc
        finally:
            ll.idle()
            pr.restore(ll.APP,ll.SAVES,guard)
            for seat in seats:
                for name in ('Lua.log','Database.log','LoadGameViewState.log'):
                    if (seat.logs/name).is_file(): shutil.copy2(seat.logs/name,seat.folder/name)
    if failure is not None: raise failure
    pr.record(root/'single.json',seat.validate())
    return verify(root)

if __name__=='__main__':
    p=argparse.ArgumentParser()
    p.add_argument('--verify',type=Path)
    p.add_argument('--run',action='store_true')
    p.add_argument('--seed',type=int,default=1405)
    p.add_argument('--map',choices=['Archipelago_XP2.lua','Continents.lua','Pangaea.lua','InlandSea.lua','Highlands_XP2.lua','Lakes.lua'],default='Continents.lua')
    p.add_argument('--size',choices=['DUEL','TINY','SMALL','STANDARD'],default='DUEL')
    p.add_argument('--band',type=int,choices=(1,2,3),default=2)
    p.add_argument('--spacing',type=int,choices=[0,*range(6,16)],default=0)
    p.add_argument('--turns',type=int,default=2)
    p.add_argument('--pack',type=Path)
    p.add_argument('--cache-run',type=Path)
    roster=p.add_mutually_exclusive_group()
    roster.add_argument('--other',action='store_true')
    roster.add_argument('--leaders',nargs='+',metavar='LEADER',help='two or eight distinct leader IDs from the external pack')
    a=p.parse_args()
    if a.verify: raise SystemExit(verify(a.verify))
    if a.pack:
        from build_binding_pack import GUID
        lan.pack=a.pack.resolve()
        manifest,=lan.pack.glob("*.modinfo")
        lan.qa=lan.ET.parse(manifest).getroot().get("id")
        if lan.qa!=GUID: p.error("unexpected pack")
    if a.cache_run:
        if not (a.cache_run/'background/restored.json').is_file():p.error('cache profile still active')
        profile=Path(ll.load(a.cache_run/'A/profile-location.json')['path'])
        if profile.resolve()!=profile or profile.parent!=lan.base.parents[1]/'tmp':p.error('invalid cache')
        lan.cache=profile/twins.DOCS/'Mods'
    if a.leaders:
        import re
        if not a.pack or len(a.leaders) not in (2,8) or len(set(a.leaders))!=len(a.leaders) or not all(re.fullmatch(r'LEADER_[A-Za-z0-9_]+',s) for s in a.leaders):
            p.error('specify two or eight distinct external leader IDs and --pack')
        if len(a.leaders)==8 and a.size!='STANDARD':p.error('eight leaders require STANDARD')
    if not a.run or not 2<=a.seed<=2147483647: p.error('explicit --run and valid seed required')
    raise SystemExit(run(dict(seed=a.seed,script=a.map,size=a.size,band=a.band,spacing=a.spacing,
                              leaders=a.leaders or (lan.leaders[2:] if a.other else lan.leaders[:2])),a.turns))
