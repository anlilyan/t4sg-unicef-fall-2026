# Running the paid models (for UNICEF)

This runs every prompt on four paid models (Claude Haiku 4.5, Claude Haiku 5.5, GPT-5 mini and Gemini 3.5 Flash), in cold and skill mode, each **without and with** the Data Commons MCP tools. The result is one file that puts each answer without MCP next to the same answer with MCP.

## 1. Install (once)

```bash
git clone https://github.com/leeeeeleeeee/t4sg-unicef-fall-2026.git
cd t4sg-unicef-fall-2026
python -m venv .venv && source .venv/bin/activate     # Windows: .venv\Scripts\activate
pip install -r requirements-kleef.txt
```

## 2. Add your keys

Copy `.env.example` to `.env` and fill in:

| Key | Where to get it |
|---|---|
| `ANTHROPIC_API_KEY` | console.anthropic.com |
| `OPENAI_API_KEY` | platform.openai.com |
| `GEMINI_API_KEY` | aistudio.google.com (a paid / billing-enabled key) |
| `DC_API_KEY` | apikeys.datacommons.org (free; needed for the MCP runs) |

`.env` stays on your machine; git ignores it. To skip a provider, delete its model from `config/runs/unicef_paid.yaml`.

## 3. Quick test (a few cents)

```bash
python pipeline/run_all.py config/runs/unicef_paid.yaml --limit 2
```

This asks the first 2 prompts in every configuration. Check that it ends with `0 calls failed` and that `results/unicef_paid/paired.csv` has rows. If the MCP check fails, wait a few minutes and rerun: the Data Commons server is sometimes slow to start.

## 4. Full run

```bash
python pipeline/run_all.py config/runs/unicef_paid.yaml
```

That is 288 calls (18 prompts × 4 models × cold/skill × without/with MCP). The budget caps are about $100 per API: $50 for each Haiku model (sharing Anthropic's $100), $100 for GPT-5 mini, $100 for Gemini, and $300 overall. At list prices the full run should cost far less than that. Each model stops on its own once it reaches its cap, and the run prints what each model spent.

## 5. What to send back

Please zip and send the folder `results/unicef_paid/`. The most useful files are:

- `paired.csv`: each question without vs. with MCP, side by side, with scores and costs
- `mcp_log.jsonl`: every MCP tool call (tool, arguments, full result), so we can trace any MCP failure
- `report/summary.md` and its charts
- `results.csv`: all answers with their full configuration and scores

## Changing settings

Everything is in `config/runs/unicef_paid.yaml`:

- **Add a model**: copy an entry and change `litellm_model` (`provider/model-name`).
- **Thinking on/off**: change `thinking: [false]` to `thinking: [false, true]`.
- **Web search**: `web_search: [false, true]` (runs without MCP only).
- **Budget**: `budget_usd` on each model, and the overall `budget_usd` at the bottom.
