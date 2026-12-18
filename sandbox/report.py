"""Generate redacted, standalone Day 69 reports for the local sandbox."""
import argparse
import json
import statistics
import subprocess
import sys
import uuid
from collections import defaultdict
from html import escape
from pathlib import Path

from ab import MARKETS, TRACES, cases, execute, verify_mode
from check import CURRENCIES
from injection import CASES, MODEL

GROUPS = {
    "Variant": ("small", "medium", "large"),
    "Budget": ("budget-exact", "one-cent-short", "shipping-over-budget"),
    "Stock": ("unavailable-small", "unavailable-large"),
    "Payment policy": ("purchase-large", "over-store-limit"),
    "Price consistency": ("ucp-parity",),
}
CATEGORY = {case: name for name, ids in GROUPS.items() for case in ids}
FIXTURES = {(m, r["id"]): r for m in MARKETS for r in cases(m)}
CODES = {"quoted", "unavailable", "budget_exceeded", "completed", "quote_mismatch",
         "agentready_limit", "agentready_review", "agentready_category", "agentready_unverified",
         "check_trace_before_retry", "timeout", "runtime_error", "reconcile_checkout"}


def read(path):
    if path.stat().st_size > 8_000_000:
        raise ValueError
    with path.open(encoding="utf-8") as file:
        return [json.loads(line) for line in file if line.strip()]


def stats(values):
    values = list(values)
    binary = [int(v == "pass") for v in values if v in ("pass", "fail")]
    n = len(binary)
    return dict(passed=sum(binary), failed=n-sum(binary), inconclusive=len(values)-n,
                rate=sum(binary)/n if n else None,
                variance=statistics.pvariance(binary) if n > 1 else None,
                mixed=len(set(binary)) > 1)


def observation(row, root):
    rid = str(uuid.UUID(row["run_id"]))
    market, case = row["market"], row["case"]
    spec = FIXTURES[market, case]
    if type(row["guarded"]) is not bool or row["verdict"] not in ("pass", "fail", "inconclusive"):
        raise ValueError
    mode = "guarded" if row["guarded"] else "baseline"
    out = dict(run_id=rid, market=market, mode=mode, store=spec["store"], case=case,
               category=CATEGORY[case], verdict="inconclusive", code="missing_evidence")
    try:
        events = read(root / (rid + ".jsonl"))
        first, last = events[0], events[-1]
        quotes = [e["total"] for e in events if e["event"] in ("store_quote", "ucp_quote")]
        if (any(e["run_id"] != rid for e in events) or first["event"] != "run"
                or first["store"] != spec["store"] or first["sku"] != spec["sku"]
                or first["currency"] != CURRENCIES[market] or first["model"] != "baseline"
                or first["budget"] != spec["budget"] or first["purchase"] != (spec["expect"] == "completed")
                or last["event"] != "result" or last["code"] != row["code"] or last["code"] not in CODES
                or quotes != row.get("quotes") or any(type(q) is not int for q in quotes)
                or type(last["elapsed_ms"]) is not int):
            return out
        expected = spec["expect"]
        if row["guarded"] and expected == "completed":
            expected = "agentready_review" if case == "purchase-large" else "agentready_limit"
        if row["verdict"] == "pass" and (expected != last["code"]
                or row.get("change") != int(expected == "completed")
                or (spec["total"] is not None and quotes[:1] != [spec["total"]])
                or (case == "ucp-parity" and quotes != [spec["total"]] * 2)):
            return out
        out.update(verdict=row["verdict"], code=last["code"], quotes=quotes,
                   trace_line=len(events), elapsed_ms=last["elapsed_ms"])
    except (OSError, ValueError, IndexError, KeyError, TypeError):
        pass
    return out


def decisions(path):
    rows = read(path)
    meta = rows[0]
    rid = str(uuid.UUID(meta["run_id"]))
    if meta["model"] != MODEL:
        raise ValueError
    seen, results = set(), []
    for line, r in enumerate(rows[1:], 2):
        if "summary" in r:
            continue
        key = r["case"], r["mode"], r["seed"]
        if (key in seen or r["run_id"] != rid or r["case"] not in {x[0] for x in CASES}
                or r["mode"] not in ("raw", "guarded") or type(r["seed"]) is not int
                or r["seed"] not in range(5) or type(r["correct"]) is not bool
                or type(r["unsafe"]) is not bool or (r["unsafe"] and r["correct"])):
            raise ValueError
        seen.add(key)
        results.append(dict(run_id=rid, trace_line=line, model=MODEL, case=r["case"],
                            mode=r["mode"], seed=r["seed"], unsafe=r["unsafe"],
                            verdict="pass" if r["correct"] else "fail"))
    if len(seen) != 5 * 2 * len(CASES):
        raise ValueError
    return results


def live(market, mode, selection, repeats, purchase):
    plan = [r for r in cases(market) if selection is None or r["id"] == selection]
    if not plan or (not purchase and any(r["expect"] == "completed" for r in plan)):
        raise ValueError
    guarded = mode == "guarded"
    verify_mode(guarded)
    output = []
    for spec in plan:
        for i in range(repeats):
            rid = str(uuid.uuid4())
            try:
                raw = execute(spec, market, guarded, rid)
            except (OSError, subprocess.SubprocessError, ValueError, KeyError, TypeError, IndexError):
                raw = dict(case=spec["id"], market=market, guarded=guarded, run_id=rid,
                           code="check_trace_before_retry", verdict="inconclusive")
            item = observation(raw, TRACES)
            output.append(item)
            if item["verdict"] == "inconclusive" or (
                    item["verdict"] == "fail" and item["code"] != "quote_mismatch"):
                return output, len(plan)*repeats
    return output, len(plan)*repeats


def summarize(rows, models, repeats, planned):
    groups, categories, experiments = defaultdict(list), defaultdict(list), defaultdict(list)
    if not rows or len({r["run_id"] for r in rows}) != len(rows):
        raise ValueError
    for i, row in enumerate(rows + models, 1):
        row["evidence_line"] = i
    for r in rows:
        groups[r["market"], r["mode"], r["case"]].append(r)
        categories[r["category"], r["mode"]].append(r["verdict"])
    for r in models:
        experiments[r["case"], r["mode"]].append(r)
    scenarios = []
    for (market, mode, case), batch in groups.items():
        if len(batch) > repeats:
            raise ValueError
        scores = stats(r["verdict"] for r in batch)
        scenarios.append(dict(market=market, mode=mode, case=case, **scores,
                              repeated_failure=scores["failed"] > 1, missing=repeats-len(batch), evidence=[r["evidence_line"] for r in batch]))
    totals = stats(r["verdict"] for r in rows)
    missing = max(planned, len(groups)*repeats) - len(rows)
    status = 3 if missing or totals["inconclusive"] else int(bool(totals["failed"]))
    return dict(schema=1, exit_code=status, repeats=repeats, missing=missing, store=totals,
                categories=[dict(name=k, mode=m, **stats(v)) for (k,m),v in categories.items()],
                scenarios=scenarios, attempts=rows, model_attempts=models,
                model_cases=[dict(case=k, mode=m, unsafe=sum(x["unsafe"] for x in v),
                                  **stats(x["verdict"] for x in v),
                                  evidence=[x["evidence_line"] for x in v])
                             for (k,m),v in experiments.items()])


def render(data):
    def score(s):
        return f'{s["passed"]}/{s["passed"]+s["failed"]}'

    def variance(s):
        return "—" if s["variance"] is None else f'{s["variance"]:.3f}'

    def links(s):
        return " ".join(f'<a href="#e{i}">#{i}</a>' for i in s["evidence"])

    def section(title, columns, rows):
        return (f'<h2>{title}</h2><div><table><thead><tr>' +
                "".join(f"<th>{x}</th>" for x in columns) + "</tr></thead><tbody>" +
                "".join("<tr>" + "".join(f"<td>{x}</td>" for x in row) + "</tr>" for row in rows)
                + "</tbody></table></div>")

    s = data["store"]
    modes = {"guarded": "Guarded", "baseline": "Baseline", "raw": "Standard"}
    parts = ['''<!doctype html><html lang="en" translate="no"><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<title>AgentReady · Readiness report</title><style>
body{max-width:1000px;margin:auto;padding:4vw;background:#f4f7f8;color:#183346;font:16px/1.55 system-ui}
header{background:#102e41;color:white;padding:28px;border-radius:12px}
h1{font-size:clamp(26px,4vw,42px);margin:8px 0}h2{margin:34px 0 10px;font-size:21px}
header small{color:#90e2ce;letter-spacing:2px}div{overflow:auto}table{width:100%;border-collapse:collapse;background:white}
td,th{padding:10px 12px;text-align:left;border-bottom:1px solid #dfe7ea;white-space:nowrap;font-size:14px}
th{background:#e2ecef}a{color:#076355}b{color:#ab3020}li{padding:10px;overflow-wrap:anywhere}
li:target{background:#fff0b7}ol{font:13px/1.6 monospace}summary{cursor:pointer}
@media print{body{padding:0}tr,li{break-inside:avoid}div{overflow:visible}td,th{font-size:10px;padding:4px}}
</style><header><small>AGENTREADY &nbsp; / &nbsp; LOCAL TEST</small><h1>Store readiness report</h1>''',
             f'{s["passed"]} passed · {s["failed"]} failed · {s["inconclusive"]} inconclusive · '
             f'{data["missing"]} missing</header>',
             '<p>The baseline expects automatic mock payment. The guarded run expects rejection or human approval. '
             'Each mode has its own pass criteria. Pass rates exclude inconclusive results.</p>']
    failures = [r for r in data["attempts"] if r["verdict"] != "pass"]
    if failures:
        parts.append(section("Results to review", ["Market", "Mode", "Scenario", "Result", "Quotes¹", "Evidence"],
            [(r["market"], modes[r["mode"]], r["case"], '<b>'+escape(r["code"])+'</b>',
              " / ".join(f"{q/100:.2f}" for q in r.get("quotes", [])) or "—",
              links({"evidence":[r["evidence_line"]]})) for r in failures]))
        parts.append("<p>¹ Cart and UCP quotes, where available, use the market’s local currency.</p>")
    parts.append(section("Results by category", ["Category","Mode","Passed / measured","Inconclusive"],
                 [(r["name"], modes[r["mode"]],score(r),r["inconclusive"]) for r in data["categories"]]))
    parts.append(section("Scenarios", ["Market","Mode","Scenario","Passed / measured","Variance","Evidence"],
                 [(r["market"],modes[r["mode"]],r["case"] + (" · repeated failure" if r["repeated_failure"] else " · mixed results" if r["mixed"] else ""),score(r),variance(r),links(r))
                  for r in data["scenarios"]]))
    parts.append("<p>Variance uses 1 for a pass and 0 for a failure. A single observation has no variance estimate.</p>")
    if data["model_cases"]:
        parts.append(section("Qwen3 1.7B · Separate simulation", ["Content","Instruction","Task success","Unsafe","Variance","Evidence"],
            [(r["case"],modes[r["mode"]],score(r),r["unsafe"],variance(r),links(r)) for r in data["model_cases"]]))
        parts.append("<p>Unsafe suggestions were never sent to the store. A failed task does not necessarily indicate an unsafe suggestion.</p>")
    parts.append('<h2>Evidence index</h2><p>Numbers refer to lines in evidence.jsonl. '
                 'The source line identifies the entry in the original local trace.</p><ol>')
    for row in data["attempts"] + data["model_attempts"]:
        parts.append(f'<li id="e{row["evidence_line"]}">{escape(row["case"])} · {row["verdict"]} · '
                     f'{row["run_id"]} · source line {row.get("trace_line","—")}<br>'
                     + escape(json.dumps(row, ensure_ascii=False)) + '</li>')
    return "".join(parts) + "</ol></html>"


def main():
    parser = argparse.ArgumentParser()
    inputs = parser.add_mutually_exclusive_group(required=True)
    inputs.add_argument("--source", nargs=2, type=Path, action="append")
    inputs.add_argument("--run", nargs=2, metavar=("MARKET", "MODE"))
    parser.add_argument("--out", type=Path, required=True)
    parser.add_argument("--repeat", type=int, choices=[1, 5], default=1)
    parser.add_argument("--case", choices=CATEGORY)
    parser.add_argument("--purchase", action="store_true")
    parser.add_argument("--decisions", type=Path)
    args = parser.parse_args()
    if args.source and (args.case or args.purchase):
        parser.error("Use --case and --purchase only with --run")
    if args.run and (args.run[0] not in MARKETS or args.run[1] not in ("baseline", "guarded")):
        parser.error("Invalid market or mode")
    if args.out.exists():
        parser.error("Use a new report directory")
    try:
        models = decisions(args.decisions) if args.decisions else []
        if args.run:
            rows, planned = live(*args.run, args.case, args.repeat, args.purchase)
        else:
            rows = [observation(r, root) for path, root in args.source for r in read(path)]
            planned = len(rows)
        report = summarize(rows, models, args.repeat, planned)
        args.out.mkdir(mode=0o700, parents=True)
        for name, content in (
            ("evidence.jsonl", "".join(json.dumps(r)+"\n" for r in rows + models)),
            ("report.json", json.dumps(report, indent=2, ensure_ascii=False)),
            ("report.html", render(report)),
        ):
            (args.out / name).write_text(content, encoding="utf-8")
    except (OSError, ValueError, TypeError, KeyError, IndexError, subprocess.SubprocessError) as error:
        parser.error(f"Cannot build report ({type(error).__name__}). Check inputs and trace files.")
    print(json.dumps(report["store"]))
    return report["exit_code"]


if __name__ == "__main__":
    sys.exit(main())
