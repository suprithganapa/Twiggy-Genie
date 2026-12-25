# AI usage log

This project was built with heavy AI assistance. This log says what the AI did, what the author did, and how the result was checked. Prompts are summarised, not quoted. Times are IST, taken from the session record and Git.

## Summary

| | |
| --- | --- |
| Development assistant | Claude Code with Claude Opus 5.6 (`claude-opus-5-6`), one session on 25 December 2026, from 12:39 |
| Written by the assistant | The application code, tests, evaluation scripts and cases, and documentation, including this log |
| Directed by the author | Product brief, feature list, technology choices, safety rules, art direction, priorities and approvals |
| Model inside the product | `gemini-3.5-flash-lite`, which reads unclear messages. It is part of the app and wrote none of the code |
| Not made by AI | The dataset (from the organisers) and the photographs ([credits](frontend/src/assets/CREDITS.md)) |

## Log

| When | Author asked for | Assistant did | Checked by | Commit |
| --- | --- | --- | --- | --- |
| 12:39 | Build the platform from a detailed written brief | Read the dataset and problem statement, planned, and built the backend, MCP server, safety engine, agent, optimiser, web app and group orders | Automated tests, a real MCP client, browser use | `a9d4952` |
| 14:00 | Connect the live model; keep the API key private | Ran the live evaluation. The first run scored 36/40; fixed the causes and ran it again | Evaluation reports in `evals/results` | `a9d4952` |
| 14:47 to 15:16 | A local commit without challenge files or private notes, under the author's GitHub identity | Made the first commit, then amended it four times before anything was published | Scan of the full history | `a9d4952` |
| 15:20 | A final design and experience pass | Reworked the screens, added licensed photographs and two public read-only endpoints | Browser checks at several sizes in both themes | `8dac3bf` |
| 16:05 | Fix messages that hold several instructions; a last production check | Wrote test cases first, recorded the failing baseline, rebuilt the handling | 328 tests, 47 compound cases, fresh clone and image | `1c905b4` |
| 17:09 | The author takes over all commits and pushes; keep an AI usage log | Wrote this log | Compared with the session record and Git | `d9442f6`, by the author |
| 17:16 | A production readiness audit for Railway, with fixes for real blockers | Rehearsed the image behind HTTPS, fixed what broke, wrote [DEPLOYMENT.md](DEPLOYMENT.md) | 333 tests, requirements audit over HTTPS, load probes, two secret scanners | by the author |
| 17:54 | Move the plan to free hosting: Render and Neon | Read both hosts' limits, stopped idle database use, rehearsed at 0.1 CPU, rewrote [DEPLOYMENT.md](DEPLOYMENT.md) | 336 tests, 40/40 and 16/16, 47/47, requirements audit over HTTPS at 0.1 CPU | `bde80ba`, by the author |
| 19:13 | Recommend food that suits the request, and offer more choice, with the causes found first | Wrote test requests and recorded the old build's score, added the suitability table, the filter, "more matches" and a menu cache | 414 tests, 40/40 and 16/16, 47/47, 70/70 after a first run of 28/36, all without the model; browser checks in both themes; load at 0.1 CPU | by the author |

The AI ran every commit up to `1c905b4`, at the author's request, and each carries a `Co-Authored-By: Claude` line. Because `a9d4952` was amended, its author time (14:52) is earlier than its commit time (15:16). Later commits are made by the author, and may still contain AI-written code; this log will say so.

## Where the AI was wrong

- The model's empty reading erased the grammar's correct one, twice.
- It dropped the second instruction in a message without saying so. This was first listed as a limitation, then fixed when the author asked.
- One of its own evaluation cases expected an unsafe dish. The case was corrected and the original score kept.

More in [EVALUATION.md](EVALUATION.md#failures-that-changed-the-code).

## Limits of these checks

The same assistant wrote the code, the tests and most evaluation cases, so passing them is not an independent review. The 40 supplied intents come from the organisers. The author's own code review is not recorded here until it happens.
