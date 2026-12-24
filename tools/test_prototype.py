"""Execute the shipping Lua rules in Lua 5.1 with deterministic engine fixtures."""
import json
from pathlib import Path
from lupa.lua51 import LuaRuntime
from compare_sync_logs import differences, parse_audit

ROOT = Path(__file__).resolve().parents[1]
UTILITY = ROOT / 'Data/BBS Maps/Utility'
RESULTS = []

def fresh():
    lua = LuaRuntime(unpack_returned_tuples=True)
    included = set()
    def include(name):
        if name not in included:
            included.add(name)
            source_path = UTILITY / (name + '.lua')
            if not source_path.exists(): source_path = ROOT / 'UI' / (name + '.lua')
            lua.execute(source_path.read_text(encoding='utf-8-sig'))
    lua.globals().include = include
    lua.globals().print = lambda *args: None
    lua.execute((ROOT / 'tools/prototype_fixture.lua').read_text(encoding='utf-8'))
    include('CCB_RegionalCompensation')
    include('CCB_ClimateBuffer')
    lua.execute('''
local r = CCB_StartRules
function Fixture.band(food, prod) return {{food=food,prod=prod},{food=food,prod=prod}} end
r.Bands, r.Richness = {Fixture.band(0, 0)}, 1
r.Profiles = {
    LEADER_MANSA_MUSA = {terrain={"TERRAIN_DESERT","TERRAIN_DESERT_HILLS"},core="DESERT",mixedDesert=true},
    LEADER_MER_MANNERHEIM = {terrain={"TERRAIN_TUNDRA","TERRAIN_TUNDRA_HILLS"},forest=2,core="TUNDRA"},
    LEADER_AMBIORIX = {terrain={},resources={{type="RESOURCE_STONE",minimum=1,radius=3}}},
    LEADER_TRAJAN = {terrain={},resources={}}
}
''')
    return lua

def check(name, script):
    lua = fresh()
    lua.execute(script)
    RESULTS.append({'case': name, 'passed': True})
    print('PASS', name)

check('independent leader profile and legacy fallback', '''
local r = CCB_StartRules
assert(r.Rows({CivilizationLeader="LEADER_TRAJAN"}, "StartBiasTerrains")() == nil)
assert(r.Rows({CivilizationLeader="UNKNOWN"}, "StartBiasTerrains")().CivilizationType == "LEGACY")
assert(r.Rows({CivilizationLeader="LEADER_MANSA_MUSA",CivilizationName="X"}, "StartBiasTerrains")().TerrainType == "TERRAIN_DESERT")
''')

check('natural surplus is retained and creates zero edits', '''
local p = Fixture.addPlayer(0,8,8,"LEADER_AMBIORIX")
local stone = GameInfo.Resources.RESOURCE_STONE.Index
Map.GetPlot(8,9).r = stone; Map.GetPlot(9,9).r = stone
local out = CCB_RegionalCompensation.Run(Fixture.hexMap,{p})
assert(out.ok and #out.changes == 0)
assert(Map.GetPlot(8,9).r == stone and Map.GetPlot(9,9).r == stone)
''')

check('later slot counts earlier shared compensation on live map', '''
local profile = {terrain={},resources={{type="RESOURCE_BANANAS",minimum=1,radius=6}}}
CCB_StartRules.Profiles.FIRST=profile; CCB_StartRules.Profiles.SECOND=profile
local a=Fixture.addPlayer(0,8,8,"FIRST"); local b=Fixture.addPlayer(1,16,8,"SECOND")
for _,p in pairs(Fixture.plots) do p.blockFeature=true; p.blockResource=true end
local shared=Map.GetPlot(12,8); shared.f=1; shared.blockResource=false
local out=CCB_RegionalCompensation.Run(Fixture.hexMap,{b,a})
assert(out.ok and #out.changes==1)
assert(out.players[1].id==0 and out.players[1].edits==1 and out.players[2].edits==0)
assert(out.players[2].before[2].food > 1)
''')

check('legal prerequisite jungle is added before banana', '''
CCB_StartRules.Profiles.TEST={terrain={},resources={{type="RESOURCE_BANANAS",minimum=1,radius=3}}}
local a=Fixture.addPlayer(0,8,8,"TEST")
local out=CCB_RegionalCompensation.Run(Fixture.hexMap,{a})
assert(out.ok and #out.changes==1 and out.players[1].edits==2)
local p=Fixture.plots[out.changes[1].plot]
assert(p.f==GameInfo.Features.FEATURE_JUNGLE.Index and p.r==GameInfo.Resources.RESOURCE_BANANAS.Index)
''')

check('failed resource write rolls back prerequisite and reports unmet', '''
CCB_StartRules.Profiles.TEST={terrain={},resources={{type="RESOURCE_BANANAS",minimum=1,radius=3}}}
local a=Fixture.addPlayer(0,8,8,"TEST")
for _,p in pairs(Fixture.plots) do p.silentFailure=true end
local out=CCB_RegionalCompensation.Run(Fixture.hexMap,{a})
assert(not out.ok and #out.changes==0 and #out.players[1].unmet==1)
for _,p in pairs(Fixture.plots) do assert(p.f==-1 and p.r==-1 and p.t==3) end
assert(Game.properties.CCB_RULES_PROTOTYPE_OK==false)
''')

check('minimum tags, minor starts and existing resources are protected', '''
local a=Fixture.addPlayer(0,8,8,"LEADER_AMBIORIX")
Fixture.addPlayer(20,9,8,"CITYSTATE",true)
for _,p in pairs(Fixture.plots) do p.blockResource=true end
local protected=Map.GetPlot(8,9); protected.blockResource=false
Fixture.hexes[protected.id].IsTaggedAsMinimum=true
local minor=Map.GetPlot(9,8);minor.blockResource=false
local occupied=Map.GetPlot(7,8); occupied.r=GameInfo.Resources.RESOURCE_WHEAT.Index; occupied.blockResource=false
local out=CCB_RegionalCompensation.Run(Fixture.hexMap,{a})
assert(not out.ok and #out.changes==0 and minor.r==-1 and protected.r==-1)
assert(occupied.r==GameInfo.Resources.RESOURCE_WHEAT.Index)
''')

check('unreachable resources do not count toward binding', '''
local a=Fixture.addPlayer(0,8,8,"LEADER_AMBIORIX")
for d=0,5 do
    local p=Map.GetAdjacentPlot(8,8,d)
    p.t=5; Fixture.hexes[p.id].IsTaggedAsMinimum=true
end
Map.GetPlot(8,10).r=GameInfo.Resources.RESOURCE_STONE.Index
local out=CCB_RegionalCompensation.Run(Fixture.hexMap,{a})
assert(not out.ok and #out.players[1].plots==0)
''')

check('resource not installed produces visible unmet requirement', '''
CCB_StartRules.Profiles.TEST={terrain={},resources={{type="RESOURCE_MISSING",minimum=1,radius=3}}}
local a=Fixture.addPlayer(0,8,8,"TEST")
local out=CCB_RegionalCompensation.Run(Fixture.hexMap,{a})
assert(not out.ok and #out.changes==0)
''')

check('unbound common rules, rich starts untouched, six-ring budget bounded', '''
CCB_StartRules.Bands={Fixture.band(1.2,1.2)}
local a=Fixture.addPlayer(0,8,8,"LEADER_TRAJAN")
local out=CCB_RegionalCompensation.Run(Fixture.hexMap,{a})
assert(out.players[1].template==nil and out.players[1].edits<=out.players[1].budget)
assert(#out.changes>0)
for _,change in ipairs(out.changes) do
 local p=Fixture.plots[change.plot]
 assert(Map.GetPlotDistance(8,8,p:GetX(),p:GetY())<=6)
end
for _,p in pairs(Fixture.plots) do p.t=1;p.f=0;p.r=-1 end
local again=CCB_RegionalCompensation.Run(Fixture.hexMap,{a})
assert(#again.changes==0)
''')

check('hidden ley line and strategic yield excluded from common floor', '''
local p=Map.GetPlot(8,8)
local f,h=CCB_RegionalCompensation.EffectiveYields(p,nil)
p.r=GameInfo.Resources.RESOURCE_LEY_LINE.Index
local f2,h2=CCB_RegionalCompensation.EffectiveYields(p,nil)
assert(f==f2 and h==h2)
p.r=GameInfo.Resources.RESOURCE_IRON.Index
local f3,h3=CCB_RegionalCompensation.EffectiveYields(p,nil)
assert(f==f3 and h==h3)
''')

check('climate buffer preserves relief and removes desert-cold adjacency', '''
local terrain={}
for i=0,Map.GetPlotCount()-1 do terrain[i]=3 end
terrain[Map.GetPlot(8,8).id]=7; terrain[Map.GetPlot(9,8).id]=9
terrain[Map.GetPlot(18,8).id]=8; terrain[Map.GetPlot(19,8).id]=12
assert(CCB_ClimateBuffer.Apply(terrain,26,18)==2)
assert(terrain[Map.GetPlot(8,8).id]==4 and terrain[Map.GetPlot(18,8).id]==5)
assert(CCB_ClimateBuffer.Apply(terrain,26,18)==0)
''')

check('explicit host order wins over ID and internal placement index', '''
local a=Fixture.addPlayer(2,8,8,"LEADER_TRAJAN")
local b=Fixture.addPlayer(7,16,8,"LEADER_TRAJAN")
a.CCBPlayerID=2; a.PlayerIndex=99; b.CCBPlayerID=7; b.PlayerIndex=1
CCB_StartRules.SlotOrder={7,2}
local out=CCB_RegionalCompensation.Run(Fixture.hexMap,{a,b})
assert(out.players[1].id==7 and out.players[2].id==2)
''')

check('final climate audit reports contacts independently', '''
Map.GetPlot(20,12).t=6;Map.GetPlot(21,12).t=9
local out=CCB_RegionalCompensation.Run(Fixture.hexMap,{})
assert(out.ok and out.climateContacts>0)
''')

check('resource abundance selects experimental food-production band', '''
MapConfiguration={GetValue=function(key) if key=="resources" then return 3 end end}
CCB_StartRules.Bands={Fixture.band(0,0),Fixture.band(0,0),Fixture.band(0,0)}
CCB_RegionalCompensation.Run(Fixture.hexMap,{})
assert(CCB_StartRules.Richness==3)
''')

check('leader-specific bonuses are excluded from the common yield floor', '''
local p=Map.GetPlot(8,8);p.t=9;p.f=0
local profile=CCB_StartRules.Profiles.LEADER_MER_MANNERHEIM
local f1,h1=CCB_RegionalCompensation.EffectiveYields(p,profile)
GameInfo.Modifiers={CCB_FINLAND_TUNDRA_FOREST_FOOD={}}
local f2,h2=CCB_RegionalCompensation.EffectiveYields(p,profile)
assert(f2==f1 and h1==h2)
''')

check('shared compensation respects another players negative feature binding', '''
CCB_StartRules.Bands={Fixture.band(1,1.2)}
local a=Fixture.addPlayer(0,8,8,"LEADER_TRAJAN")
local b=Fixture.addPlayer(1,16,8,"OTHER")
b.CivilizationBiases={
    {Type="NEGATIVE_FEATURES",Value=GameInfo.Features.FEATURE_FOREST.Index},
    {Type="NEGATIVE_RESOURCES",Value=nil}
}
for _,h in pairs(Fixture.hexes) do h.IsTaggedAsMinimum=true end
local shared=Map.GetPlot(12,8);shared.blockResource=true
Fixture.hexes[shared.id].IsTaggedAsMinimum=false
local out=CCB_RegionalCompensation.Run(Fixture.hexMap,{a,b})
-- Forest remains forbidden. The same-climate hill fallback can improve production.
assert(#out.changes==1 and shared.f==-1 and shared.r==-1 and shared.t==4)
''')

# Exercise the actual modified GetBiases body, not a parallel Python implementation.
lua = fresh()
source = (UTILITY / 'BBM_CivilizationAssign.lua').read_text(encoding='utf-8-sig')
body = source[source.index('function CivilizationAssignSpawn:GetBiases()'):
              source.index('-- Need to convert the bias value')]
lua.execute('''
CivilizationAssignSpawn={};_Debug=function() end
GameInfo.Leaders_XP2={};bbs_negative_bias={};bbs_custom_bias={}
g_TERRAIN_TYPE_DESERT=6;g_TERRAIN_TYPE_DESERT_HILLS=7;g_TERRAIN_TYPE_DESERT_MOUNTAIN=8
g_TERRAIN_TYPE_TUNDRA=9;g_TERRAIN_TYPE_TUNDRA_HILLS=10;g_TERRAIN_TYPE_TUNDRA_MOUNTAIN=11
g_TERRAIN_TYPE_COAST=15
GetTerrainIndex=function(name) return GameInfo.Terrains[name].Index end
IsMountain=function(i) return i<15 and i%3==2 end
''')
lua.execute(body)
lua.execute('''
local civ=setmetatable({CivilizationLeader="LEADER_MANSA_MUSA",CivilizationName="MALI",HighestBias=6}, {__index=CivilizationAssignSpawn})
local biases=civ:GetBiases()
assert(#biases==2 and civ.IsDesertBias and civ.HighestBias==1)
local empty=setmetatable({CivilizationLeader="LEADER_TRAJAN",CivilizationName="ROME",HighestBias=6}, {__index=CivilizationAssignSpawn})
assert(#empty:GetBiases()==0 and empty.IsNoBias)
''')
RESULTS.append({'case':'actual BBM GetBiases wiring', 'passed':True})
print('PASS actual BBM GetBiases wiring')

check('area budget expands without changing food-production floors', '''
CCB_StartRules.Bands={Fixture.band(1.2,1.2)}
local a=Fixture.addPlayer(0,8,8,"OTHER")
local out=CCB_RegionalCompensation.Run(Fixture.hexMap,{a})
local p=out.players[1]
assert(p.baseBudget==math.min(50,math.max(12,math.ceil(#p.plots*0.3))) and p.budget==p.baseBudget+20)
assert(p.edits<=p.budget and CCB_StartRules.Bands[1][1].food==1.2)
''')

check('empty prerequisite strings do not hide ordinary food resources', '''
local p=Map.GetPlot(8,8)
local f=CCB_RegionalCompensation.EffectiveYields(p,nil)
local row=GameInfo.Resources.RESOURCE_WHEAT
row.PrereqTech="";row.PrereqCivic="";p.r=row.Index
local f2=CCB_RegionalCompensation.EffectiveYields(p,nil)
assert(f2==f+1)
row.PrereqTech="TECH_TEST"
assert(CCB_RegionalCompensation.EffectiveYields(p,nil)==f)
''')

check('synchronized host ordering validates roster and seed', '''
local s=CCB_SlotOrder
local wire=s.Encode({0,2,7},7,"100:200")
assert(wire=="v1|7|100:200|7,0,2")
assert(s.Decode(wire,{2,7,0},"100:200")[1]==7)
assert(s.Decode(wire,{2,7,0},"101:200")==nil)
assert(s.Decode(wire,{2,7},"100:200")==nil)
assert(s.Decode("v1|7|100:200|7,0,0",{0,2,7},"100:200")==nil)
assert(s.Decode("v1|7|100:200|7,,0,2",{0,2,7},"100:200")==nil)
assert(s.Encode({0,2,7},9,"100:200")=="v1|9|100:200|0,2,7") -- observer host
''')

check('network game without verified lobby data makes no edits', '''
GameConfiguration={IsNetworkMultiplayer=function() return true end,GetValue=function() end}
MapConfiguration={GetValue=function() end}
local a=Fixture.addPlayer(7,8,8,"LEADER_AMBIORIX")
local out=CCB_RegionalCompensation.Run(Fixture.hexMap,{a})
assert(not out.ok and out.orderError=="missing_lobby_order" and #out.changes==0)
''')

OVERLAPPING_LOBBY = '''
local profile={terrain={},resources={{type="RESOURCE_BANANAS",minimum=1,radius=6}}}
CCB_StartRules.Profiles.FIRST=profile;CCB_StartRules.Profiles.SECOND=profile
local a=Fixture.addPlayer(0,8,8,"FIRST");local b=Fixture.addPlayer(7,16,8,"SECOND")
for _,p in pairs(Fixture.plots) do p.blockFeature=true;p.blockResource=true end
local shared=Map.GetPlot(12,8);shared.f=1;shared.blockResource=false
GameConfiguration={IsNetworkMultiplayer=function() return true end,
 GetValue=function(k) if k=="GAME_SYNC_RANDOM_SEED" then return 200 end return "v1|7|100:200|7,0" end}
MapConfiguration={GetValue=function(k) if k=="RANDOM_SEED" then return 100 end if k=="MAP_SCRIPT" then return "Highlands_XP2.lua" end end}
local out=CCB_RegionalCompensation.Run(Fixture.hexMap, REVERSE_INPUT and {b,a} or {a,b})
assert(out.ok and #out.changes==1 and out.players[1].id==7 and out.players[2].id==0)
assert(out.players[2].edits==0 and out.players[2].before[2].food>1)
'''
check('synchronized nonzero host sees overlap before lower numbered guest', OVERLAPPING_LOBBY)


def run_sync_fixture(reverse=False, modify_river=False):
    lua = fresh()
    log = []
    lua.globals().print = lambda *args: log.append("Map Script: " + "\t".join(str(arg) for arg in args))
    lua.globals().REVERSE_INPUT = reverse
    if modify_river:
        lua.execute("Map.GetPlotByIndex(0).westRiver = true")
    lua.execute(OVERLAPPING_LOBBY)
    return log


sync_host_log = run_sync_fixture()
sync_host = parse_audit(sync_host_log)
sync_client = parse_audit(run_sync_fixture(reverse=True))
assert sync_host.order == (7, 0) and sync_host.outcome == ("target",)
assert sync_host.plots["before"] != sync_host.plots["after"]
assert not list(differences(sync_host, sync_client))
river_diff = list(differences(sync_host, parse_audit(run_sync_fixture(modify_river=True))))
assert any("before snapshot: 1 different plots" in row for row in river_diff) and any("river 0->1" in row for row in river_diff)
try:
    parse_audit(sync_host_log + sync_host_log[:2])
except ValueError as exc:
    assert "incomplete" in str(exc)
else:
    raise AssertionError("an incomplete last audit cannot fall back to an older run")
RESULTS.append({'case': 'independent lobby fixtures produce the same exact plot audits and a river mismatch is detected',
                'passed': True})
print('PASS exact plot audits across independent fixtures, mismatch localization and incomplete-log rejection')

# Legacy packages did not write declared record counts. Keep their stronger
# structural checks without treating the absence of a v2 trailer as corruption.
legacy_log = []
for line in sync_host_log:
    if '[CCB_SYNC] begin' in line:
        line = line.replace('\tv2\t', '\tv1\t').rsplit('\t', 2)[0]
    elif '[CCB_SYNC] end' in line:
        line = line.rsplit('\t', 1)[0]
    legacy_log.append(line)
assert parse_audit(legacy_log).edits == sync_host.edits == 1
for log, markers in [(legacy_log, ('audit', 'edit', 'start')),
                     (sync_host_log, ('audit', 'edit', 'start', 'binding', 'overlap'))]:
    for marker in markers:
        token = ("[CCB_SYNC] " if marker == 'start' else "[CCB_RULES] ") + marker + '\t'
        missing = next(i for i, line in enumerate(log) if token in line)
        damaged = log[:missing] + log[missing+1:]
        try:
            parse_audit(damaged)
        except ValueError:
            pass
        else:
            raise AssertionError(f'dropped {marker} record incorrectly passed')
assert parse_audit([sync_host_log[0], 'Map Script: [CCB_SYNC] plots\tmalformed'] + sync_host_log).outcome == ('target',)
RESULTS.append({'case': 'old and new multiplayer logs reject missing evidence and recover on a later complete run', 'passed': True})

check('fish binding preserves the only untagged harbor for a neighboring player', '''
local fisher=Fixture.addPlayer(0,8,8,"FISHER")
local neighbor=Fixture.addPlayer(1,10,8,"OTHER")
CCB_StartRules.Profiles.FISHER={resources={{type="RESOURCE_FISH",radius=3,minimum=1}}}
local shared=Map.GetPlot(9,8); shared.t=15
local own=Map.GetPlot(7,8); own.t=15
local out=CCB_RegionalCompensation.Run(Fixture.hexMap,{fisher,neighbor})
assert(out.ok and #out.changes==1 and shared.r==-1 and own.r==GameInfo.Resources.RESOURCE_FISH.Index)
''')

# Real FrontEnd publisher with event/network fixtures, not a second order implementation.
for remaining in (3,4):
    check(f'Mali inner mixing retains ring1 and ring2 desert quota ({remaining})', '''
CCB_StartRules.Bands={Fixture.band(1.01,0)}
local a=Fixture.addPlayer(0,8,8,"LEADER_MANSA_MUSA")
for _,h in pairs(Fixture.hexes) do h.IsTaggedAsMinimum=true end
local r1,r2={},{}
for i=0,Map.GetPlotCount()-1 do
 local p=Map.GetPlotByIndex(i);local dist=Map.GetPlotDistance(8,8,p:GetX(),p:GetY())
 if dist==1 and #r1<2 then p.t=6;r1[#r1+1]=p end
 if dist==2 and #r2<REMAINING then p.t=6;r2[#r2+1]=p end
end
local p=r2[1];p.blockResource=true;Fixture.hexes[p.id].IsTaggedAsMinimum=false
local out=CCB_RegionalCompensation.Run(Fixture.hexMap,{a})
assert(r1[1].t==6 and r1[2].t==6)
if REMAINING==4 then
 assert(#out.changes==2 and p.t==0 and out.players[1].edits==2)
 assert(out.changes[1].plot==out.changes[2].plot and out.edited[p.id])
else assert(#out.changes==0 and p.t==6) end
'''.replace('REMAINING',str(remaining)))

check('food compensation uses legal sheep without removing desert hills', '''
CCB_StartRules.Bands={Fixture.band(1.01,0)}
local a=Fixture.addPlayer(0,8,8,"LEADER_MANSA_MUSA")
for _,h in pairs(Fixture.hexes) do h.IsTaggedAsMinimum=true end
local p=Map.GetPlot(8,9);p.t=7;Fixture.hexes[p.id].IsTaggedAsMinimum=false
local out=CCB_RegionalCompensation.Run(Fixture.hexMap,{a})
assert(#out.changes==1 and p.t==7 and p.r==GameInfo.Resources.RESOURCE_SHEEP.Index)
''')

check('later slot sees an earlier terrain and resource edit before compensating', '''
CCB_StartRules.Bands={Fixture.band(1.01,0)}
CCB_StartRules.Profiles.FIRST={terrain={"TERRAIN_PLAINS"},resources={}}
local a=Fixture.addPlayer(0,8,8,"FIRST");local b=Fixture.addPlayer(1,16,8,"LEADER_TRAJAN")
for _,p in pairs(Fixture.plots) do p.t=9;Fixture.hexes[p.id].IsTaggedAsMinimum=true end
local shared=Map.GetPlot(12,8);shared.t=6
Fixture.hexes[shared.id].IsTaggedAsMinimum=false
local out=CCB_RegionalCompensation.Run(Fixture.hexMap,{b,a})
assert(shared.t==3 and shared.r==GameInfo.Resources.RESOURCE_WHEAT.Index and out.edited[shared.id])
assert(out.players[1].edits==2 and out.players[2].edits==0)
assert(out.players[2].before[2].food>out.players[1].before[2].food)
''')

check('later slot can revise an earlier shared tile and preserves the first slot floor', '''
local rules=CCB_StartRules
rules.Bands={Fixture.band(1.01, 0)}
local a=Fixture.addPlayer(0,8,8,"FIRST")
local b=Fixture.addPlayer(1,16,8,"SECOND")
for _, p in pairs(Fixture.plots) do
    Fixture.hexes[p.id].IsTaggedAsMinimum=true
end
local p=Map.GetPlot(12,8)
Fixture.hexes[p.id].IsTaggedAsMinimum=false
p.t=6
rules.Profiles.SECOND={resources={{type="RESOURCE_STONE",radius=6,minimum=1}}}
local out=CCB_RegionalCompensation.Run(Fixture.hexMap,{a,b})
assert(out.changes[1].player==0 and out.changes[1].after.terrain~=6)
assert(out.changes[#out.changes].player==1 and out.changes[#out.changes].plot==p.id)
assert(p.r==GameInfo.Resources.RESOURCE_STONE.Index)
''')

check('resource fallback can lower a mountain only after common land is exhausted', '''
local a=Fixture.addPlayer(0,8,8,"LEADER_AMBIORIX")
for _, p in pairs(Fixture.plots) do p.blockResource=true end
local p=Map.GetPlot(8,10); p.t=5; p.blockResource=false
local out=CCB_RegionalCompensation.Run(Fixture.hexMap,{a})
assert(out.ok and #out.changes==1 and out.changes[1].topology)
assert(p.r==GameInfo.Resources.RESOURCE_STONE.Index and not p:IsImpassable())
assert(out.players[1].edits==2 and out.players[1].after[1].count==out.players[1].before[1].count+1)
''')

check('coastal resource counts for its binding without adding to the land denominator', '''
local a=Fixture.addPlayer(0,8,8,"FISHER")
CCB_StartRules.Profiles.FISHER={resources={{type="RESOURCE_FISH",radius=3,minimum=1}}}
local p=Map.GetPlot(8,10); p.t=15
local out=CCB_RegionalCompensation.Run(Fixture.hexMap,{a})
assert(out.ok and #out.changes==1 and not out.changes[1].topology)
assert(p:IsWater() and p.r==GameInfo.Resources.RESOURCE_FISH.Index)
assert(out.players[1].after[1].count==out.players[1].before[1].count)
''')

check('coastal fallback can add a connected productive land tile', '''
local a=Fixture.addPlayer(0,8,8,"LEADER_AMBIORIX")
for _, p in pairs(Fixture.plots) do p.blockResource=true end
local p=Map.GetPlot(8,10); p.t=15; p.continent=-1; p.blockResource=false
Map.GetAdjacentPlot(8,10,0).t=15
local out=CCB_RegionalCompensation.Run(Fixture.hexMap,{a})
assert(out.ok and out.changes[1].topology and p:GetContinentType()==0)
assert(p.r==GameInfo.Resources.RESOURCE_STONE.Index and not p:IsWater())
assert(out.players[1].after[1].count==out.players[1].before[1].count+1)
''')

check('binding edits use base plus at most twenty extra operations', '''
local a=Fixture.addPlayer(0,8,8,"TEST")
local band=Fixture.band(0,0); band.editsPerTile=0.5
CCB_StartRules.Bands={band}
CCB_StartRules.Profiles.TEST={resources={{type="RESOURCE_STONE",radius=6,minimum=71}}}
local out=CCB_RegionalCompensation.Run(Fixture.hexMap,{a})
local p=out.players[1]
assert(p.baseBudget==50 and p.budget==70 and p.edits==70)
assert(not out.ok and p.unmet[1]=="RESOURCE_STONE:70/71")
''')

check('final audit distinguishes a small tolerance from a deficient outer ring', '''
local a=Fixture.addPlayer(0,8,8,"OTHER")
for _, h in pairs(Fixture.hexes) do h.IsTaggedAsMinimum=true end
CCB_StartRules.Bands={{{food=1.04,prod=1},{food=1.05,prod=1}}}
local out=CCB_RegionalCompensation.Run(Fixture.hexMap,{a})
assert(out.ok and out.status=="within_tolerance")
CCB_StartRules.Bands[1][2].food=1.051
local bad=CCB_RegionalCompensation.Run(Fixture.hexMap,{a})
assert(not bad.ok and bad.status=="failed")
''')

check('external profiles give leader rows precedence and relax only configured secondary rules', '''
DB={Query=function(sql)
    if sql:find("FROM CCB_StartProfiles") then
        return {{Scope="CIVILIZATION",Subject="FIXTURE",ReplaceTerrain=1},
            {Scope="LEADER",Subject="EXPLICIT",ReplaceTerrain=0}}
    end
    return {{Scope="LEADER",Subject="EXPLICIT",RuleType="TERRAIN",Target="TERRAIN_PLAINS",
        Radius=0,Minimum=1,Core=1},{Scope="LEADER",Subject="EXPLICIT",RuleType="FEATURE",
        Target="FEATURE_JUNGLE",Radius=1,Minimum=2,Core=0,RelaxAt=2,RelaxRadius=2,RelaxMinimum=0}}
end}
CCB_StartRules.Load()
local a=Fixture.addPlayer(0,8,8,"EXPLICIT")
local r=CCB_StartRules
assert(r.Profile("EXPLICIT","FIXTURE").replaceTerrain==false and r.Profile("UNCONFIGURED","FIXTURE"))
assert(r.RelaxationSteps[1]==2 and not r.AcceptTerrain(a,a.StartingHex))
a.CCBRelaxation=2
assert(r.AcceptTerrain(a,a.StartingHex))
a.StartingHex.Plot.t=0
assert(not r.AcceptTerrain(a,a.StartingHex))
''')

check('new sheep survives legal terrain mixing while original resources stay protected', '''
CCB_StartRules.Bands={Fixture.band(1.01,0)}
local a=Fixture.addPlayer(0,8,8,"LEADER_MANSA_MUSA")
for _,h in pairs(Fixture.hexes) do h.IsTaggedAsMinimum=true end
local r1,r2={},{}
for i=0,Map.GetPlotCount()-1 do
 local p=Map.GetPlotByIndex(i);local ring=Map.GetPlotDistance(8,8,p:GetX(),p:GetY())
 if ring==1 and #r1<2 then p.t=7;r1[#r1+1]=p end
 if ring==2 and #r2<4 then p.t=7;r2[#r2+1]=p end
end
local p=r2[1];Fixture.hexes[p.id].IsTaggedAsMinimum=false
local out=CCB_RegionalCompensation.Run(Fixture.hexMap,{a})
assert(#out.changes==3 and p.t==1 and p.r==GameInfo.Resources.RESOURCE_SHEEP.Index)
assert(out.changes[2].before.resource==p.r and out.changes[2].after.resource==p.r)
assert(r2[2].t==7 and r2[3].t==7 and r2[4].t==7)
''')

check('illegal terrain under a new resource rolls back resource quantity and terrain together', '''
CCB_StartRules.Bands={Fixture.band(1.01,0)}
local a=Fixture.addPlayer(0,8,8,"OTHER")
for _,h in pairs(Fixture.hexes) do h.IsTaggedAsMinimum=true end
local p=Map.GetPlot(8,10);p.t=7;Fixture.hexes[p.id].IsTaggedAsMinimum=false
local can=ResourceBuilder.CanHaveResource
ResourceBuilder.CanHaveResource=function(q,r)
 if q.id==p.id and q.t~=7 then return false end
 return can(q,r)
end
local out=CCB_RegionalCompensation.Run(Fixture.hexMap,{a})
assert(#out.changes==1 and out.players[1].edits==1)
assert(p.t==7 and p.f==-1 and p.r==GameInfo.Resources.RESOURCE_SHEEP.Index and p.n==1)
''')

check('food fallback prepares legal jungle atomically within budget', '''
CCB_StartRules.Bands={Fixture.band(1.01,0)}
CCB_StartRules.Profiles.TEST={core="PLAINS",terrain={"TERRAIN_PLAINS"},resources={}}
local a=Fixture.addPlayer(0,8,8,"TEST")
for _,h in pairs(Fixture.hexes) do h.IsTaggedAsMinimum=true end
local p=Map.GetPlot(8,9);Fixture.hexes[p.id].IsTaggedAsMinimum=false
local banana=GameInfo.Resources.RESOURCE_BANANAS.Index
ResourceBuilder.CanHaveResource=function(q,r) return q.id==p.id and q.f==1 and r==banana end
local out=CCB_RegionalCompensation.Run(Fixture.hexMap,{a})
assert(#out.changes==1 and out.players[1].edits==2 and p.f==1 and p.r==banana)
''')

check('two-field fallback cannot overrun a one-field budget', '''
CCB_StartRules.MaxEdits=1;CCB_StartRules.AdditionalEdits=0;CCB_StartRules.Tolerance=0;CCB_StartRules.Bands={Fixture.band(1.01,0)}
CCB_StartRules.Profiles.TEST={core="PLAINS",terrain={"TERRAIN_PLAINS"},resources={}}
local a=Fixture.addPlayer(0,8,8,"TEST")
for _,h in pairs(Fixture.hexes) do h.IsTaggedAsMinimum=true end
local p=Map.GetPlot(8,9);Fixture.hexes[p.id].IsTaggedAsMinimum=false
ResourceBuilder.CanHaveResource=function(q,r) return q.id==p.id and q.f==1 and r==GameInfo.Resources.RESOURCE_BANANAS.Index end
local out=CCB_RegionalCompensation.Run(Fixture.hexMap,{a})
assert(not out.ok and #out.changes==0 and p.f==-1 and p.r==-1)
''')

lua=fresh()
check('one remaining edit uses surplus food to add two production', '''
local r=CCB_StartRules
r.MaxEdits=1;r.AdditionalEdits=0;r.Tolerance=0
r.Bands={{{food=1.8,prod=2/36},{food=1.8,prod=0}}}
local a=Fixture.addPlayer(0,8,8,"OTHER")
for i,h in pairs(Fixture.hexes) do Map.GetPlotByIndex(i).t=0;h.IsTaggedAsMinimum=true end
local p=Map.GetPlot(8,9)
Fixture.hexes[p.id].IsTaggedAsMinimum=false
local out=CCB_RegionalCompensation.Run(Fixture.hexMap,{a})
assert(out.ok and #out.changes==1 and p.t==4 and out.players[1].edits==1)
''')

check('no food surplus forbids trade even at production deficit', '''
local r=CCB_StartRules
r.MaxEdits=1;r.AdditionalEdits=0;r.Tolerance=0
r.Bands={{{food=2,prod=2/36},{food=2,prod=0}}}
local a=Fixture.addPlayer(0,8,8,"OTHER")
for i,h in pairs(Fixture.hexes) do Map.GetPlotByIndex(i).t=0;h.IsTaggedAsMinimum=true end
local p=Map.GetPlot(8,9)
Fixture.hexes[p.id].IsTaggedAsMinimum=false
local out=CCB_RegionalCompensation.Run(Fixture.hexMap,{a})
assert(not out.ok and p.t~=4 and out.players[1].after[1].food>=2)
''')

check('legal last resort can preserve the new deer while changing grass hills', '''
local r=CCB_StartRules
r.MaxEdits=2;r.AdditionalEdits=0;r.Tolerance=0
r.Bands={{{food=1.8,prod=38/36},{food=1.8,prod=1}}}
r.Profiles.TEST={resources={{type="RESOURCE_DEER",radius=3,minimum=1}}}
local a=Fixture.addPlayer(0,8,8,"TEST")
for i,h in pairs(Fixture.hexes) do Map.GetPlotByIndex(i).t=1;h.IsTaggedAsMinimum=true end
local p=Map.GetPlot(8,9);p.f=0
local q=Map.GetPlot(9,8);q.t=0
Fixture.hexes[p.id].IsTaggedAsMinimum=false
local out=CCB_RegionalCompensation.Run(Fixture.hexMap,{a})
assert(out.ok and #out.changes==2 and p.t==4 and p.f==0 and p.r==GameInfo.Resources.RESOURCE_DEER.Index)
''')

check('last resort retains forest and hills while improving food', '''
CCB_StartRules.Bands={Fixture.band(1.01,0)}
local a=Fixture.addPlayer(0,8,8,"OTHER")
for _,h in pairs(Fixture.hexes) do h.IsTaggedAsMinimum=true end
local p=Map.GetPlot(8,9);p.t=4;p.f=0;p.blockResource=true
Fixture.hexes[p.id].IsTaggedAsMinimum=false
local out=CCB_RegionalCompensation.Run(Fixture.hexMap,{a})
assert(#out.changes==1 and p.t==1 and p.f==0 and p.r==-1 and out.players[1].edits==1)
''')

for label,setup,expected in [
    ('production floor on an unlocked marsh', '', 'out.ok and p.f==-1 and p.t==1 and owner.edits==2'),
    ('marsh changes cannot spend past budget', 'r.MaxEdits=1', 'not out.ok and p.f==3 and p.t==0 and owner.edits==0'),
    ('marsh changes preserve a locked tile', 'Fixture.hexes[p.id].IsTaggedAsMinimum=true', 'not out.ok and p.f==3 and p.t==0'),
    ('marsh changes protect the food floor', 'r.Bands[1][1].food=1+2/36', 'not out.ok and p.f==3 and p.t==0 and owner.edits==0'),
    ('marsh changes cannot consume resources', 'p.r=GameInfo.Resources.RESOURCE_RICE.Index', 'not out.ok and p.f==3 and p.t==0 and p.r==GameInfo.Resources.RESOURCE_RICE.Index'),
    ('marsh removal silently refused', 'TerrainBuilder.SetFeatureType=function(q,f) if f~=-1 then q.f=f end end', 'not out.ok and p.f==3 and p.t==0 and owner.edits==0'),
]:
    check(label, '''
local r=CCB_StartRules
r.MaxEdits=2;r.AdditionalEdits=0;r.Tolerance=0
r.Bands={{{food=1,prod=1},{food=0,prod=0}}}
GameInfo.Features[3]={Index=3,FeatureType="FEATURE_MARSH"}
GameInfo.Features.FEATURE_MARSH=GameInfo.Features[3]
local a=Fixture.addPlayer(0,8,8,"OTHER")
for _,h in pairs(Fixture.hexes) do h.IsTaggedAsMinimum=true end
local p=Map.GetPlot(8,9);p.t=0;p.f=3;p.blockResource=true
local get=p.GetYield
p.GetYield=function(q,k) return get(q,k)+((q.f==3 and k==0) and 1 or 0) end
Fixture.hexes[p.id].IsTaggedAsMinimum=false
''' + setup + '''
local out=CCB_RegionalCompensation.Run(Fixture.hexMap,{a})
local owner=out.players[1]
assert('''+expected+''')
''')

check('illegal retained forest rolls back the terrain too', '''
CCB_StartRules.Bands={Fixture.band(1.01,0)}
local a=Fixture.addPlayer(0,8,8,"OTHER")
for _,h in pairs(Fixture.hexes) do h.IsTaggedAsMinimum=true end
local p=Map.GetPlot(8,9);p.t=4;p.f=0;p.blockResource=true;p.blockFeature=true
Fixture.hexes[p.id].IsTaggedAsMinimum=false
local out=CCB_RegionalCompensation.Run(Fixture.hexMap,{a})
assert(#out.changes==0 and p.t==4 and p.f==0 and p.r==-1)
''')

lua.execute('''
local cfg={GAME_SYNC_RANDOM_SEED=200}
Lobby={host=7,localID=7,broadcasts=0,config=cfg,callbacks={}}
GameConfiguration={GetValue=function(k) return cfg[k] end,SetValue=function(k,v) cfg[k]=v end,
 GetParticipatingPlayerIDs=function() return {0,2,7,20,21} end}
MapConfiguration={GetValue=function() return 100 end}
Network={IsInSession=function() return true end,GetGameHostPlayerID=function() return Lobby.host end,
 GetLocalPlayerID=function() return Lobby.localID end,BroadcastGameConfig=function() Lobby.broadcasts=Lobby.broadcasts+1 end}
SlotStatus={SS_TAKEN=1,SS_COMPUTER=2,SS_OBSERVER=3};CivilizationLevelTypes={CIVILIZATION_LEVEL_FULL_CIV=0}
PlayerConfigurations={}
for _,id in ipairs({0,2,7,20,21}) do
 local status=id==21 and 3 or id==2 and 2 or 1;local level=id==20 and 1 or 0
 PlayerConfigurations[id]={GetSlotStatus=function() return status end,GetHandicapTypeID=function() return 0 end,
 GetCivilizationLevelTypeID=function() return level end,GetLeaderTypeName=function() return "LEADER_X" end}
end
local function event() return {Add=function(fn) Lobby.callbacks[#Lobby.callbacks+1]=fn end,Remove=function() end} end
Events={GameConfigChanged=event(),PlayerInfoChanged=event(),MultiplayerHostMigrated=event()}
ContextPtr={SetUpdate=function(self,fn) Lobby.tick=fn end,SetShutdown=function(self,fn) Lobby.shutdown=fn end,ClearUpdate=function() end}
''')
lua.execute((ROOT/'UI/CCB_LobbyOrder.lua').read_text(encoding='utf-8'))
lua.execute('''
CCB_PublishLobbyOrder();assert(Lobby.config.CCB_LOBBY_ORDER_V1=="v1|7|100:200|7,0,2")
CCB_PublishLobbyOrder();assert(Lobby.broadcasts==1)
Lobby.host=2;CCB_PublishLobbyOrder();assert(Lobby.broadcasts==1) -- old host cannot publish
Lobby.localID=2;Lobby.callbacks[3]();assert(Lobby.config.CCB_LOBBY_ORDER_V1=="v1|2|100:200|2,0,7")
Lobby.config.GAME_SYNC_RANDOM_SEED=201;Lobby.tick(0.3)
assert(Lobby.config.CCB_LOBBY_ORDER_V1=="v1|2|100:201|2,0,7" and Lobby.broadcasts==3)
local retained=CCB_SlotOrder;CCB_SlotOrder=nil
CCB_PublishLobbyOrder();assert(Lobby.broadcasts==3)
CCB_SlotOrder=retained
Lobby.shutdown()
''')
RESULTS.append({'case':'actual lobby publisher host migration, observers, minors, seed update, no duplicate broadcasts','passed':True})
lua.execute('SavedFactory=CCB_CreateSlotOrder;CCB_CreateSlotOrder=nil')
lua.execute((ROOT/'UI/CCB_LobbyOrder.lua').read_text(encoding='utf-8'))
lua.execute('''
CCB_PublishLobbyOrder();assert(Lobby.broadcasts==3)
CCB_CreateSlotOrder=SavedFactory;CCB_PublishLobbyOrder();assert(Lobby.broadcasts==3)
GameStateTypes={GAMESTATE_PREGAME=1}
GameConfiguration.GetGameState=function() return 2 end
Lobby.config.GAME_SYNC_RANDOM_SEED=202
CCB_PublishLobbyOrder();assert(Lobby.broadcasts==3)
''')
RESULTS.append({'case':'frontend import gap recovers and gameplay state cannot publish lobby changes','passed':True})

assign = (UTILITY / 'BBM_AssignStartingPlots.lua').read_text(encoding='utf-8-sig')
attempts = assign.split('BBM_MIN_ATTEMPTS = ', 1)[1].splitlines()[0].rstrip(',')
check('spawn attempts preserve a configured count and default when the API returns no values', f'''
MapConfiguration = {{GetValue=function() end}}
assert(({attempts}) == 5)
MapConfiguration.GetValue = function() return 8 end
assert(({attempts}) == 8)
''')

lua = fresh()
lua.execute('''
local cfg={AutoRemap=1, GAME_SYNC_RANDOM_SEED=7}
local seed=2147483647
ExposedMembers={}
local autoStart=false
Automation={IsAutoStartEnabled=function() return autoStart end, SetAutoStartEnabled=function(value) autoStart=value end}
Retry={calls=0}
Game.properties.CCB_RULES_STATUS="failed"
Game.properties.CCB_RULES_RETRY_ELIGIBLE=true
Game.GetProperty=function(self,key) return self.properties[key] end
Game.GetCurrentGameTurn=function() return 0 end
GameConfiguration={GetValue=function(key) return cfg[key] end,SetValue=function(key,v) cfg[key]=v end,
    IsAnyMultiplayer=function() return Retry.multiplayer or false end, IsSavedGame=function() return false end,
    IsWorldBuilderEditor=function() return false end, GetStartTurn=function() return 0 end}
MapConfiguration={GetValue=function() return seed end,GetScript=function() return "Highlands_XP2.lua" end}
ContextPtr={SetShutdown=function() end}
Events={LoadScreenClose={Add=function(fn) Retry.loaded=fn end},
    LocalPlayerTurnBegin={Add=function(fn) Retry.turn=fn end}}
Network={RestartGame=function() Retry.calls=Retry.calls+1; seed=1000+Retry.calls end}
''')
retry_source = (ROOT / 'UI/CCB_MapRetry.lua').read_text(encoding='utf-8')
for _ in range(4):
    lua.execute(retry_source)
    lua.execute("Retry.turn(); Retry.loaded(); Retry.turn(); Retry.turn()")
lua.execute('''
assert(Retry.calls==3 and MapConfiguration.GetValue()==1003 and ExposedMembers.CCBV11MapRetry==nil)
assert(not Automation.IsAutoStartEnabled())
Retry.multiplayer=true
''')
lua.execute(retry_source)
lua.execute("Retry.loaded(); Retry.turn(); assert(Retry.calls==3)")
lua.execute('''
Retry.multiplayer=false
Game.properties.CCB_RULES_STATUS="within_tolerance"
ExposedMembers.CCBV11MapRetry={script="Highlands_XP2.lua",attempt=1,ownsAutoStart=true}
Automation.SetAutoStartEnabled(true)
''')
lua.execute(retry_source)
lua.execute("Retry.loaded(); Retry.turn(); assert(Retry.calls==3 and not Automation.IsAutoStartEnabled() and ExposedMembers.CCBV11MapRetry==nil)")
lua.execute("Automation.SetAutoStartEnabled(true)")
lua.execute(retry_source)
lua.execute("Retry.loaded(); Retry.turn(); assert(Retry.calls==3 and Automation.IsAutoStartEnabled())")
RESULTS.append({'case': 'single-player retry stops after three native restart requests and ignores multiplayer',
                'passed': True})
print('PASS single-player retry stops after three native restart requests and ignores multiplayer')

if __name__ == '__main__':
    out = ROOT / 'prototype-test-results.json'
    out.write_text(json.dumps({'engine':'Lua 5.1 fixtures', 'game_runtime_verified':False,
        'cases':RESULTS}, ensure_ascii=False, indent=2), encoding='utf-8')
    print(f'{len(RESULTS)} cases passed; game runtime not tested')
