"""XP2 fixed-map offline controls. Load the original grid and sample eight seats.
TSL uses real scenario coordinates, ordinary maps use the preview's stock start
assignment. Neither route calls BBM. Do not count these as CCB rule passes.
"""
import argparse
import hashlib
import json
import random
import sqlite3
import sys
from pathlib import Path
import ccb_compare_maps as pair
import ccb_preview_batch as batch


def connect(path):
    return sqlite3.connect(path.resolve().as_uri()+"?immutable=1&mode=ro",uri=True)


def lua_source(path,config,seed):
    with connect(path) as db:
        w,h=db.execute("select Width,Height from Map").fetchone()
        tiles=db.execute("""select p.ID,p.TerrainType,f.FeatureType,r.ResourceType,r.ResourceCount,
                s.IsNEOfRiver,s.IsWOfRiver,s.IsNWOfRiver
            from Plots p left join PlotFeatures f on f.ID=p.ID
            left join PlotResources r on r.ID=p.ID left join PlotRivers s on s.ID=p.ID order by p.ID""").fetchall()
        positions=dict(db.execute("select Plot,Value from StartPositions where Type='LEADER'"))
    positions.update(config.execute("select Plot,Value from MapStartPositions where Type='LEADER' and Map like ?",("%/"+path.name,)))
    assert len(tiles)==w*h and all(i==row[0] for i,row in enumerate(tiles))
    tsl=path.stem.startswith("TSL")
    selected=[]
    if tsl:
        rng=random.Random(seed)
        for minor,limit in [(False,8),(True,12)]:
            ids=sorted(i for i,v in positions.items() if ("MINOR_CIV" in v)==minor)
            rng.shuffle(ids)
            selected+=ids[:limit]
        assert len({positions[i] for i in selected[:8]})==8
    code="""-- WorldBuilder controls use the default ruleset without Secret Societies.
local ids={}
for r in GameInfo.Resources() do ids[r.Hash]=r end
local set=ResourceBuilder.SetResourceType
ResourceBuilder.SetResourceType=function(p,id,count)
    local r=ids[id] or GameInfo.Resources[id]
    if r and r.ResourceClassType=="RESOURCECLASS_LEY_LINE" then return end
    return set(p,r and r.Index or id,count)
end
local source={\n"""+",\n".join(
        "{"+",".join([json.dumps(t),json.dumps(f or ""),json.dumps(r or ""),str(q or 0),str((ne or 0)+2*(west or 0)+4*(nw or 0))])+"}"
        for _,t,f,r,q,ne,west,nw in tiles)+"}\n"
    code+="""
function GenerateMap()
 local miss=0
 local function row(tbl,key)
    if key=="" then return -1 end
    if not tbl[key] then miss=miss+1;return -1 end
    return tbl[key].Index
 end
 for j,t in ipairs(source) do
    local p=Map.GetPlotByIndex(j-1)
    TerrainBuilder.SetTerrainType(p,assert(GameInfo.Terrains[t[1]]).Index)
    SIM.feature[j-1]=row(GameInfo.Features,t[2])
    SIM.resource[j-1]=row(GameInfo.Resources,t[3])
    if t[5]>0 then SIM.river[j-1]={ne=t[5]%2==1,w=math.floor(t[5]/2)%2==1,nw=t[5]>=4} end
 end
 AreaBuilder.Recalculate()
 TerrainBuilder.AnalyzeChokepoints()
 TerrainBuilder.StampContinents()
 print("[CCB_FIXED]",#source,miss)
"""
    if tsl:
        code+="local starts={"+",".join(map(str,selected))+"}\n"
        code+="for j,i in ipairs(starts) do Players[j-1]:SetStartingPlot(Map.GetPlotByIndex(i)) end\n"
    else:
        code+="""AssignStartingPlots.Create({MIN_MAJOR_CIV_FERTILITY=300,MIN_MINOR_CIV_FERTILITY=50,
        MIN_BARBARIAN_FERTILITY=1,START_MIN_Y=15,START_MAX_Y=15,START_CONFIG=2,LAND=true,
        IGNORESTARTBIAS=false,STARTALLONLAND=true})\n"""
    return w,h,code+"end\n",selected,[positions[i] for i in selected[:8]]


def main():
    parser=argparse.ArgumentParser()
    for arg in ("base","config","out"):
        parser.add_argument("--"+arg,type=Path,required=True)
    args=parser.parse_args()
    sys.path.insert(0,str(batch.PREVIEW))
    import loadtest
    base=args.base.resolve()
    dlc=base.parents[3]/"common/Sid Meier's Civilization VI/DLC"
    loader=dlc/"Expansion2/Maps/BalanceMaps/Mirror.Lua"
    out=args.out.resolve()
    out.mkdir(parents=True,exist_ok=False)
    cfg=connect(args.config)
    batch.LINEUP=pair.LINE
    pre=batch.setup_probe()
    pre=pre[pre.index("local roster"):pre.index("local run = CCB_")]+pre[pre.index("-- loadtest drops"):]
    for path in sorted(dlc.rglob("*_XP2.Civ6Map")):
        for seed in [1405,1410,1411]:
            w,h,code,selected,names=lua_source(path,cfg,seed)
            for ver,folder in [("old",base),("new",batch.ROOT)]:
                tag=out/f"{path.stem}-{seed}-{ver}"
                log=tag.with_suffix(".log")
                row=dict(name=path.stem,version=ver,seed=seed,tsl=bool(selected),width=w,height=h,
                         leaders=names or [a for a,b in pair.LINE],source=hashlib.sha256(path.read_bytes()).hexdigest())
                try:
                    r=loadtest.run_one(str(folder),map_file="Mirror.Lua",size=f"{w}x{h}",seed=seed,tag=str(tag),
                                       ruleset="xp2",quiet=True,entry_override=str(loader),
                                       printfile=str(log),probe_pre=pre+code,budget=50)
                    if not r["ok"] or r["partial"] or r["terrain_written"]!=w*h:
                        raise ValueError(str(r["err"])[:280])
                    data=dict(line.split("=",1) for line in Path(r["outfile"]).read_text().splitlines())
                    ids=list(map(int,data["START"].split(",")))
                    starts=[ids.index(k) for k in range(1,9)]
                    if selected and starts!=selected[:8]:
                        raise ValueError("preview moved a scripted start")
                    trace=next(s for s in log.read_text().splitlines() if s.startswith("[CCB_FIXED]"))
                    row.update(status="fixed",starts=starts,land=r["land_pct"],minors=sum(i>8 for i in ids),
                               unmapped=int(trace.split()[-1]))
                except Exception as e:
                    row.update(status="error",error=str(e))
                tag.with_suffix(".json").write_text(json.dumps(row,indent=1),"utf8")
                print(tag.name,row["status"],row.get("error","")[:110],flush=True)


if __name__=="__main__":
    main()
