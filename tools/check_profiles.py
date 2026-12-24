"""Preflight literal INSERT data against the map's own schema. Python 3.10+."""
import argparse
from collections import defaultdict
from contextlib import closing
from dataclasses import dataclass, field
import json
from pathlib import Path
import re
import sqlite3
import sys

SCHEMA = Path(__file__).resolve().parents[1] / "Gameplay/CCB_StartProfiles.sql"
TABLES = ("CCB_StartProfiles", "CCB_StartConditions")
ID_COLUMNS = {
    "LEADER": ("Leaders", "LeaderType"),
    "CIVILIZATION": ("Civilizations", "CivilizationType"),
    "TERRAIN": ("Terrains", "TerrainType"),
    "FEATURE": ("Features", "FeatureType"),
    "RESOURCE": ("Resources", "ResourceType"),
}
NUMBERS = ("Radius", "Minimum", "Core", "RelaxAt", "RelaxRadius", "RelaxMinimum")

# Only literal rows reach the in-memory database. Never execute an external script.
STRING = r"'(?:[^']|'')*'"
COMMENTS = re.compile(rf"({STRING})|--[^\n]*|/\*.*?\*/", re.S)
HEADER = re.compile(
    r"INSERT\s+INTO\s+(\w+)\s*(?:\((\s*\w+(?:\s*,\s*\w+)*\s*)\)\s*)?VALUES\s*",
    re.I | re.ASCII,
)
VALUE = re.compile(rf"\s*({STRING}|-?\d+|NULL)\s*([,)])\s*", re.I | re.ASCII)


def load_rows(db, path):
    tables = {table.lower(): table for table in TABLES}
    columns = {t: {r[1].lower(): r[1] for r in db.execute(f"PRAGMA table_info({t})")} for t in TABLES}
    raw = Path(path).read_text("utf-8-sig")
    sql = COMMENTS.sub(lambda m: m[1] or (" " + "\n" * m[0].count("\n")), raw)
    pos = 0
    inserted = 0
    try:
        while pos < len(sql):
            pos = re.compile(r"\s*").match(sql, pos).end()
            if pos == len(sql):
                break
            m = HEADER.match(sql, pos)
            if not m or m[1].lower() not in tables:
                raise ValueError("仅接受向两张绑定表写入的 INSERT INTO ... VALUES 语句")
            table = tables[m[1].lower()]
            allowed = columns[table]
            keys = [s.strip().lower() for s in m[2].split(",")] if m[2] else list(allowed)
            if len(keys) != len(set(keys)) or set(keys) - allowed.keys():
                raise ValueError(f"{table} 有重复或未知字段 {keys}")
            names = ",".join(allowed[k] for k in keys)
            marks = ",".join("?" for _ in keys)
            statement = f"INSERT INTO {table} ({names}) VALUES ({marks})"
            pos = m.end()
            while True:
                if not sql.startswith("(", pos):
                    raise ValueError("缺少数据行")
                pos += 1
                values = []
                while True:
                    v = VALUE.match(sql, pos)
                    if not v:
                        raise ValueError("仅接受单引号文本、整数和 NULL")
                    literal = v[1]
                    if literal.startswith("'"):
                        values.append(literal[1:-1].replace("''", "'"))
                    else:
                        values.append(None if literal.upper() == "NULL" else int(literal))
                    if v[2] == ")":
                        break
                    pos = v.end()
                db.execute(statement, values)
                inserted += 1
                pos = v.end()
                if pos == len(sql):
                    break
                if sql[pos] == ";":
                    pos += 1
                    break
                if sql[pos] != ",":
                    raise ValueError("缺少分号或逗号")
                pos = re.compile(r",\s*").match(sql, pos).end()
    except (ValueError, sqlite3.Error, OverflowError) as exc:
        line = sql.count("\n", 0, pos) + 1
        raise ValueError(f"{path}:{line} {exc}") from exc
    if not inserted:
        raise ValueError(f"{path} 没有绑定数据")


def catalog(roster=None, gameplay=None):
    ids, pairs = {}, set()
    if gameplay:
        # Separate, finalized, user-selected snapshot. Never use a live profile.
        uri = Path(gameplay).resolve().as_uri() + "?mode=ro&immutable=1"
        with closing(sqlite3.connect(uri, uri=True)) as db:
            db.execute("PRAGMA query_only=ON")
            db.execute("PRAGMA trusted_schema=OFF")
            for kind, (table, name) in ID_COLUMNS.items():
                ids[kind] = {r[0] for r in db.execute(f"SELECT {name} FROM {table}")}
                if not ids[kind]:
                    raise ValueError(f"玩法库 {table} 为空")
            pairs = set(db.execute("SELECT CivilizationType,LeaderType FROM CivilizationLeaders"))
    if roster:
        data = json.loads(Path(roster).read_text("utf-8-sig"))
        rows = data.get("pairs") if isinstance(data, dict) else None
        if not rows or not isinstance(rows, list) or not all(
            isinstance(r, list) and len(r) == 2 and all(isinstance(s, str) and s for s in r)
            for r in rows
        ):
            raise ValueError("名单须含非空 pairs 数组，每行依次为文明 ID 和领袖 ID")
        pairs = {tuple(row) for row in rows}
        for i, kind in enumerate(("CIVILIZATION", "LEADER")):
            playable = {pair[i] for pair in pairs}
            if gameplay:
                playable &= ids[kind]
            ids[kind] = playable
    return ids, pairs


@dataclass
class Report:
    errors: list = field(default_factory=list)
    warnings: list = field(default_factory=list)
    profiles: list = field(default_factory=list)


def conflicts(rules, stage):
    # Family counts can include variants. Different features/resources are exclusive.
    needs = defaultdict(dict)
    for r in rules:
        relax = r["RelaxAt"] is not None and r["RelaxAt"] <= stage
        radius = r["RelaxRadius"] if relax else r["Radius"]
        minimum = r["RelaxMinimum"] if relax else r["Minimum"]
        kind = r["RuleType"]
        target = (r["RelaxTarget"] if relax else None) or r["Target"]
        if not minimum or kind in ("AVOID","SPECIAL","ANY"):
            continue
        for ring in range(radius, 7):
            items = needs[kind, ring]
            items[target] = max(items.get(target, 0), minimum)
    for (kind, ring), items in sorted(needs.items()):
        required = sum(items.values())
        if kind == "TERRAIN":
            # A hill can satisfy both TERRAIN_PLAINS and TERRAIN_PLAINS_HILLS.
            children = defaultdict(int)
            for tag in sorted(items, key=len, reverse=True):
                parent = tag.rpartition("_")[0]
                while parent and parent not in items:
                    parent = parent.rpartition("_")[0]
                children[parent] += max(items[tag], children[tag])
            required = children[""]
        capacity = 3 * ring * (ring + 1) + int(kind != "RESOURCE")
        if required > capacity:
            return f"{kind} {ring} 环至少需 {required} 格，理论最多 {capacity} 格"


def check(paths, roster=None, gameplay=None):
    ids, pairs = catalog(roster, gameplay)
    out = Report()
    with closing(sqlite3.connect(":memory:")) as db:
        db.row_factory = sqlite3.Row
        db.execute("PRAGMA foreign_keys=ON")
        db.executescript(SCHEMA.read_text("utf-8-sig"))
        for path in paths:
            load_rows(db, path)
        profiles = {(p["Scope"], p["Subject"]): p["ReplaceTerrain"] for p in
                    db.execute("SELECT * FROM CCB_StartProfiles ORDER BY Scope,Subject")}
        grouped = defaultdict(list)
        for r in db.execute("SELECT * FROM CCB_StartConditions ORDER BY Scope,Subject,RuleID"):
            grouped[r["Scope"], r["Subject"]].append(r)

    def check_id(where, kind, value):
        if not value or value.strip() != value or "\x00" in value:
            out.errors.append(f"{where} 无效 ID {value!r}")
        elif kind in ids and value not in ids[kind]:
            out.errors.append(f"{where} {kind} ID 不在指定快照中 {value}")
        elif kind not in ids and not value.startswith(kind + "_"):
            out.warnings.append(f"{where} 请核实非常规 ID {value}")

    for (scope, subject), replace in profiles.items():
        check_id(scope, scope, subject)
        rules = grouped[scope, subject]
        a = any(r["RuleType"] != "RESOURCE" for r in rules)
        b = any(r["RuleType"] == "RESOURCE" for r in rules)
        shape = ("A" if a else "") + ("B" if b else "") or ("无绑定" if replace else "沿用旧偏好")
        mode = "替换" if replace else "叠加"
        out.profiles.append(f"{subject}  {shape}  {mode}  {len(rules)} 条")
        seen = set()
        before_errors = len(out.errors)
        for r in rules:
            where = f"{subject}/{r['RuleID']}"
            kind = r["RuleType"]
            if not r["RuleID"].strip() or r["RuleID"] != r["RuleID"].strip() or "\x00" in r["RuleID"]:
                out.errors.append(f"{where} RuleID 为空或含多余空白")
            for name in NUMBERS:
                if r[name] is not None and not isinstance(r[name], int):
                    out.errors.append(f"{where} {name} 须为整数")
            if kind in ("ANY","AVOID","RESOURCE"):
                names = r["Target"]
                if kind=="RESOURCE" and names.startswith("SEA:"):
                    names=names[4:]
                items=names.split("|")
                if len(set(items))!=len(items):
                    out.errors.append(f"{where} 同组重复 ID")
                for item in items:
                    if kind=="RESOURCE":
                        check_id(where,"RESOURCE",item)
                    elif item not in ("HILLS","MOUNTAIN","SEA"):
                        prefix=item.partition("_")[0]
                        if prefix not in ("TERRAIN","FEATURE"):
                            out.errors.append(f"{where} 未知地块 {item}")
                        else:
                            check_id(where,prefix,item)
            elif kind=="SPECIAL":
                if r["Target"] not in ("SALTY","DEEP_TUNDRA","INLAND","TUNDRA_EDGE","HOLY_COAST","CLEAR","WOODS"):
                    out.errors.append(f"{where} 未知特殊规则")
            elif kind in ("TERRAIN", "FEATURE"):
                check_id(where, kind, r["Target"])
                if r["RelaxTarget"] is not None:
                    check_id(where + " RelaxTarget", kind, r["RelaxTarget"])
            elif r["Target"]:
                out.errors.append(f"{where} {kind} 不读取 Target，请留空")
            if r["Core"] == 0 and r["RelaxAt"] is None:
                out.warnings.append(f"{where} 次要条件未设置降级阶段，仍需满足")
            key = (kind, r["Target"], r["Radius"])
            if key in seen:
                out.warnings.append(f"{where} 同范围重复条件取较高要求，数量不会相加")
            seen.add(key)
        if len(out.errors) == before_errors:
            stages = sorted({0} | {r["RelaxAt"] for r in rules if r["RelaxAt"] is not None})
            failed = {i: reason for i in stages if (reason := conflicts(rules, i))}
            if len(failed) == len(stages):
                out.errors.append(f"{subject} 所有阶段均有冲突，初始阶段 {failed[0]}")
            elif failed:
                for stage, reason in failed.items():
                    out.warnings.append(f"{subject} 阶段 {stage} 条件冲突，{reason}")
    for civ, leader in sorted(pairs):
        if ("LEADER", leader) in profiles and ("CIVILIZATION", civ) in profiles:
            out.warnings.append(f"{leader} 档案优先，{civ} 的外部条件不会合并")
    return out


def main():
    p = argparse.ArgumentParser(description="CCB 外部出生绑定预检")
    p.add_argument("sql", nargs="+", type=Path)
    p.add_argument("--roster", type=Path, help="含 pairs 的名单 JSON")
    p.add_argument("--gameplay", type=Path, help="已关闭的 DebugGameplay.sqlite 快照")
    args = p.parse_args()
    try:
        report = check(args.sql, args.roster, args.gameplay)
    except (ValueError, OSError, sqlite3.Error) as exc:
        print(f"预检失败  {exc}", file=sys.stderr)
        return 1
    for line in report.profiles:
        print(line)
    if not args.gameplay:
        print("未核对玩法库地形、地貌和资源 ID")
        if not args.roster:
            print("未核对领袖、文明 ID 和档案优先级")
    for warning in report.warnings:
        print("注意  " + warning)
    for error in report.errors:
        print("错误  " + error, file=sys.stderr)
    print(f"档案 {len(report.profiles)}  错误 {len(report.errors)}  提醒 {len(report.warnings)}")
    return int(bool(report.errors))


if __name__ == "__main__":
    sys.exit(main())
