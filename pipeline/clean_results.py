"""Write a tidy copy of a results.csv for reading in Numbers or Excel.

results.csv stays untouched (the scorer needs the raw answers). The clean copy,
results_clean.csv, keeps only the useful columns, adds the question text,
strips Markdown (**bold**, bullets, headings) and puts each answer on one line.

The runner calls this automatically. To redo it by hand (e.g. after scoring):
    python pipeline/clean_results.py results/demo/results.csv
"""
import csv
import re
import sys
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parent.parent

# (column in results.csv, header in the clean file)
COLUMNS = [
    ("id", "ID"),
    ("question", "Question"),
    ("model", "Model"),
    ("mode", "Mode"),
    ("thinking", "Thinking"),
    ("web_search", "Web search"),
    ("mcp", "MCP"),
    ("n_tool_calls", "MCP tool calls"),
    ("answer", "Answer"),
    ("headline_number", "Number given"),
    ("year_given", "Year given"),
    ("number_score", "Score"),
    ("year_score", "Year score"),
    ("source_score", "Source score"),
    ("input_tokens", "Input tokens"),
    ("output_tokens", "Output tokens"),
    ("seconds", "Seconds"),
    ("cost", "Cost (USD)"),
]


def load_questions():
    questions = {}
    paths = sorted((REPO_ROOT / "config" / "runs").glob("*prompts*.csv")) + \
        sorted((REPO_ROOT / "prompts").glob("*.csv"))
    for path in paths:
        with open(path, newline="", encoding="utf-8-sig") as f:
            for row in csv.DictReader(f):
                if row.get("id") and row.get("prompt"):
                    questions.setdefault(row["id"], row["prompt"])
    return questions


def plain_text(text):
    text = re.sub(r"^\s*#+\s*", "", text, flags=re.M)          # headings
    text = re.sub(r"^\s*([*\-•]|\d+\.)\s+", "", text, flags=re.M)  # bullets / numbered lists
    text = re.sub(r"[*#`]|__", "", text)                       # every *, #, ` and __ anywhere
    return " ".join(text.split())                               # one line, single spaces


def round_number(value, places):
    try:
        return f"{float(value):.{places}f}"
    except (TypeError, ValueError):
        return value or ""


def write_clean(results_path):
    results_path = Path(results_path)
    with open(results_path, newline="", encoding="utf-8") as f:
        rows = list(csv.DictReader(f))
    questions = load_questions()

    out_path = results_path.with_name("results_clean.csv")
    with open(out_path, "w", newline="", encoding="utf-8-sig") as f:  # -sig so Excel reads UTF-8
        writer = csv.writer(f)
        writer.writerow([header for _, header in COLUMNS])
        for r in rows:
            r = dict(r, question=questions.get(r["id"], ""),
                     answer=plain_text(r.get("answer", "")),
                     seconds=round_number(r.get("seconds"), 1),
                     cost=round_number(r.get("cost"), 4))
            writer.writerow([r.get(col, "") for col, _ in COLUMNS])
    return out_path


if __name__ == "__main__":
    path = write_clean(sys.argv[1] if len(sys.argv) > 1 else "results/demo/results.csv")
    print(f"Wrote {path}")
