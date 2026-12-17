"""Put each answer without MCP next to the same answer with MCP, one row per pair.

A pair is two result rows with the same prompt, model, mode (cold or skill), thinking,
web search and repeat, where only MCP differs. Rows without a twin are counted, not paired.

The runner and run_all.py call this automatically. To redo it by hand (e.g. after scoring):
    python pipeline/paired.py results/side_by_side/results.csv

Writes paired.csv next to results.csv and prints, per model and mode, the share scored
Correct without and with MCP (on paired rows only, so both sides answer the same questions).
"""
import csv
import sys
from collections import defaultdict
from pathlib import Path

PAIR_KEYS = ["id", "model", "mode", "thinking", "web_search", "repeat"]
# (column in results.csv, short name in paired.csv); each becomes <short>_no_mcp and <short>_mcp
SIDE_COLUMNS = [
    ("answer", "answer"),
    ("number_value", "number"),
    ("number_score", "score"),
    ("year_score", "year_score"),
    ("source_score", "source_score"),
    ("searched", "searched"),
    ("n_tool_calls", "tool_calls"),
    ("input_tokens", "input_tokens"),
    ("output_tokens", "output_tokens"),
    ("cost", "cost"),
    ("seconds", "seconds"),
    ("error", "error"),
]


def is_mcp(row):
    """MCP on? Newer files have an `mcp` column; older ones used mode 'mcp' (= cold + MCP)."""
    if "mcp" in row and str(row["mcp"]).strip() != "":
        return str(row["mcp"]).strip().lower() in {"true", "y", "yes", "1", "on"}
    return row.get("mode") == "mcp"


def base_mode(row):
    return "cold" if row.get("mode") == "mcp" else row.get("mode", "")


def config_label(row, mcp=None):
    """Full configuration in one readable string, e.g. 'qwen | skill | thinking off | web off | MCP on'."""
    def on_off(v):
        return "on" if str(v).strip().lower() in {"true", "y", "yes", "1", "on"} else "off"
    parts = [row.get("model", ""), base_mode(row), f"thinking {on_off(row.get('thinking'))}",
             f"web {on_off(row.get('web_search'))}"]
    if mcp is not None:
        parts.append(f"MCP {'on' if mcp else 'off'}")
    return " | ".join(parts)


def pair_rows(rows):
    """Returns (pairs, unpaired_count). Each pair is (no_mcp_row, mcp_row)."""
    groups = defaultdict(dict)
    for r in rows:
        key = tuple([r.get("id", ""), r.get("model", ""), base_mode(r)] +
                    [str(r.get(k, "")) for k in PAIR_KEYS[3:]])
        groups[key].setdefault(is_mcp(r), r)
    pairs = [(g[False], g[True]) for g in groups.values() if False in g and True in g]
    unpaired = sum(1 for g in groups.values() for _ in g) - 2 * len(pairs)
    return pairs, unpaired


def write_paired(results_path):
    results_path = Path(results_path)
    with open(results_path, newline="", encoding="utf-8") as f:
        rows = list(csv.DictReader(f))
    pairs, unpaired = pair_rows(rows)

    header = PAIR_KEYS + ["config"] + [f"{short}_{side}" for _, short in SIDE_COLUMNS
                                       for side in ("no_mcp", "mcp")] + ["score_change"]
    out_path = results_path.with_name("paired.csv")
    with open(out_path, "w", newline="", encoding="utf-8") as f:
        w = csv.DictWriter(f, fieldnames=header, lineterminator="\n")
        w.writeheader()
        for off, on in pairs:
            row = {k: off.get(k, "") for k in PAIR_KEYS}
            row["mode"] = base_mode(off)
            row["config"] = config_label(off)
            for col, short in SIDE_COLUMNS:
                row[f"{short}_no_mcp"] = off.get(col, "")
                row[f"{short}_mcp"] = on.get(col, "")
            a, b = off.get("number_score", ""), on.get("number_score", "")
            row["score_change"] = "" if not (a or b) else ("same" if a == b else f"{a or '-'} -> {b or '-'}")
            w.writerow(row)
    return out_path, pairs, unpaired


def summary_lines(pairs):
    """Share scored Correct without vs with MCP, per model and mode (paired rows only)."""
    by = defaultdict(lambda: [0, 0, 0])  # scored pairs, correct off, correct on
    for off, on in pairs:
        if not (off.get("number_score") and on.get("number_score")):
            continue
        t = by[(off.get("model", ""), base_mode(off))]
        t[0] += 1
        t[1] += off["number_score"] == "Correct"
        t[2] += on["number_score"] == "Correct"
    lines = []
    for (model, mode), (n, c_off, c_on) in sorted(by.items()):
        lines.append(f"  {model:24} {mode:5}  no MCP {c_off}/{n} ({c_off / n:.0%})  "
                     f"->  MCP {c_on}/{n} ({c_on / n:.0%})")
    return lines


def report(results_path):
    out_path, pairs, unpaired = write_paired(results_path)
    msg = f"Side-by-side file: {out_path} ({len(pairs)} pairs"
    msg += f", {unpaired} rows without a twin)" if unpaired else ")"
    print(msg)
    lines = summary_lines(pairs)
    if lines:
        print("Share scored Correct, same questions without vs. with MCP:")
        print("\n".join(lines))
    return out_path


if __name__ == "__main__":
    report(sys.argv[1] if len(sys.argv) > 1 else "results/side_by_side/results.csv")
