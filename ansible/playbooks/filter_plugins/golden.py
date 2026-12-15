"""Filters for verify_golden.yml (S2-3): evaluate the generated golden checks.

A check (ansible/playbooks/vars/golden_expected.yml, rendered by generator/golden.py) has
`id`, `area`, `text`, `cmd` (device checks; probes use their `id`), `want` and optional
`absent` (lists of {re, what}) and `best_effort`. A check PASSes when every `want` regex
matches the command output and no `absent` regex does. A failed best_effort check is
reported as WARN and never fails the run (wireless beta, rogue host, unproven commands).
The marker @RUN@ in commands and regexes is replaced by the run marker of the play.
"""
from __future__ import annotations

import re

RUN = "@RUN@"


def _text(result):
    """Output text of one task result (ios_command or command); errors become 'ERROR: ...'."""
    if result.get("stdout") is not None and not result.get("failed"):
        out = result["stdout"]
        if isinstance(out, list):
            out = "\n".join(str(x) for x in out)
        err = result.get("stderr") or ""
        rc = result.get("rc")
        return str(out) + ("\n" + str(err) if err else "") + (f"\nrc={rc}" if rc not in (None, 0) else "")
    msg = result.get("msg") or result.get("stderr") or "no output"
    out = result.get("stdout") or ""
    if isinstance(out, list):
        out = "\n".join(str(x) for x in out)
    return f"ERROR: {msg}\n{out}".rstrip("\n")


def golden_outputs(loop_results, key="item"):
    """{command or probe id: text} from a registered loop (item = command string or probe dict)."""
    out = {}
    for r in (loop_results or {}).get("results", []):
        item = r.get(key)
        name = item.get("id") if isinstance(item, dict) else item
        out[str(name)] = _text(r)
    return out


def golden_eval(checks, outputs, run="", host=""):
    """[{host, id, area, text, result, detail}] for a list of checks against {cmd: text}."""
    results = []
    for c in checks or []:
        cmd = str(c.get("cmd", c["id"])).replace(RUN, run)
        text = outputs.get(cmd) if outputs else None
        missing = []
        if text is None:
            missing.append("no output: command not run (host unreachable or play stopped)")
        else:
            for w in c.get("want", []):
                if not re.search(w["re"].replace(RUN, re.escape(run)), text):
                    missing.append(f"missing: {w['what']}")
            for a in c.get("absent", []):
                if re.search(a["re"].replace(RUN, re.escape(run)), text):
                    missing.append(f"unexpected: {a['what']}")
            if text.startswith("ERROR:"):
                missing.append(text.splitlines()[0][:160])
        if not missing:
            res = "PASS"
        elif c.get("best_effort"):
            res = "WARN"
        else:
            res = "FAIL"
        results.append({"host": host or c.get("host", "ANSIBLE1"), "id": c["id"], "area": c["area"], "text": c["text"],
                        "result": res, "detail": "; ".join(dict.fromkeys(missing))})
    return results


def golden_unreached(devices, collected, hosts=None):
    """FAIL results for every check of a device (of hosts, default all) that returned no results."""
    out = []
    for name, d in (devices or {}).items():
        if hosts is not None and name not in hosts:
            continue
        if isinstance(collected.get(name), list):
            continue
        for r in golden_eval(d.get("checks", []), None, host=name):
            out.append(r)
    return out


def golden_report(results, title="VERIFY-GOLDEN"):
    """Text lines: one per check, then totals per area and overall (title: VERIFY-GOLDEN, MODULE-VERIFY Mxx)."""
    lines = []
    areas = {}
    for r in results:
        lines.append(f"{r['result']:<4} {r['host']:<9} {r['area']:<22} {r['id']:<28} {r['text']}"
                     + (f"  [{r['detail']}]" if r["detail"] else ""))
        a = areas.setdefault(r["area"], {"PASS": 0, "FAIL": 0, "WARN": 0})
        a[r["result"]] += 1
    lines.append("")
    for area in sorted(areas, key=lambda x: (not x[0].isdigit(), int(x.split()[0]) if x[0].isdigit() else 0, x)):
        a = areas[area]
        lines.append(f"AREA {area:<22} PASS {a['PASS']:>3}  FAIL {a['FAIL']:>3}  WARN {a['WARN']:>3}")
    total = {k: sum(a[k] for a in areas.values()) for k in ("PASS", "FAIL", "WARN")}
    verdict = "PASS" if total["FAIL"] == 0 else "FAIL"
    lines.append(f"{title} {verdict}: {total['PASS']} PASS / {total['FAIL']} FAIL / {total['WARN']} WARN (best effort)")
    return lines


class FilterModule:
    def filters(self):
        return {
            "golden_outputs": golden_outputs,
            "golden_eval": golden_eval,
            "golden_unreached": golden_unreached,
            "golden_report": golden_report,
        }
