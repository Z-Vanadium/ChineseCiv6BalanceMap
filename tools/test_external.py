"""SQL-driven replay on synthetic hexes. No game or network claims."""
from pathlib import Path
import random,sqlite3,sys,collections
from lupa.lua51 import LuaRuntime
here=Path(__file__).resolve().parent
db=sqlite3.connect(':memory:')
db.row_factory=sqlite3.Row
db.execute('PRAGMA foreign_keys=ON')
for path in [here.parent/'Gameplay/CCB_StartProfiles.sql',here/'lan_fixture/Profiles.sql']:
    db.executescript(path.read_text('utf-8-sig'))
assert not db.execute('PRAGMA foreign_key_check').fetchall()
assert db.execute('select count(*) from CCB_StartProfiles').fetchone()[0]==4

def replay(seed,other,reverse):
    rng=random.Random(seed)
    lua=LuaRuntime(unpack_returned_tuples=True)
    def include(name):
        f=here.parent/'Data/BBS Maps/Utility'/(name+'.lua')
        lua.execute((f if f.exists() else here.parent/'UI'/f.name).read_text('utf-8-sig'))
    g=lua.globals()
    records=[]
    g.print=lambda *args: records.append(args)
    g.include=include
    lua.execute((here/'prototype_fixture.lua').read_text('utf8'))
    include('CCB_RegionalCompensation')
    g.query=lambda sql:lua.table_from([dict(row) for row in db.execute(sql)],recursive=True)
    g.roll=lambda n,*_: rng.randrange(int(n))
    g.other,g.reverse=other,reverse
    result=lua.execute("""
    DB={Query=query}
    local r=CCB_StartRules
    r.Load()
    TerrainBuilder.GetRandomNumber=roll
    local a=Fixture.addPlayer(0,8,8,other and "LEADER_AMBIORIX" or "LEADER_MANSA_MUSA")
    local b=Fixture.addPlayer(1,17,8,other and "LEADER_TRAJAN" or "LEADER_MER_MANNERHEIM")
    local pa,pb=r.Profile(a.CivilizationLeader,""),r.Profile(b.CivilizationLeader,"")
    assert(pa.replaceTerrain and pb.replaceTerrain)
    assert(#pa.conditions==(other and 0 or 1) and #pb.conditions==(other and 0 or 1))
    assert(#pa.resources==(other and 1 or 0) and #pb.resources==(other and 0 or 1))
    for i=0,Map.GetPlotCount()-1 do
        local p=Map.GetPlotByIndex(i)
        local t=roll(10)
        p.t=t<4 and 0 or t<7 and 3 or t<9 and 1 or 4
        if not other and t<3 then
            if p:GetX()<11 then p.t=6 elseif p:GetX()>14 then p.t=9 end
        end
        if p.t<6 and roll(4)==0 then p.f=0 end
    end
    if not other then
        a.StartingHex.Plot.t=3
        b.StartingHex.Plot.t=3
        assert(not r.AcceptTerrain(a,a.StartingHex) and not r.AcceptTerrain(b,b.StartingHex))
        a.StartingHex.Plot.t=6
        b.StartingHex.Plot.t=9
        a.StartingHex.Plot.f=-1
        b.StartingHex.Plot.f=-1
    end
    assert(r.AcceptTerrain(a,a.StartingHex) and r.AcceptTerrain(b,b.StartingHex))
    local out=CCB_RegionalCompensation.Run(Fixture.hexMap,reverse and {b,a} or {a,b})
    for _,x in ipairs(out.players) do
        assert(x.edits<=x.budget and r.AcceptTerrain(x.civ,x.civ.StartingHex))
    end
    return out.status
    """)
    bindings=[r for r in records if r[0]=='[CCB_RULES] binding']
    assert len(bindings)==1 and bindings[0][-2]>=bindings[0][-1],bindings
    return result,records

if __name__=='__main__':
    counts=collections.Counter()
    for other in (False,True):
        for seed in range(int(sys.argv[1]) if len(sys.argv)>1 else 8):
            left=replay(seed,other,False)
            right=replay(seed,other,True)
            assert left==right,(seed,other)
            counts[other,left[0]]+=1
    print(counts)
    assert counts and all(k[1] in ('target','within_tolerance') for k in counts), counts
