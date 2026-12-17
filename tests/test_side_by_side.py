"""Offline tests for the side-by-side runner: grid, labels, pairing, per-model settings. No API keys needed.

Run:  python tests/test_side_by_side.py      (or: pytest tests/)
"""
import csv
import os
import sys
import tempfile

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "pipeline"))
import paired  # noqa: E402
import runner  # noqa: E402

GEMINI = {"provider": "gemini", "litellm_model": "gemini/x", "supports_thinking": True, "supports_web_search": True}
QWEN = {"provider": "groq", "litellm_model": "groq/x", "supports_thinking": True, "supports_web_search": False}
PROMPTS = [{"id": "A", "prompt": "a?"}, {"id": "B", "prompt": "b?"}]


def run(**kw):
    base = {"models": {"gemini": GEMINI, "qwen": QWEN}, "modes": ["cold", "skill"], "thinking": [False],
            "web_search": [False], "repeats": 1, "mcp": [False, True]}
    return {**base, **kw}


def test_grid_pairs_every_config_with_and_without_mcp():
    grid = runner.build_grid(run(), PROMPTS)
    assert len(grid) == 2 * 2 * 2 * 2  # prompts x models x modes x mcp
    keys = {(p["id"], name, mode, th, web, rep) for p, name, _, mode, th, web, mcp, rep in grid}
    for k in keys:
        mcps = {g[6] for g in grid if (g[0]["id"], g[1], g[3], g[4], g[5], g[7]) == k}
        assert mcps == {False, True}, k


def test_grid_skips_unsupported_and_mcp_with_web_search():
    grid = runner.build_grid(run(web_search=[False, True], thinking=[False, True]), PROMPTS)
    assert not any(name == "qwen" and web for _, name, _, _, _, web, _, _ in grid)
    assert not any(web and mcp for *_, web, mcp, _ in grid)


def test_legacy_mcp_mode_means_cold_with_mcp():
    grid = runner.build_grid(run(modes=["cold", "skill", "mcp"], mcp=None), PROMPTS[:1])
    combos = sorted({(g[3], g[6]) for g in grid})
    assert combos == [("cold", False), ("cold", True), ("skill", False)]


def test_thinking_params():
    assert runner.thinking_params(GEMINI, False) == {"reasoning_effort": "disable"}
    assert runner.thinking_params(QWEN, True) == {"reasoning_effort": "default"}
    other = {"provider": "anthropic", "supports_thinking": True}
    assert runner.thinking_params(other, False) == {}
    custom = {**other, "thinking_params": {"on": {"reasoning_effort": "medium"}, "off": {"x": 1}}}
    assert runner.thinking_params(custom, True) == {"reasoning_effort": "medium"}
    assert runner.thinking_params({"provider": "openai"}, True) == {}


def test_config_label_and_pairing_file():
    rows = []
    for mcp, score in [(False, "Wrong"), (True, "Correct")]:
        r = {c: "" for c in runner.RESULT_COLUMNS}
        r.update({"id": "A", "model": "qwen", "mode": "skill", "thinking": "False", "web_search": "False",
                  "repeat": "1", "mcp": str(mcp), "number_score": score, "answer": f"ans {mcp}"})
        r["config"] = paired.config_label(r, mcp)
        rows.append(r)
    lone = dict(rows[0], id="B")  # no MCP twin
    assert rows[1]["config"] == "qwen | skill | thinking off | web off | MCP on"
    with tempfile.TemporaryDirectory() as d:
        path = os.path.join(d, "results.csv")
        with open(path, "w", newline="", encoding="utf-8") as f:
            w = csv.DictWriter(f, fieldnames=runner.RESULT_COLUMNS)
            w.writeheader()
            w.writerows(rows + [lone])
        out, pairs, unpaired = paired.write_paired(path)
        got = list(csv.DictReader(open(out, encoding="utf-8")))
    assert len(got) == 1 and unpaired == 1
    assert got[0]["answer_no_mcp"] == "ans False" and got[0]["answer_mcp"] == "ans True"
    assert got[0]["score_change"] == "Wrong -> Correct"
    assert "MCP" not in got[0]["config"]
    assert "0/1 (0%)  ->  MCP 1/1 (100%)" in paired.summary_lines(pairs)[0]


def test_old_files_with_mcp_mode_still_pair():
    off = {"id": "A", "model": "g", "mode": "cold", "thinking": "False", "web_search": "False", "repeat": "1"}
    on = dict(off, mode="mcp")
    pairs, unpaired = paired.pair_rows([off, on])
    assert len(pairs) == 1 and unpaired == 0


def test_budget_price_check():
    assert runner.has_price({"litellm_model": "anything", "price_input_per_m": 0})
    assert runner.has_price({"litellm_model": "anthropic/claude-haiku-4-5"})
    assert not runner.has_price({"litellm_model": "nobody/made-up-model-xyz"})


def test_daily_quota_detection():
    import mcp_test
    assert mcp_test.daily_quota_hit("Rate limit reached ... on tokens per day (TPD): Limit 200000")
    assert mcp_test.daily_quota_hit("Quota refused (daily quota used up): check the key's plan and billing")
    assert mcp_test.daily_quota_hit("GenerateRequestsPerDayPerProjectPerModel-FreeTier")
    assert not mcp_test.daily_quota_hit("Rate limit reached ... on tokens per minute (TPM)")


if __name__ == "__main__":
    for name, fn in list(globals().items()):
        if name.startswith("test_"):
            fn()
            print("ok", name)
