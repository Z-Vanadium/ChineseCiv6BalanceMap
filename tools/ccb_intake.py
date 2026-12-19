"""Read a returned CCB design sheet. Never edit the workbook or install a mod."""
import argparse
from collections import Counter, defaultdict
from decimal import Decimal, InvalidOperation
from io import BytesIO
import json
from pathlib import Path
import posixpath
import re
import sqlite3
import sys
from tempfile import TemporaryDirectory
from xml.etree import ElementTree as ET
from zipfile import BadZipFile, ZipFile

import check_profiles

DOCS = Path(__file__).resolve().parents[2] / "docs" / "ChineseCiv6BalanceMap"
TEMPLATE = DOCS / "CCB_出生绑定_给胡爷与Agent_20261217.zip"
TABS = ("领袖设计", "条件明细", "对象索引", "生效记录")
TYPES = dict(地形="TERRAIN", 地貌="FEATURE", 沿海="COAST", 河流="RIVER",
             淡水="FRESH_WATER", 异大陆="CONTINENT_SPLIT", 资源="RESOURCE")
LIMIT = 16 * 1024 * 1024


def read_part(z, path):
    if z.getinfo(path).file_size > LIMIT:
        raise ValueError(f"部件过大 {path}")
    return z.read(path)


def rich_string(node):
    if node is None:
        raise ValueError("缺少单元格文本")
    return "".join(t.text or "" for t in node.findall("{*}t") + node.findall("{*}r/{*}t"))


def read_rows(xml, strings, name):
    rows = defaultdict(dict)
    for cell in xml.findall("{*}sheetData/{*}row/{*}c"):
        key = cell.get("r", "")
        match = re.fullmatch("([A-Z]{1,3})([1-9][0-9]{0,6})", key)
        if not match:
            raise ValueError(f"{name} 单元格坐标错误 {key}")
        col, row = match[1], int(match[2])
        kind = cell.get("t", "n")
        value = cell.findtext("{*}v")
        if cell.find("{*}f") is not None:
            raise ValueError(f"{name}!{key} 含公式，请核对原意后改用明确的值")
        if kind == "inlineStr":
            value = rich_string(cell.find("{*}is"))
        elif value in (None, ""):
            continue
        elif kind == "s":
            if not value.isdecimal() or int(value) >= len(strings):
                raise ValueError(f"{name}!{key} 文本索引错误")
            value = strings[int(value)]
        elif kind == "n":
            n = Decimal(value)
            if not n.is_finite() or n != n.to_integral_value() or abs(n) > 2**31 - 1:
                raise ValueError(f"{name}!{key} 需要整数")
            value = int(n)
        elif kind != "str":
            raise ValueError(f"{name}!{key} 不支持的单元格类型 {kind}")
        if isinstance(value, str):
            value = value.strip()
        if value != "":
            if col in rows[row]:
                raise ValueError(f"{name}!{key} 单元格重复")
            rows[row][col] = value
    return dict(sorted(rows.items()))


def workbook(path):
    """Load only typed input/reference data from the XLSX, never cached formula results."""
    with ZipFile(path) as z:
        if "xl/workbook.xml" not in z.namelist():
            files = [n for n in z.namelist() if n.lower().endswith(".xlsx")]
            if len(files) != 1:
                raise ValueError("请指定一个 XLSX 文件，或仅含一个 XLSX 的交付包")
            return xlsx(BytesIO(read_part(z, files[0])))
    return xlsx(path)


def xlsx(path):
    with ZipFile(path) as z:
        if len(set(z.namelist())) != len(z.namelist()):
            raise ValueError("工作簿含重复部件")
        rels = {r.get("Id"): posixpath.normpath(posixpath.join("xl", r.get("Target"))).lstrip("/")
                for r in ET.fromstring(read_part(z, "xl/_rels/workbook.xml.rels"))
                if r.get("TargetMode") != "External"}
        shared = "xl/sharedStrings.xml"
        strings = [rich_string(n) for n in ET.fromstring(read_part(z, shared))] if shared in z.namelist() else []
        tabs = {}
        for s in ET.fromstring(read_part(z, "xl/workbook.xml")).findall("{*}sheets/{*}sheet"):
            name = s.get("name")
            if name in TABS:
                if name in tabs:
                    raise ValueError(f"重复工作表 {name}")
                rid = s.get("{http://schemas.openxmlformats.org/officeDocument/2006/relationships}id")
                tabs[name] = read_rows(ET.fromstring(read_part(z, rels[rid])), strings, name)
        if set(tabs) != set(TABS):
            raise ValueError(f"缺少工作表 {sorted(set(TABS)-set(tabs))}")
        return tabs


def cells(row, cols):
    return tuple(row.get(k, "") for k in cols)


def data(book, name):
    return [(n, r) for n, r in book[name].items() if n > 6]


def names(book, reference):
    for tab in TABS:
        if book[tab].get(6) != reference[tab].get(6):
            raise ValueError(f"{tab} 列标题与原表不同")
    for tab, cols in [("领袖设计", "BCDEFGKL"), ("对象索引", "BCD"), ("生效记录", "BCDEFGH")]:
        def records(b):
            return Counter(cells(r, cols) for _, r in data(b, tab))
        if records(book) != records(reference):
            raise ValueError(f"{tab} 的对象、编号、原始记录或行数发生变化，请核对完整原表")
    labels = {}
    subjects = set()
    for _, r in data(reference, "对象索引"):
        label, subject, scope = cells(r, "BCD")
        if label in labels or subject in subjects:
            raise ValueError(f"对象重名或编号重复 {label}")
        labels[label] = ({"领袖": "LEADER", "文明": "CIVILIZATION"}[scope], subject)
        subjects.add(subject)
    for _, r in data(reference, "领袖设计"):
        if (labels.get(r["B"]+"／"+r["C"]) != ("LEADER",r["K"]) or
                labels.get(r["B"]+"／全文明") != ("CIVILIZATION",r["L"])):
            raise ValueError(f"领袖与对象索引不符 {r['C']}")
    return labels


def number(value):
    if not re.fullmatch(r"[0-9]{1,9}", str(value)):
        raise ValueError(f"需要非负整数，收到 {value!r}")
    return int(value)


def condition(row, aliases, ids):
    kind = TYPES.get(row.get("C"))
    if not kind:
        raise ValueError("扩展需求或条件类型缺失，须另行确认")

    def target(raw):
        if kind not in ("TERRAIN", "FEATURE", "RESOURCE"):
            if raw != "":
                raise ValueError("这个条件不需要目标，请核对目标列")
            return ""
        choices = aliases.get((kind, raw), set())
        if raw in ids.get(kind, set()):
            choices = choices | {raw}
        if len(choices) != 1:
            raise ValueError(f"目标缺失、重名或未识别 {raw!r}，可用同组合玩法库和目标 ID 核对")
        return next(iter(choices))

    obj, radius, count, importance = cells(row, "DEFG")
    if importance not in ("核心", "次要"):
        raise ValueError("须明确核心或次要")
    relax = [None] * 4
    if any(k in row for k in "HIJK"):
        if importance == "核心" or not all(k in row for k in "HIJ"):
            raise ValueError("核心不可放宽，次要放宽须写步骤、环数和格数")
        relax[:3] = [number(row[k]) for k in "HIJ"]
        if "K" in row:
            relax[3] = target(row["K"])
    elif importance == "次要":
        raise ValueError("请确认次要条件的放宽办法")
    return [kind, target(obj), number(radius), number(count), int(importance == "核心"), *relax]


def insert(table, fields, values):
    def literal(v):
        if v is None:
            return "NULL"
        return str(v) if isinstance(v, int) else "'" + v.replace("'", "''") + "'"
    return f"INSERT INTO {table}({fields}) VALUES (" + ",".join(map(literal, values)) + ");"


def collect(book, reference, modes=None, roster=None, gameplay=None):
    labels = names(book, reference)
    ids, _ = check_profiles.catalog(roster, gameplay)
    aliases = defaultdict(set)
    for _, r in data(reference, "生效记录"):
        key = r["F"]
        aliases[key.split("_")[0], r["D"]].add(key)
        aliases[key.split("_")[0], key].add(key)

    report = dict(decisions=[], conditions=[], pending=[], warnings=[], errors=[], blank=0)
    pending = report["pending"]
    decisions, details = {}, defaultdict(list)
    for n, row in data(book, "领袖设计"):
        if set(row) - set("BCDEFGHIJKL"):
            pending.append(f"领袖设计!{n} 存在额外字段，请核对")
        if not set(row).intersection("HIJ"):
            report["blank"] += 1
            continue
        mode = row.get("H", "")
        decisions["LEADER", row["K"]] = mode
        report["decisions"].append(dict(row=n, values=row))
        if mode not in ("沿用","叠加","替换","清空") or "I" in row or "J" in row:
            pending.append(f"领袖设计!H{n}:J{n} 请确认处理方式和原话是否已完整转成条件")
    for n, row in data(book, "条件明细"):
        report["conditions"].append(dict(row=n, values=row))
        if "L" in row or set(row)-set("BCDEFGHIJKL"):
            pending.append(f"条件明细!{n} 含补充文字或额外字段，请逐项确认")
        label = row.get("B")
        if label not in labels:
            pending.append(f"条件明细!B{n} 请从原表选择完整的文明／领袖对象")
            continue
        details[labels[label]].append((n,row))
    for civ, mode in (modes or {}).items():
        key = ("CIVILIZATION", civ)
        if key not in details or mode not in ("叠加", "替换"):
            pending.append(f"文明模式 {civ} 需要相应明细及明确的叠加或替换")
        else:
            decisions[key] = mode
    report["civilization_modes"] = modes or {}
    for _, row in data(reference, "领袖设计"):
        if (("CIVILIZATION", row["L"]) in details and decisions.get(("LEADER", row["K"])) == "沿用"):
            pending.append(f"{row['K']} 选择沿用，但会受到全文明方案影响")
    sql = []
    for key in sorted(decisions.keys() | details.keys()):
        mode, rows = decisions.get(key), details.get(key, [])
        scope, subject = key
        if mode == "沿用" and not rows:
            continue
        if (mode not in ("替换", "叠加", "清空") or (mode == "清空" and rows)
                or (mode != "清空" and not rows)):
            pending.append(f"{subject} 请核对处理方式 {mode!r} 与 {len(rows)} 条明细是否一致")
            continue
        sql.append(insert("CCB_StartProfiles","Scope,Subject,ReplaceTerrain",[*key, int(mode!="叠加")]))
        for n, row in rows:
            try:
                rule = condition(row, aliases, ids)
            except ValueError as exc:
                pending.append(f"条件明细!{n} {exc}")
                continue
            sql.append(insert("CCB_StartConditions",
                              "Scope,Subject,RuleID,RuleType,Target,Radius,Minimum,Core,"
                              "RelaxAt,RelaxRadius,RelaxMinimum,RelaxTarget", [scope, subject, f"row{n}", *rule]))
    draft = None
    report["gameplay_checked"] = False
    if not pending and sql:
        with TemporaryDirectory(prefix="ccb-intake-") as tmp:
            path = Path(tmp) / "draft.sql"
            path.write_text("\n".join(sql)+"\n","utf-8")
            result = check_profiles.check([path], roster, gameplay)
            report["gameplay_checked"] = gameplay is not None
            report["errors"], report["warnings"] = result.errors, result.warnings
            report["profiles"] = result.profiles
            if not result.errors:
                draft = path.read_text("utf-8")
    report["status"] = ("review" if pending or report["errors"] else
                        "draft" if draft else "unchanged" if decisions else "empty")
    return report, draft


def unique_keys(pairs):
    result = {}
    for key, value in pairs:
        if key in result:
            raise ValueError(f"文明模式重复 {key}")
        result[key] = value
    return result


def main():
    p = argparse.ArgumentParser(description="只读核对 CCB 出生绑定回表，输出 JSON 确认清单")
    p.add_argument("returned", type=Path)
    p.add_argument("--template", type=Path, default=TEMPLATE)
    p.add_argument("--roster", type=Path)
    p.add_argument("--gameplay", type=Path)
    p.add_argument("--civilization-modes", type=Path)
    p.add_argument("--draft", type=Path, help="仅在没有未决条件且预检通过时新建 SQL 草案")
    args = p.parse_args()
    try:
        modes = json.loads(args.civilization_modes.read_text("utf-8-sig"),
                           object_pairs_hook=unique_keys) if args.civilization_modes else {}
        if not isinstance(modes, dict):
            raise ValueError("文明模式须为 JSON 对象")
        result, draft = collect(workbook(args.returned),workbook(args.template),modes,args.roster,args.gameplay)
        if args.draft and draft:
            if args.draft.suffix.lower() != ".sql":
                raise ValueError("草案须用新的 .sql 路径")
            with args.draft.open("x",encoding="utf-8") as f:
                f.write(draft)
    except (OSError, KeyError, ValueError, TypeError, BadZipFile, ET.ParseError, InvalidOperation, sqlite3.Error) as exc:
        result = dict(status="error", errors=[str(exc)])
    print(json.dumps(result, ensure_ascii=False, indent=2))
    return int(result["status"] in ("review","error","empty") or
               (args.draft is not None and result["status"] != "draft"))


if __name__ == "__main__":
    sys.exit(main())
