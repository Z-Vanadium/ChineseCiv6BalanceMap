"""Verify a set of simulated CCB runs against the current pack and write a per-zone audit."""
import argparse
from collections import Counter
import csv
import hashlib
import json
from pathlib import Path
import sqlite3

ROOT=Path(__file__).resolve().parents[1]
def digest(p):
    return hashlib.sha256(p.read_bytes()).hexdigest()

def collect(pack, roots):
    schema=ROOT/'Gameplay/CCB_StartProfiles.sql'
    con=sqlite3.connect(":memory:")
    con.executescript(schema.read_text("utf-8-sig")+(pack/"Profiles.sql").read_text("utf-8-sig"))
    expected=dict(con.execute("""SELECT Subject,count(RuleID) FROM CCB_StartProfiles
        LEFT JOIN CCB_StartConditions USING (Scope,Subject) GROUP BY Subject"""))
    seen=set()
    details=[]
    counts=Counter()
    for root in roots:
        report=json.loads((root/"summary.json").read_text("utf8"))
        inputs=report["sha256"]
        for p in (schema, pack/'Profiles.sql',ROOT/'tools/ccb_preview_probe.lua',
                  *(ROOT/'Data/BBS Maps/Utility'/k for k in inputs if k.startswith(('BBM_','CCB_')) and k.endswith('.lua'))):
            if digest(p)!=inputs[p.name]:
                raise ValueError(f"{root} stale source {p}")
        for c in report["cases"]:
            counts[c["status"]]+=1
            if c["status"] not in ("target","within_tolerance","failed"):
                raise ValueError(c.get("error","missing output"))
            if len(c["players"])!=8:
                raise ValueError("missing slot")
            lines=(root/(c['tag']+'.log')).read_text('utf8').splitlines()
            conditions=[l.split('\t')[1:] for l in lines if l.startswith('[CCB_RULES] condition\t')]
            for player in c["players"]:
                slot=player["slot"]
                key=player["leader"]
                rules=[row for row in conditions if row[0]==str(slot)]
                if player["profile"]=="configured":
                    if expected[key]!=len(rules)+len(player["resources"]):
                        raise ValueError("missing conditions "+key)
                    declared=con.execute("""SELECT RuleType,Target,Radius,Minimum,Core
                        FROM CCB_StartConditions WHERE Subject=? ORDER BY RuleID""",(key,)).fetchall()
                    terrain=[[kind,target or "-",str(radius),str(n),"T1" if core else "T2"]
                             for kind,target,radius,n,core in declared if kind!="RESOURCE"]
                    if [row[1:6] for row in rules]!=terrain:
                        raise ValueError("unexpected terrain rules "+key)
                    res=[r[1:] for r in declared if r[0]=="RESOURCE"]
                    for (target,radius,n,core),actual in zip(res,player["resources"],strict=True):
                        value=int(actual[3])
                        if actual[:2]!=[target,str(radius)] or value not in ({n} if core else {n,0}):
                            raise ValueError("unexpected resource rule "+key)
                        if int(actual[2])<value and c["status"]!="failed":
                            raise ValueError("insufficient resources "+key)
                    seen.add(key)
                elif key in expected:
                    raise ValueError("legacy bleed "+key)
                if c["status"]!="failed" and any(row[-1]!="true" or (row[-3]=='T1' and row[-2]!='true') for row in rules):
                    raise ValueError("invalid terrain result")
                loosened=[r[2] if r[2]!='-' else r[1] for r in rules if r[-2:] == ['false','true']]
                loosened.extend(r[0] for r in player["resources"] if r[3]=='0')
                if len(player["zones"])!=2 or player["edits"]>player["budget"]:
                    raise ValueError("missing zone or budget exceeded")
                for z,m in enumerate(player["zones"],1):
                    def passes(prefix):
                        return m[prefix+'tiles']>0 and all(m[prefix+k]+1e-7>=m["floor_"+k] for k in ("food","prod"))
                    if c["status"]!="failed" and not passes(''):raise ValueError("below floor")
                    details.append(dict(batch=root.name,script=c['map'],seed=c['seed'],richness=c['richness'],
                        outcome=c['status'],fallback=c['fallback'],contacts=c['climate_contacts'],
                        slot=slot,leader=key,configured=key in expected,start=','.join(map(str,player['start'])),
                        zone=z,edits=player['edits'],budget=player['budget'],relaxation=player["relaxation"],
                        relaxed=','.join(loosened),unmet=player["unmet"],before_pass=passes('before_'),
                        after_pass=passes(''),**m))
    return counts,sorted(set(expected)-seen),details

if __name__=="__main__":
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument("--pack",required=True,type=Path)
    p.add_argument("--out",required=True,type=Path)
    p.add_argument("runs",nargs="+",type=Path)
    a=p.parse_args()
    counts,missing,rows=collect(a.pack,a.runs)
    with a.out.open("w",encoding="utf-8-sig",newline="") as f:
        writer=csv.DictWriter(f,list(rows[0]))
        writer.writeheader()
        writer.writerows(rows)
    print(counts, "missing",missing)
    for kind in ["all","LEADER_MANSA_MUSA","LEADER_MER_MANNERHEIM"]:
        for zone in (1,2):
            z=[r for r in rows if r['zone']==zone and kind in ("all",r["leader"])]
            print(kind,zone,len(z),sum(not r['before_pass'] for r in z),sum(not r['after_pass'] for r in z),
                  "relaxed",sum(bool(r["relaxed"]) for r in z),"fallback",sum(r["fallback"] for r in z))
    if counts["failed"] or missing:raise SystemExit(1)
