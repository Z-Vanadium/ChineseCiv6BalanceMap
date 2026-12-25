"""Private Civ6LowLoad LAN fixtures. No changes to the shared mod catalog."""
from pathlib import Path
import sys,sqlite3,shutil,json,hashlib,xml.etree.ElementTree as ET
here=Path(__file__).resolve().parent
base=here.parents[2]
sys.path.insert(0,str(base/'Civ6LowLoad'))
import twins, os, argparse, time
from compare_sync_logs import differences,parse_audit
qa='bbb41843-ef82-463f-81cd-5209e4fb40a1'
leaders=['LEADER_MANSA_MUSA','LEADER_MER_MANNERHEIM','LEADER_AMBIORIX','LEADER_TRAJAN']
# Deduplicate only immutable media between private test profiles on the same volume.
assets={}
cache=None
pack=None
resource_minimum=1

def profile_sql():
    data=((pack or here/'lan_fixture')/'Profiles.sql').read_bytes()
    if resource_minimum!=1:
        if data.count(b"',3,1,1)")!=2:
            raise ValueError("unexpected resource template")
        data=data.replace(b"',3,1,1)",f"',3,{resource_minimum},1)".encode())
    return data
def digest(p):
    with p.open('rb') as f:
        return hashlib.file_digest(f,'sha256').hexdigest()

def copy(src,dst):
    p=Path(src)
    if p.suffix.lower() in {'.blp','.dds','.bk2','.wem','.bnk','.tex'} or p.name.startswith('TEXTURE_'):
        key=(p,p.stat().st_size,p.stat().st_mtime_ns)
        if cache and key not in assets:
            rel=Path(dst).relative_to(next(q for q in Path(dst).parents if q.name=='Mods'))
            source=cache/rel
            if (source.is_file() and source.resolve()==source and source.stat().st_size==key[1]
                    and digest(source)==digest(p)):
                assets[key]=source
        if key in assets and Path(assets[key]).is_file():
            os.link(assets[key],dst)
            return dst
        assets[key]=dst
    return shutil.copyfile(src,dst)

ccb=base/'CCB'
proj=here.parent
fix=proj/'compat/full-stack-20261106'
ids={'8af4fe8e-5406-7d72-d9d6-a8f5d1b66e00':'86b6a3f8-9ca8-58de-8428-781e5a326c39','8af4fe8e-5406-7d72-d9d6-a8f5d1b66e30':'9a977b25-b87a-5153-a7bd-be575da25290','8af4fe8e-5406-7d72-d9d6-a8f5d1b66e10':'45bd7c77-20d1-4e96-9c89-5dbb22835c43'}
beta='c8f7761c-66cf-446c-b1ea-a818a760a3fb'
def stage(db,target,mods):
    assert target.resolve().is_relative_to(base.parents[1]/'tmp') and db.resolve().is_relative_to(base.parents[1]/'tmp')
    for kind,item in [('core','3556314860'),('expanded','3556373611')]:
        dest=target/kind
        shutil.copytree(twins.WORKSHOP/item,dest,copy_function=copy,ignore=shutil.ignore_patterns('.git'))
        for e in json.loads((fix/'manifest.json').read_text('utf8'))['files']:
            if e['kind']==kind:
                path=dest/e['path']
                assert hashlib.sha256(path.read_bytes()).hexdigest()==e['baseline_sha256']
                shutil.copyfile(fix/kind/e['path'],path)
                assert hashlib.sha256(path.read_bytes()).hexdigest()==e['candidate_sha256']
        info,=dest.glob('*.modinfo')
        s=info.read_text('utf-8-sig')
        for a,b in ids.items():s=s.replace(a,b)
        info.write_text(s,'utf8')
    shutil.copytree(ccb/'CCB新文明WIP/torelease/2.1.4-workshop-20261216/CCB新文明WIP',target/'Beta214',copy_function=copy)
    # Keep the same map file list as the multiplayer candidate, without depending on its archive.
    dest=target/'CCB_Map_V11_Multiplayer_Test'
    manifest=proj/'CCB Maps.modinfo'
    files={Path(f.text) for f in ET.parse(manifest).findall('./Files/File')}
    for rel in sorted(files|{Path(manifest.name)}):
        assert not rel.is_absolute() and '..' not in rel.parts
        (dest/rel).parent.mkdir(parents=True,exist_ok=True)
        copy(proj/rel,dest/rel)
    shutil.copytree(pack or here/'lan_fixture',target/'CCB_Binding_QA')
    (target/'CCB_Binding_QA/Profiles.sql').write_bytes(profile_sql())
    with sqlite3.connect(db) as con:
        for f in target.glob('*/*.modinfo'):
            m=ET.parse(f).getroot()
            guid=m.get('id').lower()
            assert guid in mods
            row=con.execute('select ScannedFileRowId from Mods where lower(ModId)=?',(guid,)).fetchall()
            if row:
                (i,),=row
                con.execute('update ScannedFiles set Path=?,LastWriteTime=0 where ScannedFileRowId=?',(f.as_posix(),i))
                con.execute('update Mods set Version=? where ScannedFileRowId=?',(int(m.get('version')),i))
            else:
                i=con.execute('insert into ScannedFiles(Path,LastWriteTime) values(?,0)',(f.as_posix(),)).lastrowid
                con.execute('insert into Mods(ScannedFileRowId,ModId,Version) values(?,?,?)',(i,guid,int(m.get('version'))))
    return twins.pr.fixture_group(db,mods)
setup=twins.separate_setup
_base_seat=twins.Seat

class ProfileSeat(_base_seat):
    """One full recheck after a private mod catalog rescan. Never retry game creation."""
    def driver(self, frontend):
        import subprocess
        try:
            return super().driver(frontend)
        except subprocess.CalledProcessError as exc:
            receipt=self.folder/'failure.json'
            if (not frontend or exc.returncode!=3 or not receipt.is_file()
                    or (self.folder/'step-10001.json').exists()
                    or json.loads(receipt.read_text("utf8")).get('message')!=
                       "XP1, XP2 and selected mod list did not settle"):
                raise
            prepare=self.folder/'prepare.lua'
            original=prepare.read_text("utf8")
            if "Network.HostGame" in original or "Modding.SetCurrentModGroup" not in original:
                raise
            # The requested group may have just been applied asynchronously.
            # Preserve the first evidence, then reapply the identical allow-list.
            previous=self.folder/'before-catalog-retry'
            previous.mkdir()
            for f in [receipt,self.folder/'frontend.log',*self.folder.glob('step-2????.json')]:
                if f.is_file():
                    f.rename(previous/f.name)
            print(self.folder.name,"rechecking private catalog before host",flush=True)
            return super().driver(True)

def resident_limit(game):
    """Use a smaller private working set. Keep all shared guard thresholds intact."""
    import ctypes as ct
    kernel=ct.WinDLL("kernel32.dll",winmode=0x800,use_last_error=True)
    call=kernel.SetProcessWorkingSetSizeEx
    call.argtypes=[ct.c_void_p,ct.c_size_t,ct.c_size_t,ct.c_ulong]
    if not call(int(game.handle),64<<20,512<<20,4):
        raise ct.WinError(ct.get_last_error())
    return dict(minimum_mib=64,maximum_mib=512,limit="resident",pid=game.pid)

def verify(root):
    receipt=json.loads((root/'sync.json').read_text('utf8'))
    case=json.loads((root/'case.json').read_text('utf8'))
    assert receipt['synchronized'] and receipt['lua_errors']==[0,0] and receipt['research_traffic']
    seats=case.get('layout',{}).get('seats',(0,1))
    assert receipt['leaders']==[case['leaders'][slot] for slot in seats] and case.get('pack',qa) in receipt['active']
    audits=[]
    for side in 'AB':
        log=(root/side/'Lua.log').read_text('utf8',errors='replace').splitlines()
        audit=parse_audit(log)
        audits.append(audit)
        order=tuple(case.get('layout',{}).get('order',(0,1)))
        assert audit.order==order and audit.seeds==str(case['seed'])+':'+str(case['seed']-1)
        profiles=[line.split('[CCB_PROFILE]')[1].strip().split() for line in log if '[CCB_PROFILE]' in line]
        for slot,leader in enumerate(case['leaders']):
            if case.get('pack'): continue
            i=leaders.index(leader)
            match,=[a for a in profiles if a[0]==str(slot)]
            assert match[1:5]==[leader,'configured',str(int(i<2)),str(int(i in (1,2)))],match
    a,b=audits
    diff=list(differences(a,b))
    if diff:raise ValueError(str(diff[:3]))
    from ccb_seed_report import read_case
    checks=read_case(root)
    rows=[r for r in a.rules if r[0] in ('slot','binding','audit','final')]
    summary={**case,'status':a.outcome[0],'order':a.order,'plots':a.width*a.height,
             'edits':a.edits,'synchronized':True,'profiles':profiles,'rows':rows}
    (root/'ccb-result.json').write_text(json.dumps(summary,indent=2),'utf8')
    print(root.name,summary['status'],profiles,flush=True)
    return 0 if summary['status'] in ('target','within_tolerance') and all(r['binding'] and r['after'] for r in checks) else 1

def fixture(script,seed,map_script,size,band,spacing):
    # Set lobby parameters only in the private front-end fixture.
    for key,value in [('12122027',str(seed)),('12122026',str(seed-1)),
                      ('MAPSIZE_DUEL','MAPSIZE_'+size),('Pangaea.lua',map_script)]:
        if script.count(key)!=1: raise ValueError('fixture changed: '+key)
    anchor='    HideGameSetup()'
    if script.count(anchor)!=1: raise ValueError('fixture changed: '+anchor)
    script=script.replace('12122026','GAME_SEED_PLACEHOLDER').replace('12122027',str(seed)).replace('GAME_SEED_PLACEHOLDER',str(seed-1))
    return script.replace('MAPSIZE_DUEL','MAPSIZE_'+size).replace('Pangaea.lua',map_script).replace(
        anchor, f'    MapConfiguration.SetValue("resources", {band})\n'
                f'    MapConfiguration.SetValue("BBMMinDistance", {spacing})\n'+anchor)

def run_when_available(opts, wait):
    if not wait:
        return twins.run(opts)
    from agent_check import local_state
    lease=twins.ll.leases
    deadline=time.monotonic()+wait
    last=None
    while time.monotonic()<deadline:
        state=local_state(lease.status(),lease.LOCAL)
        if state not in ('clear','occupied'):
            raise RuntimeError('Local test slot is '+state)
        available,commit=twins.twin_guard.memory()
        if state=='clear' and available>=7400 and commit>=18900:
            try:
                return twins.run(opts)
            except lease.Busy as exc:
                if exc.reason not in ('occupied','game-running') or opts.run_root.exists():
                    raise
                state=exc.reason
        if state!=last:
            print('Waiting for a local test slot:',state,'RAM',available,'MiB; commit',commit,'MiB',flush=True)
            last=state
        time.sleep(min(1,max(0,deadline-time.monotonic())))
    raise TimeoutError('No free background test slot within the requested wait')


def run(seed,pair,map_script,size,band,spacing,layout=None,wait=0):
    def configure(script,group):
        script=fixture(script,seed,map_script,size,band,spacing)
        if layout and 'local requested={"' in script:
            script=layout.configure(script)
        return setup(script,group)
    twins.Seat=ProfileSeat
    twins.enable_selected=stage
    twins.twin_guard.limit_resident=resident_limit
    twins.separate_setup=configure
    args=['--lan-sync','--quiet-lobby','--plugin','--loader','1.5.5','--profile','background','--tick','150','--leaders',*pair]
    for guid in [*ids.values(),beta,qa]:args+=['--mod',guid]
    if pack:args+=['--lan-scenario',str(here/'lan_map_turns')]
    opts=twins.parse(args)
    opts.guard_carousel=True
    if layout:
        opts.human_slots=layout.seats
        opts.lobby_fixture=layout.lobby
        opts.core_bytes=layout.core()
    case=dict(seed=seed,game_seed=seed-1,leaders=pair,script=map_script,size=size,band=band,spacing=spacing,
        sql=hashlib.sha256(profile_sql()).hexdigest(),minimum=resource_minimum,
        compensation=hashlib.sha256((proj/'Data/BBS Maps/Utility/CCB_RegionalCompensation.lua').read_bytes()).hexdigest())
    if pack:
        case['pack']=qa
        case['advance']=2
        from ccb_seed_report import expected_profiles
        if layout:
            from ccb_lan_layout import ROSTER
            case['layout']=layout.evidence()
            case['leaders']=list(ROSTER)
        case['profiles']=expected_profiles(profile_sql(),case['leaders'])
    rc=run_when_available(opts,wait)
    root=opts.run_root
    if root.exists():(root/'case.json').write_text(json.dumps(case,indent=2),'utf8')
    return rc or verify(root)

if __name__=='__main__':
    from ccb_lan_layout import LAYOUTS
    parser=argparse.ArgumentParser()
    parser.add_argument('--verify',type=Path)
    parser.add_argument('--wait',type=int,default=0,metavar='SECONDS',help='wait for the local slot and RAM without creating a run')
    parser.add_argument('--layout',choices=tuple(LAYOUTS),help="four major seats, two real clients and two AI")
    parser.add_argument('--pack',type=Path,help='trusted local external profile pack')
    parser.add_argument('--cache-run',type=Path)
    parser.add_argument('--seeds',nargs='+',type=int)
    parser.add_argument('--map',default='Pangaea.lua',choices=['Pangaea.lua','Archipelago_XP2.lua','Continents.lua','Highlands_XP2.lua','InlandSea.lua','Island_Plates.lua','Terra.lua','Seven_Seas.lua'])
    parser.add_argument('--size',default='SMALL',choices=['DUEL','TINY','SMALL','STANDARD'])
    parser.add_argument('--band',type=int,choices=[1,2,3],default=2)
    parser.add_argument('--spacing',type=int,choices=[0,*range(6,16)],default=0)
    parser.add_argument('--minimum',type=int,default=1,choices=range(1,7),help="private resource stress test")
    parser.add_argument('--pair',choices=['cold','reverse','other','matrix'],default='cold')
    a=parser.parse_args()
    if not 0<=a.wait<=3600:
        parser.error('--wait must be between 0 and 3600 seconds')
    resource_minimum=a.minimum
    if a.pack:
        pack=a.pack.resolve()
        manifest,=pack.glob('*.modinfo')
        qa=ET.parse(manifest).getroot().get('id')
        from build_binding_pack import GUID
        if qa!=GUID or a.minimum!=1:parser.error('expected unmodified leader pack')
    if a.cache_run:
        assert (a.cache_run/'background/restored.json').is_file()
        profile=Path(json.loads((a.cache_run/'A/profile-location.json').read_text())['path'])
        assert profile.resolve()==profile and profile.parent==base.parents[1]/'tmp'
        cache=profile/twins.DOCS/'Mods'
    if a.verify:sys.exit(verify(a.verify))
    if not a.seeds:parser.error('--seeds or --verify required')
    pairs={'cold':leaders[:2],'reverse':leaders[1::-1],'other':leaders[2:]}
    layout=LAYOUTS.get(a.layout)
    if layout and (not a.pack or a.size in ('DUEL','TINY') or (layout.team_axis and a.map not in ('Continents.lua','Pangaea.lua','InlandSea.lua'))):
        parser.error('--layout requires a full profile pack and Small or Standard; team-axis placement requires a supported map')
    result=0
    for j,seed in enumerate(a.seeds):
        pair=layout.leaders if layout else pairs[a.pair if a.pair!='matrix' else ('cold','other','reverse')[j%3]]
        if not 2<=seed<=2147483647:parser.error('seed outside range')
        rc=run(seed,pair,a.map,a.size,a.band,a.spacing,layout,a.wait)
        if rc>1:sys.exit(rc)
        result=max(rc,result)
    sys.exit(result)
