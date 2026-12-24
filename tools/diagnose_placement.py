"""Run a separate preview with a distance diagnostic for mandatory coastal pairs.

Use ccb_preview_batch arguments. Reports the best pair in the BBM candidate
sets. A possible pair is not proof that the other constraints can be met.
"""
import hashlib
import json
from pathlib import Path
import sys

import ccb_preview_batch as preview

EXTRA = """
local cached = {}
local calculate = CivilizationAssignSpawn.CalculateTotalScores
function CivilizationAssignSpawn:CalculateTotalScores(hexMap)
    local result=calculate(self,hexMap)
    local profile=CCB_StartRules.Profile(self.CivilizationLeader,self.CivilizationName)
    local required=false
    for _,rule in ipairs(profile and profile.conditions or {}) do
        if rule.kind=="COAST" and rule.core and rule.radius==0 then required=true end
    end
    if required then
        local pass=CCB_StartRules.tryDry and 'last' or tostring(self.CCBRelaxation or 0)
        local tiles={}
        for _,group in ipairs(self.CentroidsScore or {}) do
            for _,hex in ipairs(group.ValidTiles or {}) do tiles[#tiles+1]=hex.Plot end
        end
        local id=self.CivilizationLeader
        for _,other in ipairs(cached) do
            if other.id~=id and other.pass==pass then
                local maxDist=-1
                for _,a in ipairs(other.tiles) do
                    for _,b in ipairs(tiles) do
                        local d=Map.GetPlotDistance(a:GetX(),a:GetY(),b:GetX(),b:GetY())
                        maxDist=math.max(maxDist,d)
                    end
                end
                print("[CCB_COAST_PAIR]",pass,other.id,id,#other.tiles,#tiles,maxDist,
                      hexMap.minimumDistanceMajorToMajorCivs)
            end
        end
        cached[#cached+1]={id=id,pass=pass,tiles=tiles}
    end
    return result
end
"""

def main():
    original = preview.setup_probe
    preview.setup_probe = lambda: original() + "\n" + EXTRA
    try:
        result = preview.main()
    finally:
        preview.setup_probe = original
    return result

def summarize(out):
    summary = json.loads((out/"summary.json").read_text("utf8"))
    rows = []
    for case in summary["cases"]:
        path = out/(case["tag"]+".log")
        if not path.is_file():
            continue
        for line in path.read_text("utf8").splitlines():
            if line.startswith("[CCB_COAST_PAIR]\t"):
                _,stage,a,b,na,nb,best,required=line.split("\t")
                rows.append(dict(case=case["tag"],stage=stage,leaders=[a,b],counts=[int(na),int(nb)],
                                 max_distance=int(float(best)),spacing=int(required),
                                 impossible=float(best)<int(required)))
    evidence = dict(source=hashlib.sha256(Path(__file__).read_bytes()).hexdigest(),pairs=rows)
    (out/"distances.json").write_text(json.dumps(evidence,indent=2),"utf8")

if __name__=="__main__":
    if "--out" not in sys.argv:
        raise SystemExit("specify --out for a separate diagnostic run")
    rc = main()
    summarize(Path(sys.argv[sys.argv.index("--out")+1]))
    sys.exit(rc)
