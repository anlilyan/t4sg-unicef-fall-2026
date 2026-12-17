# t4sg-unicef-fall-2026

Testing whether AI chatbots give accurate UNICEF statistics, compared against official UN/UNICEF data as the truth.

## Folders
- `prompts/` – questions asked to models
- `data/` – data from the UNICEF SDMX API
- `pipeline/` – code that runs the tests
- `results/` – model answers and scoring
- `notes/` – meeting notes, hypotheses, findings

## Prompts and modes

**Files**
- [`prompts/prompts.csv`](prompts/prompts.csv): 30 original questions
- [`prompts/new_prompts.csv`](prompts/new_prompts.csv): 18 paired questions (each `_A`/`_B` pair differs in one wording choice)
- [`skills/unicef_skill.md`](skills/unicef_skill.md): the UNICEF guide used in skill mode

**Adding a question:** add a row with a unique `id` (e.g. `S10_A`), the `prompt`, and these fields:
- `user_type`: `Naive public`, `Policy analyst`, or `Academic researcher`
- `indicator`, `country`, `year`, plus their codes
- `leading`: `Leading` or `Neutral`
- `style` (`vague`/`specific`), `wording` (`everyday`/`technical`), `detail` (`simple`/`detailed`)

Then add an answer key row so it can be scored.

**Modes**
- **Cold:** just the question.
- **Skill:** the question plus our UNICEF guide.
- **MCP:** the model can look up data in Data Commons.

## Running the benchmark

*Setup (installing, adding keys, adding a model) is in the setup section. This section covers choosing settings and running.*

### One command

```bash
python pipeline/run_all.py config/runs/side_by_side.yaml            # every prompt, with and without MCP
python pipeline/run_all.py config/runs/side_by_side.yaml --limit 2  # quick test: first 2 prompts only
```

`run_all.py` does four steps: build the answer key (if missing), ask the models, score the answers, and draw the report. Useful flags:

| Flag | What it does |
|---|---|
| `--limit N` | Only the first N prompts. Use it to check a new config before a full run. |
| `--skip-ask` | Don't call any model; rescore and redraw the report from the saved answers. |
| `--refresh-key` | Rebuild `data/answer_key.csv` from the UNICEF and Data Commons APIs. |
| `--check-links` | Also test that links cited in answers open. |

### Choosing settings: the run file

Each run is one YAML file in `config/runs/`. The runner asks every model every prompt in every combination of the lists below, skipping settings a model doesn't support.

| Key | Meaning |
|---|---|
| `run_name` | Results go to `results/<run_name>/`. A new name keeps earlier results. |
| `models` | One entry per model. `litellm_model` is `provider/model-name`. See the setup section for the other fields. |
| `prompts` | Prompt CSV files to ask. |
| `modes` | `cold` = the bare question. `skill` = the question plus `skill_file` (our guide to using UNICEF data). |
| `mcp` | `[false, true]` asks every question without and with the Data Commons MCP tools, so the two can be compared line by line. `[false]` turns MCP off. |
| `thinking` | `[false]`, `[true]` or both. |
| `web_search` | `[false]`, `[true]` or both. Web search runs only without MCP (the two tools don't mix in one request). |
| `repeats` | How many times to ask each question (to measure consistency). |
| `budget_usd` | The run stops once this many dollars are spent. A model can also have its own `budget_usd`. |

Optional per-model fields:

| Field | Meaning |
|---|---|
| `price_input_per_m`, `price_output_per_m` | USD per million tokens. Leave out to use litellm's price table. The runner refuses to start if neither gives a price, so the budget cap always works. |
| `price_per_web_search` | USD per web search, added to the cost of answers that searched. |
| `thinking_params` | Exact settings for thinking `on` and `off`, when the default switch doesn't fit the model. |
| `mcp_result_chars` | How much of each MCP tool result is sent back to the model (default 8000). Lower it for keys with a small per-minute token limit. |
| `budget_usd` | Per-model spending cap. |

### What a run writes (`results/<run_name>/`)

| File | Contents |
|---|---|
| `results.csv` | One row per answer, labelled with its full configuration: `model`, `mode` (cold or skill), `thinking`, `web_search`, `mcp`, and a one-line `config` such as `qwen \| skill \| thinking off \| web off \| MCP on`. Scores are added by `scorer.py`. |
| `paired.csv` | The side-by-side file: one row per question and configuration, with the answer, score, tokens and cost **without MCP** next to the same **with MCP**, plus `score_change` (e.g. `Wrong -> Correct`). |
| `mcp_log.jsonl` | Every MCP tool call, one answer per line: which tool, the arguments it sent (indicator, place, year), the full result, and errors. Use it to check why an MCP answer went wrong. |
| `results_clean.csv` | An easy-to-read copy for Excel or Numbers. |
| `errors.csv`, `log.txt` | Calls that failed, and retries. |
| `report/summary.md` | Charts and tables (see the report section). |

At the end, the runner prints the share scored Correct without vs. with MCP for each model and mode, on the same questions.

### MCP runs

- MCP runs need `DC_API_KEY` in `.env` (free: https://apikeys.datacommons.org).
- Before asking any model, the runner checks that the Data Commons server answers with HTTP 200. It retries a few times while the server warms up, then stops with a clear message if it still fails, so a cold server never shows up as wrong answers.
- Costs include every turn of the tool loop. Tool results sent back to the model count as input tokens, so MCP answers usually cost more than plain ones.
- A model gets at most 8 rounds of tool calls. If it is still calling tools on the last round, it is told to answer with the data it has, and `mcp_log.jsonl` marks that answer `forced_final_answer: true`. Count these when judging MCP behaviour.
- Free keys have small limits. On the free Groq key, Qwen allows 7,000 input and 1,000 output tokens a minute and 200,000 tokens a day. One MCP answer uses about 25,000 tokens, so a full MCP run on Qwen takes several days of quota. The config sets `mcp_result_chars: 3000` and `max_tokens: 1000` so each request fits. If a key's daily quota runs out, the runner skips that model's remaining calls and says so; rerun the next day.
