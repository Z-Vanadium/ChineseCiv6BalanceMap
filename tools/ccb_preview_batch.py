"""Serial Lua map regression with the local Civ6MapPreview simulator (no client).

From the map project in PowerShell:
& ../../A-C6-Mod/Civ6MapPreview/.venv/Scripts/python.exe -B tools/ccb_preview_batch.py --seeds 1405 1410
Four fixture leaders plus four simulated generic slots, XP2, 84x54.
Not native generation, LAN evidence, or an exact reproduction of game seeds.
Exit 0 = all maps pass, 1 = simulation timeout/error, 2 = invalid input,
3 = generation completed but at least one rule failed. See summary.json.
"""

import argparse
import hashlib
import itertools
import json
import math
from pathlib import Path
import sqlite3
import sys
import time
import uuid

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent
PREVIEW = ROOT.parents[1] / "A-C6-Mod/Civ6MapPreview"
MAPS = ROOT / "Data/BBS Maps"
FILES = ("Pangaea.lua", "Continents.lua", "Archipelago_XP2.lua", "Highlands_XP2.lua",
         "Seven_Seas.lua", "Continents_Islands.lua", "Island_Plates.lua", "Lakes.lua")
PROFILE = HERE / "lan_fixture/Profiles.sql"
SCHEMA = ROOT / "Gameplay/CCB_StartProfiles.sql"
PROBE = HERE / "ccb_preview_probe.lua"


def digest(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


EXTERNAL = None
LINEUP = []
EXTRA = [
    ("LEADER_MENELIK","CIVILIZATION_ETHIOPIA"),
    ("LEADER_HOJO","CIVILIZATION_JAPAN"),
    ("LEADER_HARALD_ALT","CIVILIZATION_NORWAY"),
    ("LEADER_ABRAHAM_LINCOLN","CIVILIZATION_AMERICA")
]

def setup_probe():
    # Only the trusted checked-in fixture. This is not a user SQL importer.
    db = sqlite3.connect(":memory:")
    db.row_factory = sqlite3.Row
    try:
        db.execute("PRAGMA foreign_keys = ON")
        for path in (SCHEMA, PROFILE):
            db.executescript(path.read_text("utf-8-sig"))
        tables = []
        for table, keys in (("CCB_StartProfiles", "Scope, Subject"),
                            ("CCB_StartConditions", "Scope, Subject, RuleID")):
            rows = []
            for row in db.execute(f"SELECT * FROM {table} ORDER BY {keys}"):
                values = [f"{k}={json.dumps(v, ensure_ascii=False)}"
                          for k, v in dict(row).items() if v is not None]
                rows.append("{" + ",".join(values) + "}")
            tables.append(f"SIM.gameData.{table}=" + "{" + ",\n".join(rows) + "}")
        source=PROBE.read_text("utf-8")
        if LINEUP:
            rows=", ".join("{"+json.dumps(k)+","+json.dumps(v)+"}" for k,v in LINEUP)
            source=source.replace("for i, entry in ipairs(roster) do",
                "roster={"+rows+"}\nfor i, entry in ipairs(roster) do")
        return "\n".join(tables) + "\n" + source
    finally:
        db.close()


def run_case(engine, out, probe, script, seed, richness, budget, hashes):
    tag = out / f"{Path(script).stem}-{seed}-r{richness}"
    log = tag.with_suffix(".log")
    case = dict(map=script, seed=seed, richness=richness, tag=tag.name)
    started = time.monotonic()
    try:
        entry = MAPS / script.lower()
        result = engine.run_one(str(ROOT), map_file=entry.name, size="84x54",
                                seed=seed, tag=str(tag), ruleset="xp2", quiet=True,
                                opts={"MAP_SCRIPT": script, "resources": richness},
                                printfile=str(log), probe_pre=probe, budget=budget)
        tag.with_suffix(".engine.json").write_text(json.dumps(result, indent=2, ensure_ascii=False), "utf-8")
        if not result["ok"] and "SLOW: " in result["err"]:
            raise TimeoutError(result["err"])
        if not result["ok"] or result["partial"] or not result["terrain_written"]:
            raise ValueError(f"generation incomplete: {result['err']}")
        if result["ruleset"] != "xp2" or Path(result["script"]).resolve() != entry.resolve():
            raise ValueError("unexpected map entry")
        sources = {Path(k).resolve(): v["sha256"] for k, v in result["source_files"].items()}
        for path in (entry, *(MAPS/"Utility"/f for f in hashes
                               if f.endswith(".lua") and f.startswith(("BBM_", "CCB_")))):
            if sources.get(path.resolve()) != hashes[path.name] or digest(path) != hashes[path.name]:
                raise ValueError(f"unexpected source for {path.name}")
        case.update(land_pct=result["land_pct"], starts=result["starts"], gaps=result["gaps"])
        case.update(audit(log.read_text("utf-8").splitlines(), richness))
    except TimeoutError as exc:
        case.update(status="execution_timeout", error=str(exc))
    except Exception as exc:
        case.update(status="execution_error", error=str(exc))
    case["seconds"] = round(time.monotonic()-started, 3)
    return case


def audit(lines, richness):
    """Reject stale/partial evidence independently of preview's generation flag."""
    def records(marker):
        return [line.split("\t")[1:] for line in lines if line.split("\t", 1)[0] == marker]

    def rules(kind):
        return records("[CCB_RULES] " + kind)

    def fields(items):
        return dict(zip(items[::2], items[1::2], strict=True))

    if records("[CCB_PREVIEW]") != [["8", "0", "1"]]:
        raise ValueError("simulator did not install the eight-player probe or yield enum")
    final, = rules("final")
    meta = fields(final[1:])
    status = meta["status"]
    passed = status in ("target", "within_tolerance")
    edits = rules("edit")
    if (status not in {"target", "within_tolerance", "failed"} or
            final[0] != str(passed).lower() or int(meta["changes"]) != len(edits) or
            int(meta["richness"]) != richness):
        raise ValueError(f"inconsistent final audit {final}")
    expected = [
        ("LEADER_MANSA_MUSA", 1, "TERRAIN_DESERT", None),
        ("LEADER_MER_MANNERHEIM", 1, "TERRAIN_TUNDRA", "RESOURCE_DEER"),
        ("LEADER_AMBIORIX", 0, None, "RESOURCE_STONE"),
        ("LEADER_TRAJAN", 0, None, None),
    ]
    players = []
    slots = rules("slot")
    if passed and ([row[0] for row in slots] != list(map(str, range(8))) or
                   len(records("[CCB_PROFILE]")) != 8 or len(rules("audit")) != 16 or
                   (not EXTERNAL and len(rules("binding")) != 2) or rules("placement_error") or rules("missing_start")):
        raise ValueError("missing or reordered player results")
    for who in slots:
        slot, leader, civ, start, x, y, *rest = who
        data = fields(rest)
        prof, = [row for row in records("[CCB_PROFILE]") if row[0] == slot]
        resources = [row[1:] for row in rules("binding") if row[0] == slot]
        spent = sum(int(e[2]) for e in edits if e[0] == slot)
        if (start != "start" or spent != int(data["edits"]) or spent > int(data["budget"]) or
                int(data["additional_used"]) != max(0, spent - int(data["base"]))):
            raise ValueError(f"invalid slot {who}")
        if EXTERNAL and int(slot)<len(EXTERNAL):
            from ccb_seed_report import check_profile
            if list(EXTERNAL)[int(slot)]!=leader or (LINEUP and LINEUP[int(slot)][1]!=civ):
                raise ValueError("wrong leader or civilization")
            relaxed={row[2] for row in rules("resource_relaxation") if row[0]==slot}
            if not check_profile(prof,EXTERNAL[leader],resources,relaxed) and passed:
                raise ValueError("incorrect profile or resource results")
        elif int(slot) < len(expected):
            name, conditions, terrain, resource = expected[int(slot)]
            if leader != name or prof[1:5] != [name, "configured", str(conditions), str(int(bool(resource)))]:
                raise ValueError(f"wrong fixture {prof}")
            if resource:
                binding, = resources
                if binding[:2] != [resource, "3"] or binding[3] != "1" or (passed and int(binding[2]) < 1):
                    raise ValueError(f"wrong resource rule {resources}")
            elif resources:
                raise ValueError(f"unexpected binding {resources}")
            if passed and terrain and prof[5] not in (terrain, terrain + "_HILLS"):
                raise ValueError(f"wrong terrain {prof}")
        elif prof[1:5] != [f"LEADER_ALT_{slot}", "legacy", "0", "0"] or resources:
            raise ValueError(f"unexpected simulated control profile {prof}")
        if passed and (prof[6] != "true" or data["unmet"]):
            raise ValueError(f"unmet binding for {leader}")
        zones = []
        for zone in ("1", "2"):
            row, = [r for r in rules("audit") if r[:3] == [slot, "zone", zone]]
            values = {k: float(v) for k, v in fields(row[3:]).items()}
            if not all(map(math.isfinite, values.values())):
                raise ValueError("non-finite zone audit")
            for prefix in ("before_", ""):
                values[prefix + "below"] = values[prefix + "tiles"] <= 0 or any(
                    values[prefix + k] + 1e-6 < values["floor_" + k] for k in ("food", "prod"))
            if passed and values["below"]:
                raise ValueError("passing game below floor")
            if status == "target" and any(values[k] + 1e-6 < values["target_" + k] for k in ("food", "prod")):
                raise ValueError("target status below requested yield")
            zones.append(values)
        players.append(dict(slot=int(slot), leader=leader, civilization=civ, start=[int(x), int(y)],
                            profile=prof[2], terrain=prof[5], resources=resources, relaxation=data["relaxation"],
                            edits=int(data["edits"]), budget=int(data["budget"]),
                            extra=int(data["additional_used"]), unmet=data["unmet"], zones=zones))
    return dict(status=status, players=players, changes=len(edits), relaxations=rules("resource_relaxation")+rules("placement_relaxation"),
                topology_edits=sum(e[4] == "true" for e in edits),
                binding_edits=sum(e[3] == "true" for e in edits),
                climate_contacts=int(meta["climate_contacts"]), overlap=rules("overlap"),
                failed_attempts=sum(line.startswith("Failed try number ") for line in lines),
                fallback=any("fallback" in line or "Go to Firaxis" in line for line in lines),
                placement_error=rules("placement_error"), missing=rules("missing_start"))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--lineup",type=Path,help="JSON list of eight [leader,civilization] pairs")
    parser.add_argument("--eight",action="store_true",help="exercise four extra configured leaders")
    parser.add_argument("--pack",type=Path,help="trusted local external pack")
    parser.add_argument("--maps", nargs="+", choices=FILES, default=FILES[:3])
    parser.add_argument("--seeds", nargs="+", type=int, required=True)
    parser.add_argument("--richness", nargs="+", type=int, choices=[1, 2, 3], default=[2])
    parser.add_argument("--out", type=Path)
    parser.add_argument("--budget", type=int, default=90, help="seconds per simulated GenerateMap")
    args = parser.parse_args()
    if args.budget < 1 or args.budget > 600:
        parser.error("budget must be 1 to 600 seconds")
    if any(not -(2**31) <= s < 2**31 for s in args.seeds):
        parser.error("seed must fit a signed 32-bit integer")
    for dimension in (args.maps, args.seeds, args.richness):
        if len(dimension) != len(set(dimension)):
            parser.error("duplicate input")
    if not (PREVIEW / "loadtest.py").is_file():
        parser.error(f"requires {PREVIEW}")
    sys.path.insert(0, str(PREVIEW))
    import loadtest
    global PROFILE, EXTERNAL, LINEUP
    if args.lineup: args.eight=True
    if args.eight and not args.pack: parser.error("--eight requires --pack")
    if args.pack:
        PROFILE=args.pack/"Profiles.sql"
        from ccb_seed_report import expected_profiles
        line=[("LEADER_MANSA_MUSA","CIVILIZATION_MALI"),("LEADER_MER_MANNERHEIM","CIVILIZATION_MER_FINLAND"),
              ("LEADER_AMBIORIX","CIVILIZATION_GAUL"),("LEADER_TRAJAN","CIVILIZATION_ROME")]
        if args.eight:
            line.extend(EXTRA)
            if args.lineup:
                import re
                line=json.loads(args.lineup.read_text("utf-8-sig"))
                if len(line)!=8 or any(not re.fullmatch("LEADER_[A-Z0-9_]+",k) or
                    not re.fullmatch("CIVILIZATION_[A-Z0-9_]+",v) for k,v in line) or len(set(k for k,v in line))!=8:
                    parser.error("expected eight distinct leaders and their civilization IDs")
            LINEUP=line
        EXTERNAL=expected_profiles(PROFILE.read_bytes(),[name for name,_ in line])
    probe = setup_probe()
    out = (args.out or ROOT/"prototype-replay"/("qa-"+uuid.uuid4().hex[:12])).resolve()
    if out.exists():
        parser.error("output directory must be new")
    out.mkdir(parents=True, exist_ok=False)
    print(out, flush=True)
    inputs = [MAPS/"Utility"/f for f in ("BBM_AssignStartingPlots.lua", "BBM_MapUtils.lua",
                                       "BBM_CivilizationAssign.lua", "CCB_StartRules.lua",
                                       "CCB_RegionalCompensation.lua", "CCB_ClimateBuffer.lua")]
    inputs.extend(MAPS/s.lower() for s in args.maps)
    report = {"simulation": "Civ6MapPreview XP2; 4 QA leaders + 4 simulated players",
              "sha256": {p.name: digest(p) for p in (PROFILE, SCHEMA, PROBE, Path(__file__),
                                                    PREVIEW/"loadtest.py", PREVIEW/"sim/stubs_civ6.lua", *inputs)},
              "budget": args.budget, "cases": []}
    if EXTERNAL: report["simulation"]="Civ6MapPreview XP2; 4 external profiles + 4 simulated players"
    if args.eight:
        report["simulation"]="Civ6MapPreview XP2; eight external profiles"
        report["lineup"]=LINEUP
    for params in itertools.product(args.maps, args.seeds, args.richness):
        case = run_case(loadtest, out, probe, *params, budget=args.budget, hashes=report["sha256"])
        report["cases"].append(case)
        (out/"summary.json").write_text(json.dumps(report, indent=2, ensure_ascii=False), "utf-8")
        print(case["tag"], case["status"], case["seconds"], case.get("error", "")[:240], flush=True)
    states = {case["status"] for case in report["cases"]}
    if states.intersection({"execution_error", "execution_timeout"}):
        return 1
    return 0 if states <= {"target", "within_tolerance"} else 3


if __name__ == "__main__":
    sys.exit(main())
