"""Prepare an isolated Civ6LowLoad D test. Uses the real shared XP2 fixture;
executes compensation independently in each Gameplay context before founding.
No BBM placement, lobby or UI reload is emulated by this harness.
"""
import argparse
import json
from pathlib import Path
import sqlite3

ROOT = Path(__file__).resolve().parent.parent
UTILITY = ROOT/"Data/BBS Maps/Utility"
SUBJECTS = ["LEADER_AMBIORIX","LEADER_TRAJAN","LEADER_ABRAHAM_LINCOLN","LEADER_MONTEZUMA",
            "LEADER_SALADIN","LEADER_SALADIN_ALT"]


def fixture(pack):
    with sqlite3.connect(":memory:") as db:
        db.row_factory = sqlite3.Row
        for path in (ROOT/"Gameplay/CCB_StartProfiles.sql",pack/"Profiles.sql"):
            db.executescript(path.read_text("utf-8-sig"))
        def lua_rows(table,order):
            rows = []
            for row in db.execute(f"SELECT * FROM {table} ORDER BY Scope, Subject{order}"):
                if row["Subject"] not in SUBJECTS:
                    continue
                fields = [k+"="+json.dumps(v) for k,v in dict(row).items() if v is not None]
                rows.append("{"+",".join(fields)+"}")
            return "{"+",\n".join(rows)+"}"
        return """local profiles=%s
local conditions=%s
local DB={Query=function(q)
 if string.find(q,'FROM CCB_StartProfiles',1,true) then return profiles end
 assert(string.find(q,'FROM CCB_StartConditions',1,true))
 return conditions
end}
""" % (lua_rows("CCB_StartProfiles",""),lua_rows("CCB_StartConditions",", RuleID"))


def build(out,pack,seats,turns,host):
    folder=out/"CCBRegional"
    folder.mkdir(parents=True, exist_ok=False)
    (folder/"CCBD.modinfo").write_text("""<Mod id="34f965c0-adb1-46a7-81d9-905ce56028ae" version="1">
<Properties><Name>CCB isolated compensation regression</Name></Properties>
<InGameActions><AddGameplayScripts id="DRegion"><File>probe.lua</File></AddGameplayScripts></InGameActions>
</Mod>""","utf8")
    source = fixture(pack)+"""
local CCB_StartRules,CCB_SlotOrder,CCB_RegionalCompensation
local GameConfiguration,MapConfiguration=nil,nil
local g_YIELD_FOOD,g_YIELD_PRODUCTION=0,1
local include=function(k) assert(k=="CCB_StartRules" or k=="CCB_SlotOrder") end
"""
    for path in [UTILITY/"CCB_StartRules.lua",ROOT/"UI/CCB_SlotOrder.lua",UTILITY/"CCB_RegionalCompensation.lua"]:
        source+="\ndo\n"+path.read_text("utf-8-sig")+"\nend\n"
    source+="""
local names={%s}
local function apply()
 assert(not Game:GetProperty("D_CCB"),"already applied")
 local R=CCB_StartRules
 R.Load()
 local ids=PlayerManager.GetAliveMajorIDs()
 assert(#ids==%d)
 local civs={}
 for _,id in ipairs(ids) do
  local p=Players[id]:GetStartingPlot()
  local name=names[id+1]
  local profile=assert(R.Profile(name))
  assert(#profile.conditions==0 and p)
  civs[#civs+1]={CCBPlayerID=id,CivilizationLeader=name,CivilizationName="D_FIXTURE",StartingHex={Plot=p}}
 end
 R.SlotOrder=CCB_SlotOrder.Build(ids,%d)
 local empty={GetHexInMap=function() return nil end}
 local ctx=CCB_RegionalCompensation.Run(empty,civs)
 assert(#ctx.players==#ids and #ctx.changes>0)
 local parts={ctx.status,#ctx.changes}
 for _,p in ipairs(ctx.players) do
  parts[#parts+1]=p.id..":"..p.edits..":"..table.concat(p.unmet,",")
 end
 local a,b=1,0
 for _,e in ipairs(ctx.changes) do
  for _,v in ipairs({e.player,e.plot,e.cost,e.before.terrain,e.before.feature,e.before.resource,
                      e.after.terrain,e.after.feature,e.after.resource,e.after.quantity}) do
   a=(a*131+v+1)%%2147483647
  end
  if e.binding then b=b+1 end
 end
 parts[#parts+1]=b
 parts[#parts+1]=a
 local result=table.concat(parts,"|")
 Game:SetProperty("D_CCB",result)
end
GameEvents.DCCBApply.Add(apply)
""" % (",".join(map(json.dumps,SUBJECTS)),seats,host)
    (folder/"probe.lua").write_text(source,"utf8")
    steps=[dict(name="apply",code='GameEvents.DCCBApply.Call();return assert(Game:GetProperty("D_CCB"))')]
    for i in range(seats):
        steps.append(dict(name="found-"+str(i),actor=i,code="return Test.CreateCity()",expected="true"))
    for n in range(turns+1):
        steps.append(dict(name="check-"+str(n),after=n,code=f"""
for i=0,{seats-1} do assert(Players[i]:GetCities():GetCapitalCity()) end
return assert(Game:GetProperty("D_CCB"))"""))
    (out/"dprobe.json").write_text(json.dumps(steps),"utf8")


if __name__=="__main__":
    p=argparse.ArgumentParser()
    p.add_argument("--pack",type=Path,required=True)
    p.add_argument("--out",type=Path,required=True)
    p.add_argument("--seats",type=int,choices=[4,5,6],required=True)
    p.add_argument("--host",type=int,default=0)
    p.add_argument("--turns",type=int,default=12)
    a=p.parse_args()
    if not 0<=a.host<a.seats:
        p.error("host outside roster")
    build(a.out,a.pack,a.seats,a.turns,a.host)
