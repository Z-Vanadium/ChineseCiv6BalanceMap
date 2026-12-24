"""Build an external pack from the reviewed QF layout. Keep source and output outside the map."""
import argparse
from collections import Counter
import json
from pathlib import Path
import re
import sqlite3
from ccb_intake import xlsx, data, insert

SCHEMA = Path(__file__).resolve().parents[1]/"Gameplay/CCB_StartProfiles.sql"
GUID = "a3ad9745-1868-450b-aafa-534a5b98c4f9"
SEA = "SEA:RESOURCE_WHALES|RESOURCE_PEARLS|RESOURCE_TURTLES|RESOURCE_AMBER|RESOURCE_P0K_PENGUINS"
NAMES = {}
for prefix, pairs in [
    ("RESOURCE", "牛 CATTLE 马 HORSES 羊 SHEEP 鹿 DEER 玉米 MAIZE 水稻 RICE 小麦 WHEAT 石头 STONE 煤 COAL 铁 IRON 铜 COPPER 钻石 DIAMONDS 石膏 GYPSUM 玉 JADE 大理石 MARBLE 水银 MERCURY 盐 SALT 银 SILVER 香蕉 BANANAS 柑橘 CITRUS 可可 COCOA 咖啡 COFFEE 棉花 COTTON 染料 DYES 熏香 INCENSE 橄榄 OLIVES 丝绸 SILK 香料 SPICES 糖 SUGAR 茶叶 TEA 烟草 TOBACCO 葡萄酒 WINE 鱼 FISH 螃蟹 CRABS 铝 ALUMINUM 硝石 NITER 铀 URANIUM"),
    ("FEATURE", "树林 FOREST 雨林 JUNGLE 沼泽 MARSH 沙漠泛滥平原 FLOODPLAINS 草原泛滥平原 FLOODPLAINS_GRASSLAND 平原泛滥平原 FLOODPLAINS_PLAINS 地热裂缝 GEOTHERMAL_FISSURE"),
    ("TERRAIN", "草原 GRASS 平原 PLAINS 草原丘陵 GRASS_HILLS 平原丘陵 PLAINS_HILLS 草原山脉 GRASS_MOUNTAIN 平原山脉 PLAINS_MOUNTAIN 冻土 TUNDRA 冻土丘陵 TUNDRA_HILLS 沙漠 DESERT 沙漠丘陵 DESERT_HILLS")
]:
    parts = pairs.split()
    NAMES.update({k:prefix+"_"+v for k,v in zip(parts[::2],parts[1::2],strict=True)})
NAMES.update(海洋="SEA", 山脉="MOUNTAIN")
SPECIAL = {
    "沿海免补河":[("SPECIAL","SALTY",0,1)],
    "深冻土":[("SPECIAL","DEEP_TUNDRA",3,1)],
    "远海内陆":[("SPECIAL","INLAND",3,1)],
    "首都必定出生在丘陵单元格":[("ANY","HILLS",0,1)],
    "出产点三环内至少有一个海洋奢侈资源":[("RESOURCE",SEA,3,1)],
    "四环步行可达异大陆":[("CONTINENT_SPLIT","",4,1)],
    "必定绑山":[("AVOID","MOUNTAIN",1,1),("ANY","MOUNTAIN",3,2)],
    "偏高纬度出生，但离冻土至少有6格距离":[("SPECIAL","TUNDRA_EDGE",6,1)],
    "首都1环和2环的沿海单元格，至少有一个无资源和树林的单元格":[("SPECIAL","HOLY_COAST",2,1)],
    "树林、雨林密集，但首都一环至少有一个无资源、无树木的单元格":[("SPECIAL","WOODS",3,125),("SPECIAL","CLEAR",1,1)]
}
def rules(r):
    for col in "DEFG":
        for n, raw in enumerate(r.get(col,"").splitlines(),1):
            line = raw.strip()
            if line in ("","—","-"):
                continue
            if col=="G":
                for j,spec in enumerate(SPECIAL[line]):
                    yield f"{col}{n}_{j}",1,*spec
                continue
            m = re.fullmatch(r"T([123])\s*(.+)",line)
            if not m:
                raise ValueError(line)
            tier, names = int(m[1]),m[2]
            if tier==3:
                if names!="草原山脉、平原山脉" or r.get("G")!="必定绑山":
                    raise ValueError(line)
                # This row has an explicit hard mountain count. Preserve the old types as preference.
                tier=2
            key=f"{col}{n}"
            if names in ("河流","海岸") and col=="D":
                yield key,tier,("RIVER" if names=="河流" else "COAST"),"",0,1
                continue
            items=[NAMES[x.strip()] for x in names.split("、")]
            if any(x.startswith("RESOURCE_")!=(col=="E") for x in items) or len(set(items))!=len(items):
                raise ValueError(line)
            yield key,tier,dict(D="ANY",E="RESOURCE",F="AVOID")[col],"|".join(items),3,1

def build(source, roster, gameplay, out):
    pairs = json.loads(roster.read_text("utf-8-sig"))["pairs"]
    rows=list(data(xlsx(source),"领袖设计"))
    if len(rows)!=97 or len({r["K"] for _,r in rows})!=97 or sorted([r["L"],r["K"]] for _,r in rows)!=sorted(pairs):
        raise ValueError("roster mismatch")
    db=sqlite3.connect(gameplay.resolve().as_uri()+"?mode=ro",uri=True)
    known=set()
    for table,key in (("Features","Feature"),("Resources","Resource"),("Terrains","Terrain"),("Leaders","Leader")):
        known.update(x[0] for x in db.execute(f"SELECT {key}Type FROM {table}"))
    sql=["-- External leader profiles. Load after the map schema."]
    overview=["# 领袖绑定逐行核对","","| 行 | 文明 | 领袖 | 类型 | 选址 | 资源 | 避开 | 特殊 | 玩法库 |","|---|---|---|---|---|---|---|---|---|"]
    totals=Counter()
    for i,r in rows:
        leader=r["K"]
        sql.append(insert("CCB_StartProfiles","Scope,Subject,ReplaceTerrain",("LEADER",leader,1)))
        spec=list(rules(r))
        shape=("A" if any(x[2]!="RESOURCE" for x in spec) else "")+("B" if any(x[2]=="RESOURCE" for x in spec) else "") or "无绑定"
        totals[shape]+=1
        status="在库" if leader in known else "缺少对应领袖"
        if leader not in known: print("missing from gameplay",leader)
        overview.append("|"+"|".join([str(i),r["B"],r["C"],shape,*[r.get(k,"—").replace("\n","<br>") for k in "DEFG"],status])+"|")
        for key,tier,kind,target,radius,minimum in spec:
            for item in target.removeprefix("SEA:").split("|"):
                if item.startswith(("TERRAIN_","RESOURCE_","FEATURE_")) and item not in known:
                    raise ValueError((i,item))
            relax=(None,None,None) if tier==1 else (1,radius,0)
            sql.append(insert("CCB_StartConditions","Scope,Subject,RuleID,RuleType,Target,Radius,Minimum,Core,RelaxAt,RelaxRadius,RelaxMinimum",
                ("LEADER",leader,key,kind,target,radius,minimum,int(tier==1),*relax)))
    text="\n".join(sql)+"\n"
    con=sqlite3.connect(":memory:")
    con.executescript("PRAGMA foreign_keys=ON;\n"+SCHEMA.read_text("utf-8-sig")+"\n"+text)
    print(totals,con.execute("select Core,count(*) from CCB_StartConditions group by Core").fetchall())
    out.mkdir(parents=True,exist_ok=True)
    (out/"Schema.sql").write_bytes(SCHEMA.read_bytes())
    (out/"Profiles.sql").write_text(text,"utf8")
    (out.parent/(out.name+"_逐行核对.md")).write_text("\n".join(overview)+"\n","utf8")
    (out/(out.name+".modinfo")).write_text(f'''<?xml version="1.0" encoding="utf-8"?>
<Mod id="{GUID}" version="1">
  <Properties><Name>CCB Leader Bindings</Name><Description>External start profiles for CCB Maps</Description><Authors>@Bilibili我叫煎包</Authors></Properties>
  <InGameActions><UpdateDatabase id="CCB_LeaderBindings"><Properties><LoadOrder>20000001</LoadOrder></Properties><File>Schema.sql</File><File>Profiles.sql</File></UpdateDatabase></InGameActions>
  <Files><File>Schema.sql</File><File>Profiles.sql</File></Files>
</Mod>
''',"utf8")

if __name__=="__main__":
    parser=argparse.ArgumentParser(description=__doc__)
    for key in ("source","roster","gameplay","out"):
        parser.add_argument(key,type=Path)
    build(**vars(parser.parse_args()))
