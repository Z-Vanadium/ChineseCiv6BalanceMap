"""Check the generated profiles and real Lua against isolated hex fixtures."""
import sqlite3
import sys
from pathlib import Path
from lupa.lua51 import LuaRuntime

HERE=Path(__file__).resolve().parent
ROOT=HERE.parent
db=sqlite3.connect(":memory:")
db.row_factory=sqlite3.Row
for path in [ROOT/"Gameplay/CCB_StartProfiles.sql",Path(sys.argv[1])/"Profiles.sql"]:
    db.executescript(path.read_text("utf-8-sig"))
assert not db.execute("PRAGMA foreign_key_check").fetchall()
assert db.execute("select count(*) from CCB_StartProfiles where ReplaceTerrain=1").fetchone()[0]==97
assert db.execute("select count(*) from CCB_StartConditions where Target like 'SEA:%'").fetchone()[0]==12
assert not db.execute("select 1 from CCB_StartConditions where (Core=1 and RelaxAt is not null) or (Core=0 and coalesce(RelaxMinimum,-1)<>0)").fetchall()
cases=0
def check(name, code):
    global cases
    vm=LuaRuntime(unpack_returned_tuples=True)
    g=vm.globals()
    def include(mod):
        src=ROOT/"Data/BBS Maps/Utility"/(mod+".lua")
        vm.execute((src if src.exists() else ROOT/"UI"/src.name).read_text("utf-8-sig"))
    g.include=include
    g.print=lambda *a:None
    g.query=lambda s:vm.table_from([dict(r) for r in db.execute(s)],recursive=True)
    vm.execute((HERE/"prototype_fixture.lua").read_text("utf8"))
    include("CCB_RegionalCompensation")
    vm.execute("""
    DB={Query=query}
    local r=CCB_StartRules
    r.Load()
    r.Richness=1
    r.Bands={{{food=0,prod=0},{food=0,prod=0}}}
    local a=Fixture.addPlayer(0,10,8,"TEST")
    local h=a.StartingHex
    local p=h.Plot
    local function ring(n,i) return h.AllRing6Map[n][i or 1].Plot end
    local function use(kind,name,radius,minimum)
        r.Profiles.TEST={conditions={{kind=kind,type=name,radius=radius,minimum=minimum or 1,core=true}},resources={}}
    end
    local function ok() return r.AcceptTerrain(a,h) end
    local function run() return CCB_RegionalCompensation.Run(Fixture.hexMap,{a}) end
    """+code)
    cases+=1
    print("PASS",name)

check("all rows load with complete replacement", """
local c,empty,rules=0,0,0
for key,profile in pairs(r.Profiles) do
    a.CivilizationLeader=key
    assert(profile.replaceTerrain and not r.Rows(a,"StartBiasTerrains")())
    assert(#r.LegacyExtras(a,{1,2,3})==0)
    c=c+1
    local n=#profile.conditions+#profile.resources
    rules=rules+n
    if n==0 then empty=empty+1;assert(ok()) end
    for _,group in ipairs({profile.conditions,profile.resources}) do
        for _,rule in ipairs(group) do
            local _,n=r.Requirement(rule,1)
            assert((rule.core and n>0) or (not rule.core and n==0))
        end
    end
end
assert(c==97 and empty==19 and rules==188)
""")
check("distinct tiered resource groups", """
local found=false
for _,v in pairs(r.Profiles) do
 if #v.resources==2 and v.resources[1].type=="RESOURCE_HORSES" then
    assert(v.resources[1].core and not v.resources[2].core and #v.resources[2].choices==2)
    found=true
 end
end
assert(found)
""")
check("one species must reach two", """
r.Profiles.TEST={resources={{type="RESOURCE_WHEAT|RESOURCE_RICE",choices={"RESOURCE_WHEAT","RESOURCE_RICE"},minimum=2,radius=3,core=true}}}
ring(1).r=0;ring(1,2).r=1
for _,q in pairs(Fixture.plots) do q.blockResource=true end
assert(not run().ok)
ring(3).r=0;assert(run().ok)
""")
check("water resource ignores land and lake", """
r.Profiles.TEST={resources={{type="SEA:RESOURCE_FISH",sea=true,choices={"RESOURCE_FISH"},minimum=1,radius=3,core=true}}}
ring(1).r=9;assert(not run().ok)
ring(1).t=15;ring(1).IsLake=function() return true end;assert(not run().ok)
ring(1).IsLake=nil;assert(run().ok)
""")
check("binding adds a valid water resource", """
r.Profiles.TEST={resources={{type="SEA:RESOURCE_FISH",sea=true,choices={"RESOURCE_FISH"},minimum=1,radius=3,core=true}}}
ring(2).t=15;assert(run().ok and ring(2).r==9)
""")
check("avoid both waters, allow inland lake", """
use("AVOID","SEA",3)
assert(ok());ring(3).t=15;assert(not ok());ring(3).t=16;assert(not ok())
ring(3).IsLake=function() return true end;assert(ok())
""")
check("two mountains and empty first ring", """
use("AVOID","MOUNTAIN",1)
table.insert(r.Profiles.TEST.conditions,{kind="ANY",type="MOUNTAIN",radius=3,minimum=2})
ring(2).t=2;ring(4).t=5;assert(not ok());ring(3).t=8;assert(ok());ring(1).t=5;assert(not ok())
""")
check("terrain types are exact and hills can be required on start", """
use("ANY","TERRAIN_DESERT|TERRAIN_DESERT_HILLS",3)
ring(1).t=8;assert(not ok());ring(3).t=7;assert(ok())
use("ANY","HILLS",0);assert(not ok());p.t=10;assert(ok())
""")
check("forest relative rate and clear tile", """
use("SPECIAL","WOODS",3,125)
r.woodZones={[0]={100,40}}
for i=1,18 do ring(3,i).f=0 end
assert(ok());ring(3).f=-1;assert(not ok())
use("SPECIAL","CLEAR",1)
for i=1,6 do ring(1,i).f=i%2 end
assert(not ok());ring(1).f=-1;ring(1).r=1;assert(not ok());ring(1).r=-1;assert(ok())
""")
check("holy site needs a clear coastal land tile", """
use("SPECIAL","HOLY_COAST",2)
assert(not ok())
for i=1,6 do ring(1,i).r=0 end
for i=1,12 do ring(2,i).r=0 end
local site=ring(2)
site.r=-1
Map.GetAdjacentPlot(site:GetX(),site:GetY(),0).t=15
assert(ok());site.f=0;assert(not ok());site.f=-1;site.r=0;assert(not ok())
""")
check("tundra hill boundary includes exactly six", """
use("SPECIAL","TUNDRA_EDGE",6)
local near=Map.GetPlot(7,2);near.t=10;assert(ok())
Map.GetPlot(8,3).t=10; r.edges=nil;assert(not ok())
""")
check("deep tundra excludes warm fourth tile", """
use("SPECIAL","DEEP_TUNDRA",3)
p.t=9
for k=1,3 do for _,v in ipairs(h.AllRing6Map[k]) do v.Plot.t=10 end end
for i=1,3 do ring(2,i).t=0 end
assert(ok());ring(2,4).t=0;assert(not ok())
""")
check("tier two relaxes only after failure", """
r.Profiles.TEST={resources={{type="RESOURCE_MISSING",core=false,radius=3,minimum=1,relaxAt=1,relaxMinimum=0,relaxRadius=3}}}
local ctx=run();assert(ctx.ok and next(ctx.players[1].relaxedResources))
""")
check("site is reserved before BBM balancing", """
use("SPECIAL","HOLY_COAST",2)
ring(1).t=15
local marked=0
for k=1,2 do
    for _,v in ipairs(h.AllRing6Map[k]) do
        v.SetTaggedAsMinimum=function(self,flag)
            assert(flag and self.CCBReservedSite and self.Plot:IsCoastalLand() and not self.Plot:IsWater())
            marked=marked+1
        end
    end
end
r.ReserveSite(a);assert(marked==1)
""")
check("a provisional desert is never sufficient for final acceptance", """
use("ANY","TERRAIN_DESERT|TERRAIN_DESERT_HILLS",3)
assert(not ok());r.tryDry=true;assert(ok());r.tryDry=false;assert(not ok())
local ctx=run()
assert(ctx.ok and ok() and ctx.players[1].edits==1)
""")
check("unreachable land does not meet resource quota", """
r.Profiles.TEST={resources={{type="RESOURCE_STONE",minimum=1,radius=3,core=true}}}
for _,q in pairs(Fixture.plots) do q.blockResource=true end
for i=1,6 do ring(1,i).t=5;Fixture.hexes[ring(1,i).id].IsTaggedAsMinimum=true end
ring(2).r=4
local result=run()
assert(#result.players[1].unmet>0 and result.players[1].unmet[1]=="RESOURCE_STONE:0/1")
""")
check("deposits keep their original ID and quantity after the last terrain edit", """
local q=ring(1)
q.t=6;q.r=6;q.n=3
for _,v in pairs(Fixture.hexes) do v.IsTaggedAsMinimum=true end
Fixture.hexes[q.id].IsTaggedAsMinimum=false
r.Bands={{{food=0,prod=1.06},{food=0,prod=0}}}
local ctx=run()
assert(q.r==6 and q.n==3 and q.t==4 and not ctx.edited[q.id])
""")
print(cases,"binding tests passed")
