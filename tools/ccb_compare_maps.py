"""Compare every XP2 random map overridden by CCB, using both actual script trees."""
import argparse
import multiprocessing
import sqlite3
import json
import sys
import time
from pathlib import Path
import ccb_preview_batch as batch
from ccb_seed_report import expected_profiles

LINE = [("LEADER_MANSA_MUSA","CIVILIZATION_MALI"),("LEADER_MER_MANNERHEIM","CIVILIZATION_MER_FINLAND"),
        ("LEADER_AMBIORIX","CIVILIZATION_GAUL"),("LEADER_TRAJAN","CIVILIZATION_ROME"), *batch.EXTRA]
MAPS = ("Archipelago_XP2 Continents_Islands Continents Fractal Highlands_XP2 InlandSea Island_Plates Lakes "
        "Pangaea Primordial Seven_Seas Shuffle Small_Continents Splintered_Fractal Terra Tilted_Axis Wetlands_XP2 "
        "Pangaea_Ultima Rich_Highlands_XP2 Tilted_Axis_Wrap DWArchipelago DWContinents DWFractal DWMixedIslands "
        "DWMixedLand DWPangaea DWSmallContinents PerfectWorld6").split()


def legacy_bias(path):
    """Inject actual bias rows from a read-only gameplay snapshot in both trees."""
    code=[]
    with sqlite3.connect(path.resolve().as_uri()+"?mode=ro&immutable=1",uri=True) as db:
        db.row_factory=sqlite3.Row
        for table in ("StartBiasTerrains","StartBiasResources","StartBiasFeatures","StartBiasRivers",
                      "StartBiasCustom","StartBiasNegatives","Leaders_XP2"):
            rows=[]
            for row in db.execute("SELECT * FROM "+table+" ORDER BY rowid"):
                values=[k+"="+json.dumps(bool(v) if k=="OceanStart" else v)
                        for k,v in dict(row).items() if v is not None]
                rows.append("{"+",".join(values)+"}")
            code.append("SIM.gameData."+table+"={"+",".join(rows)+"}")
            if table not in ("StartBiasCustom","StartBiasNegatives"):
                code.append("""do
 local ids={}
 local rows=SIM.gameData.%s
 for i,r in ipairs(rows) do if r.LeaderType then ids[r.LeaderType]=r end end
 GameInfo.%s=setmetatable(ids,{__call=function()
  local i=0
  return function() i=i+1;return rows[i] end
 end})
end""" % (table,table))
    return "\n".join(code)+"\n"


def play(task):
    base, pack, out, name, seed, version, budget, lineup, db = task
    sys.path.insert(0, str(batch.PREVIEW))
    import loadtest
    root = batch.ROOT if version == "new" else base
    batch.LINEUP = lineup
    batch.PROFILE = pack / "Profiles.sql"
    batch.EXTERNAL = expected_profiles(batch.PROFILE.read_bytes(), [a for a,b in lineup])
    pre = batch.setup_probe()
    if version == "old" or name == "Mirror":
        pre = pre[pre.index("local roster"):pre.index("local run = CCB_")] + pre[pre.index("-- loadtest drops"):]
    pre = pre.replace('if line:find("[CCB_",', 'if line:find("not supported by BBM",1,true) or line:find("[CCB_",')
    if db:
        pre = legacy_bias(db)+pre
    if name != "Mirror":
        # Bound diagnosis only. Never skip balancing or turn a loop into a pass.
        pre += """
local relocate=SpawnBalancing.RelocateRandomHexToNextRing
local calls=0
function SpawnBalancing:RelocateRandomHexToNextRing(...)
    calls=calls+1
    assert(calls<2000,"BBM repeated relocation limit")
    return relocate(self,...)
end
"""
    pre += """
-- Match native resource Index reads when stock generators pass Hash.
local resourceID,amounts={},{}
for r in GameInfo.Resources() do
    if r.Hash then resourceID[r.Hash]=r.Index end
end
local methods=getmetatable(Map.GetPlotByIndex(0)).__index
local function storeResource(p,r,q)
    local idx=p:GetIndex()
    SIM.resource[idx]=resourceID[r] or r
    amounts[idx]=(r and r~=-1) and math.max(1,q or 1) or 0
end
methods.GetResourceTypeHash=function(p)
    local r=GameInfo.Resources[p:GetResourceType()]
    return r and r.Hash or -1
end
methods.IsVolcano=function(p)
    local f=GameInfo.Features[p:GetFeatureType()]
    return f and f.FeatureType=="FEATURE_VOLCANO" or false
end
-- The preview's default CanHaveResource accepts fish on bare land.
-- Use XP2 eligibility rows for the initial generator in both versions too.
local onTerrain,onFeature={},{}
for r in GameInfo.Resource_ValidTerrains() do
    if r.ResourceType and r.TerrainType then onTerrain[r.ResourceType..":"..r.TerrainType]=true end
end
for r in GameInfo.Resource_ValidFeatures() do
    if r.ResourceType and r.FeatureType then onFeature[r.ResourceType..":"..r.FeatureType]=true end
end
ResourceBuilder.CanHaveResource=function(p,id)
    local r=GameInfo.Resources[resourceID[id] or id]
    if not r or not p or p:GetResourceType()~=-1 or p:IsImpassable() or p:IsNaturalWonder() then return false end
    local f=GameInfo.Features[p:GetFeatureType()]
    local t=GameInfo.Terrains[p:GetTerrainType()]
    if f then return onFeature[r.ResourceType..":"..f.FeatureType]==true end
    return t and onTerrain[r.ResourceType..":"..t.TerrainType]==true or false
end
methods.SetResourceType=storeResource
ResourceBuilder.SetResourceType=storeResource
methods.GetResourceCount=function(p)
    return amounts[p:GetIndex()] or (p:GetResourceType()~=-1 and 1 or 0)
end
-- Native fertility is regional. The preview's single-plot proxy caps at
-- 4.5, which makes PerfectWorld's >=10 test impossible by construction.
if MapConfiguration.GetValue("MAP_SCRIPT")=="PerfectWorld6.lua" then
    local single=StartPositioner.GetPlotFertility
    function StartPositioner.GetPlotFertility(i,...)
        local p=Map.GetPlotByIndex(i)
        local v=single(i,...)
        for d=0,5 do
            local q=Map.GetAdjacentPlot(p:GetX(),p:GetY(),d)
            if q then v=v+single(q:GetIndex(),...) end
        end
        return v
    end
end
"""
    script = name + ".lua"
    if name in ("Rich_Highlands_XP2", "Pangaea_Ultima"):
        script = script.lower()
    opts = {"MAP_SCRIPT":script, "resources":2}
    if name != "Shuffle":
        opts["rainfall"] = 2
        if not name.startswith("Tilted"):
            opts["temperature"] = 2
        if name != "Highlands_XP2":
            opts["world_age"] = 1 if name == "Rich_Highlands_XP2" else 2
        if name not in ("Highlands_XP2","Rich_Highlands_XP2","Pangaea_Ultima","InlandSea","Seven_Seas"):
            opts["sea_level"] = 2
    entry = root / "Data/BBS Maps" / script.lower()
    if name == "Mirror":
        entry = base.parents[3]/"common/Sid Meier's Civilization VI/DLC/Expansion2/Maps/BalanceMaps/Mirror.Lua"
    tag = out / f"{name}-{seed}-{version}"
    log = tag.with_suffix(".log")
    start = time.monotonic()
    row = dict(name=name, seed=seed, version=version, lineup=lineup, options=opts, status="error")
    try:
        res = loadtest.run_one(str(root), map_file=entry.name, size="84x54", seed=seed, tag=str(tag),
                               ruleset="xp2", quiet=True, opts=opts,
                               printfile=str(log), probe_pre=pre, budget=budget,
                               entry_override=str(entry) if name=="Mirror" else None)
        tag.with_suffix(".engine.json").write_text(json.dumps(res, ensure_ascii=False, indent=1), "utf8")
        if not res["ok"] or res["partial"] or res["terrain_written"] != 84*54:
            raise ValueError(str((res["err"], res["terrain_written"])))
        used = {Path(k).resolve():v["sha256"] for k,v in res["source_files"].items()}
        required = [] if name=="Mirror" else ["BBM_AssignStartingPlots.lua","BBM_MapUtils.lua",
                                                   "BBM_SpawnBalancing.lua","BBM_CivilizationAssign.lua"]
        if version == "new" and name!="Mirror":
            required += ["CCB_StartRules.lua","CCB_RegionalCompensation.lua"]
        for path in [entry]+[entry.parent/"Utility"/x for x in required]:
            if used.get(path.resolve()) != batch.digest(path):
                raise ValueError("unverified script "+str(path))
        grid = dict(line.split("=",1) for line in Path(res["outfile"]).read_text("utf8").splitlines())
        ids = list(map(int,grid["START"].split(",")))
        row.update(land=res["land_pct"], minors=sum(i>8 for i in ids),
                   starts=[ids.index(i) if i in ids else -1 for i in range(1,9)])
        lines = log.read_text("utf8").splitlines()
        row["fallback"]=any("Go to Firaxis" in s or "fallback" in s or "not supported by BBM" in s for s in lines)
        if not all(ids.count(i)==1 for i in range(1,9)):
            raise ValueError("missing major starts")
        if version == "new" and name!="Mirror":
            fallback=row["fallback"]
            row.update(batch.audit(lines,2))
            row["fallback"] |= fallback
            if [p["start"][1]*84+p["start"][0] for p in row["players"]] != row["starts"]:
                raise ValueError("final starts differ from audit")
        else:
            row["status"]="generated"
    except Exception as exc:
        row.update(status="error",error=str(exc)[:1200])
    row["seconds"]=round(time.monotonic()-start,1)
    tag.with_suffix(".json").write_text(json.dumps(row, ensure_ascii=False, indent=1),"utf8")
    print(tag.name, row["status"],row["seconds"],row.get("error","")[:120],flush=True)


def main():
    p=argparse.ArgumentParser()
    for arg in ["base","pack","out"]:
        p.add_argument("--"+arg, type=Path, required=True)
    p.add_argument("--maps",nargs="+",choices=MAPS+["Mirror"],default=MAPS[:20]+["Mirror"])
    p.add_argument("--seeds",nargs="+",type=int,default=[1405,1410,1411])
    p.add_argument("--workers",type=int,default=4)
    p.add_argument("--budget",type=int,default=250)
    p.add_argument("--lineup",type=Path)
    p.add_argument("--gameplay",type=Path,help="read-only gameplay database for the old civilization biases")
    p.add_argument("--versions",choices=["new","old"],nargs="+",default=["new","old"])
    a=p.parse_args()
    lineup=json.loads(a.lineup.read_text("utf-8-sig")) if a.lineup else LINE
    if len(lineup)!=8 or len({row[0] for row in lineup})!=8:
        p.error("need eight unique leaders")
    a.out.mkdir(parents=True,exist_ok=False)
    tasks=[(a.base.resolve(),a.pack.resolve(),a.out.resolve(),name,s,v,a.budget,lineup,a.gameplay)
           for s in a.seeds for name in a.maps for v in a.versions]
    if a.gameplay:
        (a.out/"snapshot.sha256").write_text(batch.digest(a.gameplay),"ascii")
    with multiprocessing.get_context("spawn").Pool(a.workers, maxtasksperchild=3) as pool:
        pool.map(play,tasks,chunksize=1)


if __name__=="__main__":
    main()
