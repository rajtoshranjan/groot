# Phase 1: Claude or GPT?

`scope.md` says to pick the model by running your own 10 questions on both.
`groot bakeoff` does that against the same tools and rulebook, and writes a
report you grade by hand.

## Run it

```sh
export OPENAI_API_KEY=...              # alongside `ant auth login` for Claude
echo 'GROOT_OPENAI_MODEL=<model id>' >> .env
uv run groot bakeoff ~/.groot/questions.txt --providers anthropic,openai
```

`questions.txt` holds one question per line; lines starting with `#` are
skipped. Include the edge cases from the Phase 1 done line: "tomorrow" asked
just after midnight IST, "am I free Thursday 3–5", "next meeting with X".

The report lands in `~/.groot/bakeoff-<date>.md` with every answer, its
latency, tokens and tools. Write a grade under each one. Runs are not logged in
the request log, and any write a model proposes goes to a throwaway store, so
nothing can run.

## Decide

Keep the model with more correct answers. On a tie, keep the cheaper or faster
one. Set `GROOT_LLM_PROVIDER` to the winner; the other adapter can stay.
