"""Offline V1.1 overlap tests with independent lobby and map Lua runtimes.

The map and resource legality are synthetic (prototype_fixture.lua). We run
the shipped publisher, slot resolver and compensation, not the LAN transport.
Run with python -B tools/test_overlap.py.
"""
from math import ceil, isclose
from pathlib import Path
from random import Random
from lupa.lua51 import LuaRuntime

from compare_sync_logs import differences, parse_audit

ROOT = Path(__file__).resolve().parents[1]


def publish(ids, host):
    """Swap host and guest in the same roster without changing either seed."""
    ui = LuaRuntime()
    ui.globals().print = lambda *args: None
    ui.globals().ids = ui.table_from(ids)
    ui.globals().new_host = host
    ui.execute("""
    local cfg={GAME_SYNC_RANDOM_SEED=1999}
    local count,host,me=0,0,0
    local function event() return {Add=function(f) callback=f end, Remove=function() end} end
    Events={GameConfigChanged=event(),PlayerInfoChanged=event(),MultiplayerHostMigrated=event()}
    ContextPtr={SetUpdate=function(self,f) update=f end, SetShutdown=function() end}
    Network={IsInSession=function() return true end,
        GetGameHostPlayerID=function() return host end, GetLocalPlayerID=function() return me end,
        BroadcastGameConfig=function() count=count+1 end}
    MapConfiguration={GetValue=function() return 2000 end}
    GameConfiguration={GetParticipatingPlayerIDs=function() return ids end,
        GetValue=function(k) return cfg[k] end, SetValue=function(k,v) cfg[k]=v end}
    SlotStatus={SS_TAKEN=1,SS_COMPUTER=2}
    CivilizationLevelTypes={CIVILIZATION_LEVEL_FULL_CIV=0}
    PlayerConfigurations={}
    for _,id in ipairs(ids) do
        PlayerConfigurations[id]={GetSlotStatus=function() return id==2 and 2 or 1 end,
            GetHandicapTypeID=function() return 0 end, GetCivilizationLevelTypeID=function() return 0 end,
            GetLeaderTypeName=function() return "NORMAL" end}
    end
    function swap()
        update(0.3)
        local first=cfg.CCB_LOBBY_ORDER_V1
        host=new_host
        callback()
        assert(count==1 and cfg.CCB_LOBBY_ORDER_V1==first)
        me=new_host
        callback()
        update(0.3)
        assert(count==2 and cfg.CCB_LOBBY_ORDER_V1~=first)
        return cfg.CCB_LOBBY_ORDER_V1
    end
    """)
    ui.execute((ROOT / "UI/CCB_LobbyOrder.lua").read_text("utf-8-sig"))
    wire = ui.globals().swap()
    expected = [host] + sorted(set(ids) - {host})
    assert wire == "v1|%d|2000:1999|%s" % (host, ",".join(map(str, expected)))
    return wire


MAP_SETUP = """
GameConfiguration={IsNetworkMultiplayer=function() return true end,GetValue=function(k)
    if k=="GAME_SYNC_RANDOM_SEED" then return 1999 end
    if k=="CCB_LOBBY_ORDER_V1" then return wire end
end}
MapConfiguration={GetValue=function(k)
    if k=="RANDOM_SEED" then return 2000 end
    if k=="MAP_SCRIPT" then return "OverlapFixture.lua" end
    if k=="resources" then return richness end
end}
-- IDs for compensation are the real slots, even when BBM uses different indices.
function add(id,x,y,leader)
    local civ=Fixture.addPlayer(id,x,y,leader)
    civ.CCBPlayerID,civ.PlayerIndex=id,30-id
    return civ
end
function bind(leader,resource)
    CCB_StartRules.Profiles[leader]={replaceTerrain=true,conditions={},
        resources={{type="RESOURCE_"..resource,radius=6,minimum=1}}}
end
for _,p in pairs(Fixture.plots) do
    p.t,p.f=1,0
    Fixture.hexes[p.id].IsTaggedAsMinimum=true
end
function unlock(x,y)
    local p=Map.GetPlot(x,y)
    p.f=-1
    Fixture.hexes[p.id].IsTaggedAsMinimum=false
    return p
end
function run(civs)
    if reverse then
        local reversed={}
        for i=#civs,1,-1 do table.insert(reversed,civs[i]) end
        civs=reversed
    end
    return CCB_RegionalCompensation.Run(Fixture.hexMap,civs)
end
"""

FLOOR = """
local a,b=add(7,8,8,"FIRST"), add(0,16,8,"SECOND")
local p=unlock(12,8)
-- Host outer ring has 90 valid plots. 135 food is the exact standard floor.
local remaining=initial-91 -- Shared grass hill contributes 2; 89 others give 1 each.
for i=0,Map.GetPlotCount()-1 do
    local q=Map.GetPlotByIndex(i)
    local d=Map.GetPlotDistance(8,8,q:GetX(),q:GetY())
    if d>=4 and d<=6 and q~=p then
        if remaining>0 then remaining=remaining-1 else q.t=4 end
    end
end
assert(remaining==0)
local alternate=unlock(21,8)
if no_alternate then Fixture.hexes[alternate.id].IsTaggedAsMinimum=true end
if protect_resource then bind("FIRST","WHEAT") end
bind("SECOND","STONE")
local set=ResourceBuilder.SetResourceType
local tried=false
local stone=GameInfo.Resources.RESOURCE_STONE.Index
function ResourceBuilder.SetResourceType(plot,id,n)
    if plot==p and id==stone then tried=true end
    set(plot,id,n)
end
local out=run({a,b})
assert(tried,"no competing edit was exercised")
local allowed=initial>=135 and not protect_resource
assert(out.players[1].edits==1)
assert(out.players[1].before[2].count==90)
assert(p.r==(allowed and stone or GameInfo.Resources.RESOURCE_WHEAT.Index))
if no_alternate then
    assert(not out.ok and out.players[2].edits==0 and #out.changes==1)
    assert(out.players[2].unmet[1]=="RESOURCE_STONE:0/1")
else
    assert(out.players[2].edits==1 and #out.changes==2)
    assert(out.changes[2].plot==(allowed and p.id or alternate.id))
end
"""

BRIDGE = """
-- One previously isolated grass hill, six mountains, one legal pass.
local a,b=add(7,8,8,"FIRST"), add(0,16,8,"SECOND")
local p=unlock(12,9)
for d=0,5 do
    local q=Map.GetAdjacentPlot(12,8,d)
    q.t,q.f=2,-1
end
assert(p:IsImpassable())
bind("FIRST","STONE")
bind("SECOND","STONE")
local out=run({a,b})
assert(out.ok and #out.changes==1 and out.changes[1].topology)
assert(out.players[1].edits==2 and out.players[2].edits==0)
assert(out.players[1].baseBudget==36 and out.players[2].baseBudget==37)
local a0,b0=out.players[1].before,out.players[2].before
assert(a0[1].count+a0[2].count==119 and b0[1].count+b0[2].count==121)
"""

REJECT_BRIDGE = """
-- The isolated desert would dilute a protected food average even if the new
-- pass itself were a grass hill. All proposed openings must roll back.
local a,b=add(7,8,8,"FIRST"),add(0,16,8,"SECOND")
local pass=unlock(12,9)
local island=Map.GetPlot(12,8)
island.t,island.f=6,-1
for d=0,5 do
    local q=Map.GetAdjacentPlot(12,8,d)
    q.t,q.f=2,-1
end
local outer={}
for i=0,Map.GetPlotCount()-1 do
    local q=Map.GetPlotByIndex(i)
    local d=Map.GetPlotDistance(8,8,q:GetX(),q:GetY())
    if d>=4 and d<=6 and not q:IsImpassable() and q~=island then
        table.insert(outer,q)
    end
end
for i=1,math.floor(#outer/2) do outer[i].t=4 end
local setter=TerrainBuilder.SetTerrainType
local tried=false
function TerrainBuilder.SetTerrainType(p,t)
    if p==pass and t~=2 then tried=true end
    setter(p,t)
end
bind("SECOND","STONE")
local out=run({a,b})
assert(tried and not out.ok and #out.changes==0 and not out.topologyChanged)
assert(pass:IsImpassable() and pass.r==-1 and pass.f==-1)
for _,p in ipairs(out.players) do
    assert(#p.plots==119 and p.baseBudget==36 and p.edits==0)
end
assert(#out.players[1].unmet==0 and out.players[2].unmet[1]=="RESOURCE_STONE:0/1")
"""

TRIPLE = """
-- Distances between starts are all eight. The plot lies in all three six-rings.
local a,b,c=add(7,8,5,"FIRST"),add(0,16,5,"SECOND"),add(2,12,13,"THIRD")
local p=unlock(12,9)
for _,name in ipairs({"FIRST","SECOND","THIRD"}) do bind(name,"STONE") end
local out=run({b,c,a})
assert(out.ok and #out.changes==1 and out.changes[1].player==7)
assert(out.changes[1].plot==p.id)
assert(out.players[2].edits==0 and out.players[3].edits==0)
"""


def replay(wire, script, reverse, **options):
    vm = LuaRuntime()
    env = vm.globals()
    lines = []

    def include(name):
        f = ROOT / "Data/BBS Maps/Utility" / (name + ".lua")
        if not f.exists():
            f = ROOT / "UI" / f.name
        vm.execute(f.read_text("utf-8-sig"))

    env.roll = Random(options.get("seed", 0)).randrange
    env.include = include
    env.print = lambda *args: lines.append("\t".join(map(str, args)))
    env.wire, env.reverse, env.richness = wire, reverse, 2
    for key, value in options.items():
        env[key] = value
    vm.execute((ROOT / "tools/prototype_fixture.lua").read_text("utf8"))
    include("CCB_RegionalCompensation")
    vm.execute(MAP_SETUP + script)
    return parse_audit(lines)


MIXED = """
function TerrainBuilder.GetRandomNumber(n) return roll(n) end
local a,b,c=add(7,8,5,"FIRST"),add(0,16,5,"SECOND"),add(2,12,13,"THIRD")
for i=0,Map.GetPlotCount()-1 do
    local p=Map.GetPlotByIndex(i)
    p.t=(roll(10)<6 and 0 or 3)+roll(2)
    p.f=roll(10)<3 and 0 or -1
    Fixture.hexes[p.id].IsTaggedAsMinimum=false
end
bind("FIRST","DEER")
bind("SECOND","STONE")
bind("THIRD","WHEAT")
local out=run({a,b,c})
assert(out.ok)
"""


def zones(plots, width, start):
    """Independent Python walk on the fixture's non-wrapping, odd-r hex grid."""
    row, col = divmod(start, width)
    hits = [set(), set()]
    seen, todo = {start}, [start]
    for tile in todo:
        y, x = divmod(tile, width)
        for dy, dx in ((0, -1), (0, 1), (-1, 0), (-1, 1), (1, 0), (1, 1)):
            xx, yy = x + dx - (1 - y % 2 if dy else 0), y + dy
            idx = yy * width + xx
            if not 0 <= xx < width or not 0 <= idx < len(plots) or idx in seen:
                continue
            seen.add(idx)
            dr = yy - row
            dq = xx - yy // 2 - col + row // 2
            radius = (abs(dr) + abs(dq) + abs(dr + dq)) // 2
            if radius <= 6 and plots[idx][0] in (0, 1, 3, 4):
                hits[int(radius > 3)].add(idx)
                todo.append(idx)
    return hits


def measure(plots, area):
    food = prod = 0
    for i in area:
        terrain, feature, resource = plots[i]
        assert terrain in (0, 1, 3, 4) and feature in (-1, 0, 1)
        assert resource in (-1, 0, 1, 2, 3, 4, 5, 8)
        food += (2 if terrain < 3 else 1) + (feature == 1) + (resource in (0, 1, 2, 3, 8))
        prod += (terrain >= 3) + (terrain % 3) + (feature == 0) + (resource in (4, 5))
    return len(area), food / len(area), prod / len(area)


def verify(audit, band):
    """Apply every edit in log order; independently recompute each slot's live state."""
    plots = [t[:3] for t in audit.plots["before"]]
    starts = {s: audit.starts["major", s] for s in audit.order}
    areas = {s: zones(plots, audit.width, starts[s]) for s in starts}
    rows = {(int(r[1]), int(r[3])-1): dict(zip(r[4::2], map(float, r[5::2])))
            for r in audit.rules if r[0] == "audit"}
    changes = [r for r in audit.rules if r[0] == "edit"]
    offset = 0

    def check(s, prefix):
        for z, area in enumerate(areas[s]):
            for key, value in zip(("tiles", "food", "prod"), measure(plots, area)):
                assert isclose(value, rows[s, z][prefix + key]), (s, z, key, prefix, value)
            for name, standard in (("food", 1.65), ("prod", 1.25)):
                target = standard + (band - 2 - z) * 0.10
                assert isclose(rows[s, z]["target_" + name], target)
                assert isclose(rows[s, z]["floor_" + name], target - 0.05)

    for slot in audit.order:
        check(slot, "before_")
        info, = [r for r in audit.rules if r[:2] == ("slot", str(slot))]
        count = sum(map(len, areas[slot]))
        base = min(50, max(12, ceil(count * (0.25, 0.30, 0.35)[band-1])))
        assert int(info[14]) == base and int(info[12]) == base + 20
        spent = 0
        while offset < len(changes) and int(changes[offset][1]) == slot:
            edit = changes[offset]
            offset += 1
            idx = int(edit[2])
            assert idx not in starts.values() and plots[idx] == tuple(map(int, edit[6:9]))
            new = tuple(map(int, edit[9:12]))
            cost = sum(a != b for a, b in zip(plots[idx], new))
            assert cost == int(edit[3])
            spent += cost
            before = {(s, z): measure(plots, area) for s in starts for z, area in enumerate(areas[s])}
            opened_pass = plots[idx][0] == 2
            plots[idx] = new
            if opened_pass:
                areas = {s: zones(plots, audit.width, starts[s]) for s in starts}
            for (s, z), old in before.items():
                current = measure(plots, areas[s][z])
                for j, key in enumerate(("floor_food", "floor_prod"), 1):
                    assert current[j] + 1e-9 >= min(old[j], rows[s, z][key]), (s, z, key, edit)
        assert spent == int(info[10]) and spent <= base + 20
    assert offset == len(changes) and plots == [t[:3] for t in audit.plots["after"]]
    for slot in starts:
        check(slot, "")
    overlaps = {(s, t):len(set.union(*areas[s]) & set.union(*areas[t]))
                for i, s in enumerate(audit.order) for t in audit.order[i+1:]}
    actual = {(int(r[1]), int(r[2])):int(r[3]) for r in audit.rules if r[0] == "overlap"}
    assert overlaps == actual and min(overlaps.values()) > 0


def main():
    pair = publish([0, 7], 7)
    triple = publish([2, 7, 0], 7)
    cases = [
        ("no regression below floor", pair, FLOOR, "failed", dict(initial=133)),
        ("floor preserved", pair, FLOOR, "within_tolerance", dict(initial=134)),
        ("safe shared rewrite", pair, FLOOR, "within_tolerance", dict(initial=135)),
        ("binding protected despite surplus", pair, FLOOR, "within_tolerance",
         dict(initial=138, protect_resource=True)),
        ("impossible competing binding", pair, FLOOR, "failed", dict(initial=134, no_alternate=True)),
        ("mountain pass opens two tiles", pair, BRIDGE, "target", {}),
        ("reject pass reducing prior yield", pair, REJECT_BRIDGE, "failed", {}),
        ("one shared resource for three seats", triple, TRIPLE, "target", {}),
    ]
    cases.extend((f"mixed seed {i}", triple, MIXED, None, dict(seed=i, richness=1+i%3)) for i in range(12))
    for label, wire, scenario, expected, options in cases:
        a, b = (replay(wire, scenario, rev, **options) for rev in (False, True))
        assert a.order == ((7, 0) if wire == pair else (7, 0, 2))
        assert not list(differences(a, b)), label
        if expected:
            assert a.outcome == (expected,), (label, a.outcome)
        verify(a, options.get("richness", 2))
        print("PASS", label, "expected", expected or "pass", "observed", a.outcome[0], "changes", a.edits)
    for invalid in (None, pair.replace("1999", "2000"), triple):
        result = replay(invalid, "run({add(0,16,8,'SECOND'),add(7,8,8,'FIRST')})", False)
        assert result.outcome[0] == "order_unverified" and result.edits == 0
    print(f"{len(cases)} paired overlap cases and 3 invalid lobby cases passed")


if __name__ == "__main__":
    main()
