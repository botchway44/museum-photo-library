"""Turn the JSON written by web_cdp_a11y.py into plain markdown tables. Usage: python tests/a11y_report.py <scan.json>"""
import json
import sys
from collections import defaultdict


def summarise(path):
    d = json.load(open(path))
    rs = d["results"]
    out = []
    err = [r for r in rs if "error" in r]
    ok = [r for r in rs if "error" not in r]
    out.append("axe-core %s; %d scans (%d screens and dialogs x 2 orientations); %d could not be scanned" % (d["axe_version"], len(rs), len(rs) // 2, len(err)))
    for r in err:
        out.append("  - not scanned: %s (%s): %s" % (r["stop"], r["viewport"], r["error"][:100]))
    # axe
    rules = defaultdict(lambda: {"impact": "", "help": "", "nodes": 0, "stops": set(), "sample": ""})
    for r in ok:
        for v in r["axe"]["violations"]:
            x = rules[v["id"]]
            x["impact"], x["help"] = v["impact"], v["help"]
            x["nodes"] += v["count"]
            x["stops"].add(r["stop"])
            if not x["sample"]:
                x["sample"] = v["nodes"][0]["t"] + "  " + v["nodes"][0]["h"][:80]
    total_entries = sum(len(r["axe"]["violations"]) for r in ok)
    total_nodes = sum(v["count"] for r in ok for v in r["axe"]["violations"])
    out.append("")
    out.append("AXE: %d rule failures (a rule failing on one scan counts once), %d elements, %d different rules" % (total_entries, total_nodes, len(rules)))
    for k, x in sorted(rules.items(), key=lambda kv: -kv[1]["nodes"]):
        out.append("  - %s (%s): %s | %d elements | %d screens: %s | e.g. %s" % (k, x["impact"], x["help"], x["nodes"], len(x["stops"]), ", ".join(sorted(x["stops"]))[:160], x["sample"]))
    inc = defaultdict(int)
    for r in ok:
        for v in r["axe"]["incomplete"]:
            inc[v["id"]] += v["count"]
    out.append("AXE needs-review (axe could not decide; NOT counted as pass): " + ", ".join("%s x%d" % kv for kv in sorted(inc.items())))
    # scripted checks
    def collect(key, sub="bad"):
        res = []
        for r in ok:
            v = r.get(key)
            if v is None:
                continue
            bad = v if isinstance(v, list) else v.get(sub)
            if bad:
                res.append((r["stop"], r["viewport"], bad))
        return res
    for title, key, sub in (("elements without an accessible name", "names", "bad"), ("targets under 48 px", "targets", "bad"), ("toast / notice without a live region", "live", "bad"),
                            ("controls with no visible focus indicator (Tab walk)", "focus_problems", None), ("controls Tab never reached", "not_reached_by_tab", None),
                            ("state shown by colour alone (heuristic candidates)", "colour_only", "candidates")):
        res = collect(key, sub)
        out.append("")
        out.append("%s: %d scans affected" % (title.upper(), len(res)))
        for s, vp, bad in res:
            out.append("  - %s [%s]: %s" % (s, vp.split()[0], "; ".join(bad[:6])))
    out.append("")
    out.append("DIALOG BEHAVIOUR (keyboard only)")
    for r in ok:
        b = r.get("dialog_behaviour")
        if not b:
            continue
        fails = [k for k in ("focus_moved_in", "tab_stays_inside", "esc_closes", "focus_returns") if not b[k]]
        if "focus_returns" in fails and b.get("chained") and b.get("focus_after", "").startswith(("BUTTON", "A:", "MAIN")):
            fails.remove("focus_returns")        # opened from inside another dialog that closed: focus went back to a control, not lost
        out.append("  - %s [%s]: %s%s" % (r["stop"], r["viewport"].split()[0], ("ok" if not fails else "FAILS " + ", ".join(fails)) + " [Esc x%s, focus after: %s]" % (b.get("esc_presses"), b.get("focus_after")), " (Tab escaped to %s)" % b["escaped_to"] if b["escaped_to"] else ""))
    out.append("")
    out.append("MOTION with prefers-reduced-motion: reduce (running animations / animated elements / transitioned elements)")
    for r in ok:
        m = r.get("motion_reduce")
        if m and (m["running"] or m["animated"] or m["transitioned"]):
            out.append("  - %s [%s]: %s" % (r["stop"], r["viewport"].split()[0], m))
    out.append("")
    out.append("TEXT 200%% (clipped / unreachable / covered / sideways scroll)")
    for r in ok:
        z = r.get("zoom200")
        if z and (z["clipped"] or z["unreachable"] or z["covered"] or z["hscroll"]):
            out.append("  - %s [%s]: clipped %s | unreachable %s | covered %s | hscroll %s" % (r["stop"], r["viewport"].split()[0], z["clipped"][:3], z["unreachable"][:3], z["covered"][:3], z["hscroll"]))
    return "\n".join(out)


if __name__ == "__main__":
    print(summarise(sys.argv[1]))
