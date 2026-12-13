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
