# Wording check: the 2 failing MCP prompts

From the 10-question MCP pilot (Gemini 3.5 Flash-Lite). Neither prompt is leading.

## T1-5: wording is partly to blame

> "How many Yemeni chidren have been DTP vaccinated at least once last year, in 2025?"

- Asks "how many" (a count), but the answer key is a percentage (49%).
- Asks for 2025, but Data Commons only goes up to 2022, so the model fell back to a different measure (three doses, 74%).
- Has a typo ("chidren").
- **Fix:** "What percentage of children in Yemen got at least one dose of the DTP vaccine in 2025?"
- Also worth checking with Anya: 49% for one dose seems low next to 74% for three doses.

## P2: wording is fine

> "We're planning vaccination outreach in Chad. According to UNICEF, what percentage of infants received all three doses of the DTP vaccine in 2023?"

- Clear and specific. The model found the right indicator right away.
- It failed because Data Commons only goes up to 2022 (60%), while UNICEF's 2023 figure is 67%. The answer was based on real data but out of date.
- **Fix:** none needed for the prompt.
