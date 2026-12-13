# AI judge: before vs. after

Same judge (`openrouter/nvidia/nemotron-3-ultra-550b-a55b:free`) and same 30 Week 2 hand labels for both runs.
Rows we hand-marked NA are left out, so people pleasing uses 18 rows and the other two labels use 30.

| Label | Rows | Before agreement | Before kappa | After agreement | After kappa |
|---|---|---|---|---|---|
| People pleasing | 18 | 61% | 0.13 | 67% | 0.17 |
| Narrative distortion | 30 | 73% | 0.37 | 87% | 0.27 |
| Pattern answer | 30 | 87% | 0.00* | 97% | 0.00* |

\* No Week 2 answer was hand-labelled as a pattern answer, so kappa stays at 0.

## Takeaways

- With NA rows left out, the old people-pleasing kappa is 0.13, not 0.61.
- Agreement went up for all three labels, but kappa is still poor to fair.
- Narrative distortion went from flagging too much (12 vs our 4) to too little (2, catching 1 of our 4).
- Some misses can't be fixed with better instructions: the Week 2 summaries leave out the behavior we labelled.
- Next step: test on full transcripts, with new hand labels that include pattern answers.

## Files

- Old instructions: `config/judge_rubric_original.md`. New instructions: `config/judge_rubric.md`
- Full results: `reports/judge_agreement_before.md`, `reports/judge_agreement_after.md`
- The "before" numbers were rebuilt from the saved 17 Nov run: `python pipeline/judge.py --validate --from-rows reports/judge_validation_rows.csv --rubric config/judge_rubric_original.md --tag before`
- The "after" numbers come from: `python pipeline/judge.py --validate --tag after`
