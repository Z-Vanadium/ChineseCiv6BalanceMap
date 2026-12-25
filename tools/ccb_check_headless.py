"""Audit archived Civ6LowLoad D sessions for a 4/5/6-seat turn regression."""
import argparse
import json
from pathlib import Path
import sys


def verify(folder, turns):
    import d_report
    import d_realmap
    s = d_report.verify(folder)
    events = json.loads((folder / "observations.json").read_bytes())
    samples = [x for x in events if x["name"] == "world"]
    seats = s["players"]
    assert seats in (4, 5, 6)
    assert s["start"] == 1 and s["end"] == turns+1
    assert {x["turn"] for x in samples} == set(range(1, turns+2))
    assert all(len(x["values"]) == seats and len(set(x["values"])) == 1 for x in samples)
    assert s["state_detail"] and s["map"]["checked"] == 1144
    assert not s["difference_counts"] and s["status"] == "PASS"
    row = dict(run=folder.name, seats=seats, checks=len(samples), turns=[s["start"],s["end"]],
               plots=1144, difference_counts=s["difference_counts"])
    if s["mod"] == "34f965c0-adb1-46a7-81d9-905ce56028ae":
        i, = (i for i,x in enumerate(events) if x["name"] == "user-apply")
        assert events[i-1]["name"] == events[i+1]["name"] == "world"
        a,b = [d_realmap.tiles(d_report.fields(events[q]["values"][0])) for q in (i-1,i+1)]
        delta = sum(x!=y for x,y in zip(a,b,strict=True))
        res = events[i]["values"]
        assert delta and len(res)==seats and len(set(res))==1 and res[0].startswith("target|")
        checks = [x for x in events if x["name"].startswith("user-check-")]
        assert len(checks)==turns+1 and all(x["values"]==res for x in checks)
        order = [int(part.split(":")[0]) for part in res[0].split("|")[2:-2]]
        assert order == ([2,0,1,3,4] if seats==5 else list(range(seats)))
        row.update(actual_cells=delta, receipt=res[0], order=order)
    return row


if __name__ == "__main__":
    if not __debug__:
        raise SystemExit("Run without -O for validation")
    parser=argparse.ArgumentParser()
    parser.add_argument("runs", nargs="+", type=Path)
    parser.add_argument("--lowload", type=Path, required=True)
    parser.add_argument("--turns", type=int, default=12)
    parser.add_argument("--out", type=Path, required=True)
    args=parser.parse_args()
    sys.path.insert(0, str(args.lowload.resolve()))
    records=[verify(d.resolve(),args.turns) for d in args.runs]
    assert len(records)==6
    assert {(x["seats"], "actual_cells" in x) for x in records} == {
        (n, r) for n in (4,5,6) for r in (True,False)}
    args.out.write_text(json.dumps(records, ensure_ascii=False, indent=2), "utf8")
    print("PASS", sum(x["checks"] for x in records), "world comparisons")
