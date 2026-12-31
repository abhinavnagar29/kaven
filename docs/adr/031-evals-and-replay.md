# ADR 031: Measure the agent on tasks with hidden tests, and replay recordings

Status: accepted, 2026-12-31.

## Decision

- 38 tasks: 20 broken projects, 10 everyday jobs, and 8 broken projects written after the agent was last tuned.
- Each coding task has a test the agent sees and one it does not. Each also has a reference fix, and `check` proves that the task fails without it and passes with it.
- Every model and tool call is recorded. `replay` runs the loop against a recording without a model and reports the first call that differs.
- `compare` lists what was fixed and what broke, with an exact McNemar test, because 3 more passes out of 30 can be luck.

## Why

Without the hidden tests, solutions that only satisfy the visible one would have counted as solved. Without the fresh tasks, tuning on the other 30 could be mistaken for progress.

## Tried and dropped

Making the agent try edge cases of its own before it may finish. It sounded right, since most remaining failures pass the visible test only. On the first 18 tasks it solved 14 where the loop without it solved 15, in twice the time: it repaired code that was already correct.

## Limits

One run per task and model. The intervals are wide and are printed with every score.

## Repeated runs for confidence

Each task can be run several times (`--repeat N`, different seeds). The fresh 8 at 5 runs give mean 5.4/8 (27/40, 95% CI 52–80%): 5 tasks pass every run, 1 is flaky, 2 never pass. Reporting the average and the spread, not a lucky single run, is the honest number.
- In the public copy the owner's name and places were replaced after the runs. The recorded answers are unchanged; the fingerprints of the prompts were renewed.
