"""Build a self-contained chart from paired CCB offline grid exports."""
import argparse
import base64
import csv
import json
from pathlib import Path
from ccb_compare_maps import MAPS

NAMES = ("群岛 大陆和岛屿 大陆 分形 高地 内海 岛板 湖泊 盘古大陆 原始世界 七海 随机 小型大陆 "
         "破碎分形 泰拉 倾斜轴 湿地 终极盘古 富饶高地 环绕倾斜轴 DW群岛 DW大陆 DW分形 "
         "DW混合群岛 DW混合陆地 DW盘古 DW小型大陆 完美世界6").split()
TITLES = dict(zip(MAPS,NAMES,strict=True))
TITLES.update(Mirror="镜像",Europe_XP2="欧洲",TSLEuropeStandard_XP2="欧洲 · 真实位置",
              EarthStandard_XP2="地球",TSLEarthStandard_XP2="地球 · 真实位置",WorldMapHuge_XP2="巨大地球",
              TSLWorldMapHuge_XP2="巨大地球 · 真实位置",MediterraneanLarge_XP2="大地中海",
              TSLMediterraneanLarge_XP2="大地中海 · 真实位置",EastAsiaStandard_XP2="东亚",
              TSLEastAsiaStandard_XP2="东亚 · 真实位置")


def grid(file, row):
    raw = file.with_name(file.stem+"_s"+str(row["seed"])+".txt")
    if row["status"] == "error":
        return None
    data = dict(l.split("=",1) for l in raw.read_text("utf8").splitlines())
    w,h = int(data["W"]),int(data["H"])
    fields = [list(map(int,data[k].split(","))) for k in ["TERRAIN","FEATURE","RESOURCE","RIVER","START"]]
    assert all(len(f)==w*h for f in fields)
    assert all(fields[4].count(i)==1 for i in range(1,9))
    assert all(fields[4][i]==s+1 for s,i in enumerate(row["starts"]))
    # Add 1 to feature and resource so empty is zero.
    cells=[(t,f+1,r+1,river) for t,f,r,river in zip(*fields[:4])]
    encoded=base64.b64encode(bytes(i for c in cells for i in c)).decode()
    return dict(w=w,h=h,grid=encoded,starts=row["starts"],minors=row["minors"],
                land=sum(t<15 for t,*_ in cells),res=sum(r>0 for _,_,r,_ in cells)),cells


def collect(folders):
    inputs={}
    for folder in folders:
        for f in sorted(folder.glob("*-*.json")):
            if f.name.endswith(".engine.json"):
                continue
            r=json.loads(f.read_bytes())
            key=r["name"],r["seed"]
            inputs.setdefault(key,{})[r["version"]]=f,r
    pairs=[]
    for (name,seed),versions in sorted(inputs.items(),key=lambda i:(list(TITLES).index(i[0][0]),i[0][1])):
        if set(versions)!={"old","new"}:
            raise ValueError(f"Unpaired case {name} {seed}")
        (fo,o),(fn,n)=versions["old"],versions["new"]
        assert o.get("lineup")==n.get("lineup") and o.get("options")==n.get("options")
        assert o.get("leaders")==n.get("leaders")
        assert o.get("source")==n.get("source")
        if o.get("unmapped") or n.get("unmapped"):
            raise ValueError(f"Unmapped fixed-grid data in {name} {seed}")
        if any(r.get("status")=="failed" and not r.get("players") for r in (o,n)):
            raise ValueError(f"Missing failure details for {name} {seed}")
        before,after=grid(fo,o),grid(fn,n)
        group="常规地图" if name in MAPS[:17] else "CCB 新增" if name in MAPS[17:20] else (
            "附带脚本" if name in MAPS[20:] else "原版镜像" if name=="Mirror" else "固定地图")
        case=dict(name=name,seed=seed,title=TITLES[name],group=group,
                  old=o["status"],new=n["status"],a=before[0] if before else None,b=after[0] if after else None,
                  changes=n.get("changes"),fallback=n.get("fallback",False),
                  leaders=n.get("leaders") if n.get("tsl") else None)
        for label,r in [("old",o),("new",n)]:
            if r["status"]=="error":
                case[label+"Error"]="重复搬迁达 2000 次，已停止" if "relocation limit" in r["error"] else r["error"][:96]
        if before and after:
            x,y=before[1],after[1]
            case.update(diff=sum(a!=b for a,b in zip(x,y,strict=True)),
                        water=sum((a[0]<15)!=(b[0]<15) for a,b in zip(x,y)),
                        terrain=sum(a[0]!=b[0] for a,b in zip(x,y)),
                        moved=sum(i!=j for i,j in zip(o["starts"],n["starts"])))
        if n.get("players"):
            assert len(n["players"])==8
            ps=sorted(n["players"],key=lambda p:p["slot"])
            case["audit"]=[dict(cost=p["edits"],unmet=p["unmet"],
                            zones=[[round(z[k],3) for k in ("before_food","before_prod","food","prod")] for z in p["zones"]])
                           for p in ps]
            for pre in ["before_",""]:
                case[pre+"below"]=sum(z[pre+"below"] for p in ps for z in p["zones"])
            trace=fn.with_suffix(".log").read_text("utf8")
            case["search"]="[CCB_RULES] placement_search" in trace
            counts={}
            for line in trace.splitlines():
                if line.startswith("[CCB_CANDIDATES]"):
                    _,leader,count,*_=line.split()
                    counts[leader]=int(count)
            case["empty"]=[i+1 for i,p in enumerate(ps) if counts.get(p["leader"])==0]
            if n['status'] in ['target','within_tolerance']:
                assert case["below"]==0 and not any(p['unmet'] for p in ps)
        pairs.append(case)
    return pairs


def export(pairs,out):
    out.mkdir(parents=True,exist_ok=True)
    template=Path(__file__).with_name("ccb_atlas.html").read_text("utf8")
    payload=json.dumps(pairs,separators=(",",":"),ensure_ascii=False).replace("</","<\\/")
    (out/"八人地图对照.html").write_text(template.replace("/* GRID_DATA */[]",payload),"utf8")
    with (out/"逐图对照.csv").open("w",encoding="utf-8-sig",newline="") as f:
        w=csv.writer(f)
        w.writerow("组别 地图 脚本 种子 旧版 新版 旧陆格 新陆格 水陆互换 地形不同 四层差异 出生点移动人数 补偿操作 新版补前低于下限 新版补后低于下限 备用选址 旧版异常 新版异常".split())
        for p in pairs:
            w.writerow([p[k] for k in ["group","title","name","seed","old","new"]]+
                       [(p[k] or {}).get("land") for k in ("a","b")]+
                       [p.get(k) for k in ["water","terrain","diff","moved","changes","before_below","below","search","oldError","newError"]])


if __name__=="__main__":
    parser=argparse.ArgumentParser()
    parser.add_argument("folders",type=Path,nargs="+")
    parser.add_argument("--out",type=Path,required=True)
    a=parser.parse_args()
    export(collect(a.folders),a.out)
