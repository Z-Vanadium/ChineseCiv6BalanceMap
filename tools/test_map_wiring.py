"""Offline entry-point, bias and fallback smoke tests. Run with python -B tools/test_map_wiring.py."""
from pathlib import Path
import re
import unittest
import xml.etree.ElementTree as ET

from lupa.lua51 import LuaRuntime

ROOT = Path(__file__).resolve().parents[1]
MAPS = ROOT / "Data/BBS Maps"
UTILITY = MAPS / "Utility"
NORMAL = {
    "Highlands_XP2.lua": 15, "rich_highlands_xp2.lua": 15, "Lakes.lua": 15,
    "InlandSea.lua": 14, "pangaea_ultima.lua": 14, "Seven_Seas.lua": 13,
    "Pangaea.lua": 12, "Primordial.lua": 12, "Shuffle.lua": 12,
    "Tilted_Axis.lua": 12, "Tilted_Axis_Wrap.lua": 12, "Terra.lua": 8,
    "Continents.lua": 10, "Continents_Islands.lua": 10, "Island_Plates.lua": 10,
    "Archipelago_XP2.lua": 10, "Small_Continents.lua": 10, "Fractal.lua": 10,
    "Splintered_Fractal.lua": 10, "Wetlands_XP2.lua": 10,
}
EXTRA = {"PerfectWorld6.lua", "DWArchipelago.lua", "DWContinents.lua", "DWFractal.lua",
         "DWPangaea.lua", "DWSmallContinents.lua", "DWMixedLand.lua", "DWMixedIslands.lua"}
MODULES = ("BBM_MapUtils", "CCB_StartRules", "BBM_CivilizationAssign", "BBM_AssignStartingPlots")


def runtime():
    lua = LuaRuntime()
    lua.execute("GetGameInfoIndex=function() return 0 end; include=function() end; print=function() end")
    for name in MODULES:
        lua.execute((UTILITY / (name + ".lua")).read_text("utf-8-sig"), name=name)
    lua.execute("""
        g_TERRAIN_TYPE_COAST=15; g_TERRAIN_TYPE_OCEAN=16
        local function none() return function() end end
        GameInfo={Leaders_XP2={}, StartBiasTerrains=none, StartBiasFeatures=none,
                  StartBiasResources=none, StartBiasRivers=none}
        GameInfo.Resources=function()
            local done=false
            return function()
                if not done then done=true; return {Name="LOC_RESOURCE_DEER_NAME",Index=7} end
            end
        end
        bbs_custom_bias={}; bbs_negative_bias={}
        MapConfiguration={GetValue=function(key)
            if key=="MAP_SCRIPT" then return script end
            if key=="BBMMinDistance" and setting~=nil then return setting end
        end}
    """)
    return lua


# Run the actual BBM entry point with both an unsupported map and exhausted
# placement attempts. Stub game services, map data and final compensation so
# that a missing call, misplaced start or lost error is detected.
FALLBACK = """
local function noop() end
local function zero() return 0 end
local function one() return 1 end
local function two() return 2 end
Game={SetProperty=function(self,k,v) self[k]=v end}
GameConfiguration={GetValue=noop, IsAnyMultiplayer=function() return false end}
Map={GetGridSize=function() return 44,26 end, GetMapSize=one,
     GetPlotDistance=function(x,y,u,v) return math.abs(x-u) end}
PlayerManager={GetAliveMajorIDs=function() return {0,1} end,GetAliveMajorsCount=two,
               GetAliveMinorIDs=function() return {} end, GetAliveMinorsCount=zero}
if pool then
    PlayerManager.GetAliveMinorIDs=function() return {2,3,4} end
    PlayerManager.GetAliveMinorsCount=function() return 3 end
end
Players={}; PlayerConfigurations={}
for i=0,4 do
    Players[i]={GetTeam=one,GetStartingPlot=function(self) return self.spawn end}
    PlayerConfigurations[i]={GetHandicapTypeID=zero,GetLeaderTypeName=function() return "L"..i end,
        GetCivilizationTypeName=function() return "C"..i end}
end
DB={Query=function(sql)
    if sql:find("StartBiasNegatives") then
        return {{CivilizationType="C0",ResourceType="RESOURCE_DEER",Tier=1}}
    end
    return {}
end}
HexMap.new=function(w,h,name)
    local map=setmetatable({mapScript=name,centroidsArray={},mapCostal={},PrintHexPeninsuleMap=noop,
        RunKmeans=noop,PrintHexMap=noop,LookForHills=zero,GetLandHexList=one,
        GetNumberMajorSpawnable=zero,ResetSpawnableHex=noop,
        GetHexInMap=function(self,x,y) return {x=x,y=y} end},{__index=HexMap})
    if pool then
        map.RunKmeans=nil
        local points={}
        for i=1,pool do
            local p=Hex.new(i,1)
            p.ResourceType=-1; p.FeatureType=-1; p.TerrainType=0
            p.HexResource={}; p.TerrainsScore={[0]=1}; p.ResourcesScore={}; p.TundraScore=0
            p.IsMajorSpawnable=false
            points[i]=p
        end
        map.GetNonExtremCostalTiles=function() return #points,points end
        map.ClearCentroidsInMap=noop
        map.TeamerConfig=TeamerConfigStandard
    end
    map.minimumDistanceMajorToMajorCivs=map:SetMinimumDistanceMajorToMajorCivs()
    return map
end
TerrainBuilder={GetRandomNumber=function(n) assert(n>0,"empty RNG pool"); return 0 end}
g_FEATURE_NONE=-1;g_TERRAIN_TYPE_NONE=-1
local tries, assigned, audits=0,0,0
local place=CivilizationAssignSpawn.AssignSpawnByCentroid
CivilizationAssignSpawn.AssignSpawnByCentroid=function(self,map)
    tries=tries+1
    return place(self,map)
end
AssignStartingPlots={Create=function(args)
    assert(args.tag=="expected"); assigned=assigned+1
    for i=0,1 do
        Players[i].spawn={GetX=function() return i*spacing end,GetY=one}
    end
end}
CCB_RegionalCompensation={Run=function(map,civs,reason)
    assert(assigned==1 and #civs==2)
    if pool then
        assert(#map.centroidsArray<=pool)
        if pool>=2 then assert(#map.centroidsArray>0) end
    end
    assert(Game.BBM_ACTUALMINDIST==spacing and Game.BBM_MAJOR_DISTANCE==10)
    if spacing<10 then assert(reason=="fallback_min_distance") else assert(reason==nil) end
    for _,c in ipairs(civs) do
        assert(c.StartingHex.x==c.CCBPlayerID*spacing and c.StartingHex.y==1)
        for _,record in ipairs(c.CentroidsScore) do
            assert(record.Score==record.Score and record.MeanPeninsulaScore==record.MeanPeninsulaScore,
                "empty BBM cluster generated NaN")
        end
        if c.CCBPlayerID==0 then
            local b=c.CivilizationBiases[1]
            assert(b and b.Type=="NEGATIVE_RESOURCES" and b.Value==7,"lost negative resource")
        end
    end
    audits=audits+1
end}
BBS_Assign({tag="expected"})
assert(assigned==1 and audits==1 and Game.BBM_RESPAWN==false)
assert(tries==(normal and 5 or 0) and Game.BBM_SUPPORTEDMAP==normal)
"""


class MapWiring(unittest.TestCase):
    def test_manifest_and_entry_scripts(self):
        manifest = ET.parse(ROOT / "CCB Maps.modinfo")
        packaged = {f.text.lower() for f in manifest.findall("./Files/File")}
        imported = {f.text.lower() for f in manifest.findall("./InGameActions/ImportFiles/File")}
        maps = {p for p in imported if re.fullmatch(r"data/bbs maps/[^/]+\.lua", p)}
        self.assertEqual(maps, {"data/bbs maps/" + m.lower() for m in set(NORMAL) | EXTRA})
        required = {"data/bbs maps/utility/" + n.lower() + ".lua"
                    for n in (*MODULES, "CCB_ClimateBuffer", "CCB_RegionalCompensation")}
        required.add("ui/ccb_slotorder.lua")
        self.assertFalse(required - imported)
        self.assertFalse((required | maps) - packaged)
        for script in sorted(set(NORMAL) | EXTRA):
            with self.subTest(script=script):
                source = (MAPS / script.lower()).read_text("utf-8-sig")
                code = re.sub(r"--\[\[.*?\]\]|--[^\n]*", "", source, flags=re.S)
                self.assertIn('include "BBM_AssignStartingPlots"', code)
                generate = code.split("function GenerateMap()", 1)[1].split("\nfunction ", 1)[0]
                self.assertEqual(generate.count("BBS_Assign("), 1)
                if script != "PerfectWorld6.lua":
                    self.assertLess(generate.index("CCB_ClimateBuffer.Apply("), generate.index("ApplyBaseTerrain("))
                    self.assertLess(generate.index("ApplyBaseTerrain("), generate.index("BBS_Assign("))

    def test_spacing_and_wrap(self):
        lua = runtime()
        self.assertEqual(set(lua.globals().MapScripts.values()), set(NORMAL) | EXTRA)
        for script, default in {**NORMAL, **dict.fromkeys(EXTRA, 10)}.items():
            lua.globals().script = script
            for setting, expected in [(0, default), (8, 8), (None, default), ("0", default), ("8", 8)]:
                lua.globals().setting = setting
                actual = lua.eval("HexMap.SetMinimumDistanceMajorToMajorCivs({mapScript=script})")
                self.assertEqual(actual, expected, (script, setting))
            self.assertEqual(lua.eval("HexMap.CanCircumnavigate({mapScript=script})"),
                             script not in {"InlandSea.lua", "Tilted_Axis.lua"})

    def test_firaxis_fallback(self):
        for script in sorted(set(NORMAL) | EXTRA):
            with self.subTest(script=script):
                lua = runtime()
                lua.globals().script = script
                lua.globals().normal = script in NORMAL or script in EXTRA
                lua.globals().setting = 10
                lua.globals().spacing = 9 if "island" in script.lower() else 10
                source = (MAPS / script.lower()).read_text("utf-8-sig")
                wrapper = re.search(r"(?ms)^function BBS_Assign\(args\).*?^end", source)
                self.assertIsNotNone(wrapper)
                lua.execute(wrapper[0], name=script)
                lua.execute(FALLBACK)

    def test_external_map_keeps_firaxis_fallback(self):
        lua = runtime()
        lua.globals().script = "other.lua"
        lua.globals().normal = False
        lua.globals().setting = lua.globals().spacing = 10
        lua.execute("function BBS_Assign(args) BBM_AssignStartingPlots.Create(args) end")
        lua.execute(FALLBACK)

    def test_ffa_search_keeps_distance_and_backtracks_without_writing(self):
        lua = runtime()
        lua.execute("""
        local function hex(id)
            return {Plot={GetIndex=function() return id end}}
        end
        local function civ(i, candidateIds)
            local tiles={}
            for _,id in ipairs(candidateIds) do tiles[#tiles+1]=hex(id) end
            return {CCBPlayerID=i,CivilizationLeader="TEST",
                    CalculateOrderCentroidsScore=function(c)
                        c.CentroidsScore={{ValidTilesBias=tiles}}
                    end,
                    ComputeHexScoreCiv=function(c,h) return 100 end}
        end
        local map={minimumDistanceMajorToMajorCivs=3}
        function map:GetAllHexInRing(h,r)
            assert(r==3)
            local around={}
            for i=-r,r do around[#around+1]=hex(h.Plot:GetIndex()+i) end
            return around
        end
        local solve=BBM_AssignStartingPlots.FindCompatibleStarts
        for _,ids in ipairs({{10,20},{20,10}}) do
            local a,b=civ(0,ids),civ(1,{11,13})
            local picks=assert(solve({a,b},map))
            assert(picks[1].id==20 and picks[2].id==11)
            assert(not a.StartingHex and not b.StartingHex)
        end
        assert(not solve({civ(0,{10}),civ(1,{13})},map))
        assert(not solve({civ(0,{}),civ(1,{13})},map))
        """)

    def test_mountain_rescue_makes_progress_or_exits(self):
        lua = runtime()
        lua.execute((UTILITY / "BBM_SpawnBalancing.lua").read_text("utf-8-sig"))
        lua.execute("""
        function GetShuffledCopyOfTable(list) return list end
        for _,possible in ipairs({false,true}) do
            local calls,attempts,bonus=0,0,0
            local r={STANDARD_YIELD_TILES={1,2,3},HIGH_YIELD_TILES={},HIGH_EXTRA_YIELDS={},
                     EMPTY_TILES={},LOW_YIELD_TILES={},MOUNTAINS={{},{PrintXY=function() return "p" end}}}
            local s={RingTables={[3]=r},MaxRing=6}
            function s:PlaceRelocatedHexOnRing() end
            function s:Find22TilesInRing() return {} end
            function s:TerraformRandomInRing()
                if attempts>0 then bonus=bonus+1;return {} end
            end
            function s:RelocateRandomHexToNextRing()
                calls=calls+1
                assert(calls==1,"unbounded relocation loop")
            end
            function s:TerraformHex(p)
                attempts=attempts+1
                return possible and p==r.MOUNTAINS[2]
            end
            SpawnBalancing.ApplyMinimalLandTiles(s,3,3)
            assert(calls==1 and attempts==2 and bonus==(possible and 1 or 0))
        end
        """)

    def test_stressed_archipelago(self):
        source = (MAPS / "archipelago_xp2.lua").read_text("utf-8-sig")
        for count in (0, 1, 2, 3, 5, 10):
            with self.subTest(count=count):
                lua = runtime()
                lua.globals().script = "Archipelago_XP2.lua"
                lua.globals().normal = True
                lua.globals().pool = count
                lua.globals().spacing = 9
                wrapper = re.search(r"(?ms)^function BBS_Assign\(args\).*?^end", source)
                lua.execute(wrapper[0])
                lua.execute(FALLBACK)

    def test_empty_placement_scores(self):
        runtime().execute("""
            local c=CivilizationAssignSpawn.new({}, "L", "C", 1, 1)
            assert(c:ComputeBiasScoreCivCentroid({HexCluster={}})==0)
            c.GetValidSpawnsInHexList=function() return {{PeninsulaScore=30}} end
            c.IsBiasRespected=function() return false end
            local scores=c:CalculateOrderCentroidsScore({centroidsArray={{HexCluster={{}}}}})
            assert(scores[1].MeanPeninsulaScore==0)
        """)

    def test_exclusions(self):
        runtime().execute("""
            g_FEATURE_JUNGLE=2
            local function civ() return CivilizationAssignSpawn.new({}, "L", "C", 1, 1) end
            local hex={AllRing6Map={ {}, {}, {}, {} }}
            local function valid(c) return c:IsBiasRespected(hex,{}) end
            assert(valid(civ()))
            bbs_negative_bias={{CivilizationType="C",TerrainType="TERRAIN_OCEAN",Tier=2},
                               {CivilizationType="C",ResourceType="RESOURCE_DEER",Tier=3},
                               {CivilizationType="C",FeatureType="FEATURE_JUNGLE",Tier=4}}
            local neg=civ()
            assert(neg.CivilizationBiases[1].Value==16)
            assert(valid(neg),"negative rules alone must not reject every candidate")
            for _,tile in ipairs({{TerrainType=16},{ResourceType=7},{FeatureType=2}}) do
                hex.AllRing6Map[3]={tile}
                assert(not valid(neg))
                hex.AllRing6Map[3]={}
                hex.AllRing6Map[4]={tile}
                assert(valid(neg))
            end
            local mixed=civ()
            mixed.IsJungleBias=true
            mixed.CivilizationBiases={{Type="FEATURES",Value=2,IsNegative=false},
                                     {Type="NEGATIVE_TERRAINS",Value=16,IsNegative=true}}
            local jungle={FeatureType=2}
            hex.AllRing6Map[1]={jungle,jungle}
            assert(not valid(mixed))
            hex.AllRing6Map[2]={jungle}
            assert(valid(mixed))
            hex.AllRing6Map[3]={{TerrainType=16}}
            assert(not valid(mixed),"jungle success must not bypass an exclusion")
            CCB_StartRules.Profiles.L={replaceTerrain=true}
            assert(civ().IsNoBias and valid(civ()))
        """)

    def test_ocean_start(self):
        runtime().execute("""
            GameInfo.Leaders_XP2.L={OceanStart=true}
            local function civ() return CivilizationAssignSpawn.new({}, "L", "C", 1, 1) end
            local inherited=civ()
            assert(inherited.IsCoastalBias and inherited.CivilizationBiases[1].Value==15)
            CCB_StartRules.CivilizationProfiles.C={replaceTerrain=true}
            assert(civ().IsNoBias and not civ().IsCoastalBias)
            CCB_StartRules.Profiles.L={replaceTerrain=false}
            assert(civ().IsCoastalBias)
            CCB_StartRules.Profiles.L={replaceTerrain=true}
            assert(civ().IsNoBias and not civ().IsCoastalBias)
        """)


if __name__ == "__main__":
    unittest.main()
