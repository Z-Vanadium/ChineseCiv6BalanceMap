"""Compare the most recent CCB compensation audit in two independent Lua.log files."""
import argparse
from collections import Counter
from dataclasses import dataclass, field
from pathlib import Path
import sys


PLOT_FIELDS = ("terrain", "feature", "resource", "quantity", "continent", "river", "cliff")
PASS_STATES = {"target", "within_tolerance"}
YIELD_FIELDS = ("tiles", "food", "prod", "target_food", "target_prod", "floor_food", "floor_prod",
                "before_tiles", "before_food", "before_prod")
RULE_MARKERS = {"condition", "slot", "audit", "binding", "edit", "overlap", "placement_error",
                "missing_start", "resource_relaxation", "final", "order_unverified"}


@dataclass
class Audit:
    version: str
    map_script: str
    seeds: str
    width: int
    height: int
    plots: dict = field(default_factory=lambda: {"before": [], "after": []})
    starts: dict = field(default_factory=dict)
    order: tuple | None = None
    rules: list = field(default_factory=list)
    outcome: tuple | None = None
    protocol: str = "v1"
    start_counts: tuple | None = None

    @property
    def edits(self):
        return sum(row[0] == "edit" for row in self.rules)


def parse_audit(lines):
    # An interrupted earlier generation must not mask a later complete one.
    records = []
    for line in lines:
        if "[CCB_SYNC] begin" in line:
            records = [line]
        elif records and ("[CCB_SYNC] " in line or "[CCB_RULES] " in line):
            records.append(line)
    audit = None
    for line in records:
        if "[CCB_SYNC] " in line:
            payload = line.split("[CCB_SYNC] ", 1)[1].rstrip("\r\n")
            # Native Lua separates print arguments with tabs. A map script may contain spaces.
            marker, *data = payload.split("\t") if "\t" in payload else payload.split()
            if marker == "begin":
                protocol, version, map_script, seeds, width, height, count, *counts = data
                width, height, count = int(width), int(height), int(count)
                if protocol not in ("v1", "v2") or width < 1 or height < 1 or width * height != count:
                    raise ValueError("unsupported or invalid CCB_SYNC header")
                if len(counts) != (2 if protocol == "v2" else 0):
                    raise ValueError("invalid start counts in CCB_SYNC header")
                audit = Audit(version, map_script, seeds, width, height, protocol=protocol,
                              start_counts=tuple(map(int, counts)) if counts else None)
            elif audit is not None and audit.outcome is None:
                if marker == "plots":
                    phase, offset, payload = data
                    layer = audit.plots[phase]
                    if int(offset) != len(layer):
                        raise ValueError(f"noncontiguous {phase} plot data near index {offset}")
                    tiles = [tuple(map(int, plot.split(","))) for plot in payload.split(";")]
                    if any(len(tile) != len(PLOT_FIELDS) for tile in tiles):
                        raise ValueError(f"truncated {phase} plot record near index {offset}")
                    layer.extend(tiles)
                elif marker == "start":
                    kind, slot, plot = data
                    key = (kind, int(slot))
                    plot = int(plot)
                    if kind not in ("major", "minor") or key in audit.starts or not -1 <= plot < audit.width * audit.height:
                        raise ValueError(f"duplicate or invalid start {key}")
                    audit.starts[key] = plot
                elif marker == "order":
                    if audit.order is not None:
                        raise ValueError("duplicate compensation order")
                    audit.order = tuple(int(slot) for slot in data[0].split(",")) if data and data[0] else ()
                elif marker == "end":
                    if audit.protocol == "v2":
                        status, expected_rules, *reason = data
                        if int(expected_rules) != len(audit.rules):
                            raise ValueError(f"incomplete rule records: got {len(audit.rules)}, expected {expected_rules}")
                        audit.outcome = (status, *reason)
                    else:
                        audit.outcome = tuple(data)
        elif audit is not None and audit.outcome is None and "[CCB_RULES] " in line:
            record = tuple(line.split("[CCB_RULES] ", 1)[1].split())
            if record and record[0] in RULE_MARKERS:
                audit.rules.append(record)

    if audit is None:
        raise ValueError("no CCB_SYNC begin found")
    count = audit.width * audit.height
    if not audit.outcome:
        raise ValueError(f"incomplete audit for {audit.map_script} {audit.seeds}: before plots "
                         f"{len(audit.plots['before'])}/{count}, after plots {len(audit.plots['after'])}/{count}, "
                         f"order={audit.order}, last rule={audit.rules[-1:]}")
    if len(audit.plots["before"]) != count:
        raise ValueError("incomplete before-compensation snapshot")
    if audit.start_counts is not None:
        actual = Counter(kind for kind, slot in audit.starts)
        if (actual['major'], actual['minor']) != audit.start_counts:
            raise ValueError(f"incomplete start records: got {actual['major']} majors and {actual['minor']} minors, expected {audit.start_counts}")
    if audit.outcome[0] != "order_unverified":
        if audit.order is None or len(audit.plots["after"]) != count:
            raise ValueError("missing order or incomplete after-compensation snapshot")
        final = [row for row in audit.rules if row[0] == "final"]
        slots = []
        zones = Counter()
        for row in audit.rules:
            if row[0] == "slot":
                _, slot, *_ = row
                slots.append(int(slot))
            elif row[0] == "audit":
                _, slot, label, zone, *fields = row
                if label != "zone" or len(fields) != 2 * len(YIELD_FIELDS) or tuple(fields[::2]) != YIELD_FIELDS:
                    raise ValueError(f"incomplete yield audit for slot {slot} zone {zone}")
                zones[int(slot), int(zone)] += 1
            elif row[0] == "edit" and len(row) != 12:
                raise ValueError("truncated terrain/feature/resource edit record")
        if len(final) != 1 or final[0][-2:] != ("status", audit.outcome[0]) or tuple(slots) != audit.order:
            raise ValueError("final result or audited slot sequence is incomplete")
        if len(set(slots)) != len(slots) or any(("major", slot) not in audit.starts for slot in slots):
            raise ValueError("missing major start or duplicate compensation slot")
        if zones != Counter((slot, zone) for slot in slots for zone in (1, 2)):
            raise ValueError("missing or duplicate per-slot yield audit for rings 1-3 or 4-6")
        _, ok, label, change_count, *_ = final[0]
        if label != "changes" or int(change_count) != audit.edits:
            raise ValueError(f"edit records disagree with final change count: got {audit.edits}, expected {change_count}")
        if (ok.lower() == "true") != (audit.outcome[0] in PASS_STATES):
            raise ValueError("final success flag disagrees with audit status")
    return audit


def differences(host, client):
    for key in ("protocol", "version", "map_script", "seeds", "width", "height", "order", "outcome"):
        left, right = getattr(host, key), getattr(client, key)
        if left != right:
            yield f"{key}: host={left!r}, client={right!r}"

    for key in sorted(host.starts.keys() | client.starts.keys()):
        if host.starts.get(key) != client.starts.get(key):
            yield f"start {key}: host={host.starts.get(key)}, client={client.starts.get(key)}"

    if (host.width, host.height) == (client.width, client.height):
        for phase in ("before", "after"):
            left, right = host.plots[phase], client.plots[phase]
            if len(left) != len(right):
                yield f"{phase} snapshot: host={len(left)} plots, client={len(right)} plots"
            changed = [i for i, (a, b) in enumerate(zip(left, right)) if a != b]
            if changed:
                yield f"{phase} snapshot: {len(changed)} different plots"
            for i in changed[:5]:
                fields = ", ".join(f"{key} {a}->{b}" for key, a, b in zip(PLOT_FIELDS, left[i], right[i]) if a != b)
                yield f"  plot {i} ({i % host.width},{i // host.width}): {fields}"

    if host.rules != client.rules:
        row = next((i for i, (a, b) in enumerate(zip(host.rules, client.rules)) if a != b),
                   min(len(host.rules), len(client.rules)))
        yield f"first CCB_RULES log difference at record {row + 1}: host={host.rules[row:row+1]}, client={client.rules[row:row+1]}"


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("host", type=Path)
    parser.add_argument("client", type=Path)
    args = parser.parse_args()
    if args.host.is_file() and args.client.is_file() and args.host.samefile(args.client):
        print("INCOMPLETE: host and client refer to the same file; supply logs from both machines")
        return 2
    audits = {}
    for name in ("host", "client"):
        path = getattr(args, name)
        try:
            with path.open(encoding="utf-8-sig", errors="replace") as log:
                audits[name] = parse_audit(log)
        except (OSError, KeyError, ValueError) as exc:
            print(f"INCOMPLETE {name} {path}: {exc}")
            return 2

    host, client = audits["host"], audits["client"]
    print(f"{host.map_script} {host.seeds} {host.width}x{host.height}")
    found = list(differences(host, client))
    if found:
        print("MISMATCH")
        print("\n".join(found))
        return 1
    if host.outcome[0] not in PASS_STATES or not host.order:
        print(f"MATCH_REJECTED {host.outcome}")
        return 1
    print(f"MATCH {host.outcome[0]} order={host.order} and exact before/after plot records")
    print(f"Recorded edits: {host.edits}" if host.edits else "Recorded edits: 0 (no compensation edits exercised)")
    print("Gameplay and turn progression require live multiplayer verification.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
