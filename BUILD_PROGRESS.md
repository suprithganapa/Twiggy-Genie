# Build progress

Updated 25 December 2026.

| Phase | State | Evidence |
| --- | --- | --- |
| 1 Data, auth, commerce | Done | 120 restaurants and 3,000 dishes loaded with original ids |
| 2 MCP contract | Done | Official SDK client in tests; MCP Inspector 2.20.0 listed and called tools |
| 3 Genie Shield | Done | Expiry, replay, mutation, cross-user, race and injection tests |
| 4 Agent | Done | Multi-turn and Hinglish tests; live with `gemini-3.5-flash-lite` |
| 5 Optimiser | Done | Compared with brute force on real dishes |
| 6 Frontend | Done | Main flows used in a browser, desktop and mobile, both themes |
| 7 Tracking, GlassBox, Mission Control | Done | Eight live attacks |
| 8 Voice, memory | Done, with a gap | Typed Hinglish checked in voice mode; **a real microphone was not** |
| 9 Groups, constellation | Done | Four-person table; group order placed and tracked |
| 10 Evaluation, docs | Done | 40/40 and 16/16 in hybrid and always-on modes, after a first live run of 36/40; every mandatory item checked by `evals/requirements.py`; 47/47 compound requests after first runs of 16/18 and 11/15; 414 tests |
| 11 Experience refinement | Done | Every screen checked at phone, tablet and desktop size in both themes: no overflow, no contrast failure, no unnamed control. Ordering done by keyboard alone; reduced motion, lost connection and stale-build recovery tried |
| 12 Relevance and choice | Done | 70 conversational requests: 10 of 34 before the work, 28 of 36 on the first run of a fresh set, all after fixes. More matches used in a browser in both themes and at phone size |

## Not done

- **An evaluation of the current build with the model answering**: the free daily quota was used up. Run `evals/run.py`, `compound.py` and `relevance.py` with `--rpm 13`.
- **Deployment**: rehearsed locally and documented in [DEPLOYMENT.md](DEPLOYMENT.md); the owner deploys. The repository is public.
- **Real clients other than Inspector** (Claude, Cursor): configured in the README, not tried.
- **Screen reader** pass by a person.

## Decisions

| Decision | Reason |
| --- | --- |
| `is_open` decides, listed hours warn | Intents carry no time, and strict hours would make results depend on when they run |
| Over profile budget → second approval; over a stated limit → refused | A habit is softer than an instruction |
| Descriptions never leave the database layer | Cannot be bypassed by new wording |
| Limits attach to the cart | A reload once dropped an allergy exclusion |
| Final palettes replaced Ember Intelligence | Owner's art direction; four values adjusted for AA |
| Challenge files stay out of git | No redistribution terms are stated; a script fetches and verifies the dataset |
| Model for meaning, either reader for limits | A model may misread taste, but must not lose a limit |
| Food photos are matched by kind and captioned as illustrations; 16 of 46 dish names get a drawn plate | The dataset has no pictures. Replaces "raw spices only", at the owner's request |
| Technical detail is folded away while ordering | Customers see plain sentences; evaluators open the trace or Mission Control |
| Suitability is a filter before the score, from a table of judgements | A cheap snack must not win a dinner; the dataset has no nutrition figures to compute from |
| Paging and sorting bypass the agent | They need no language, and cost nothing |
| Hold to approve, with a two-click alternative | Deliberate, and usable without holding |

## Fixed during the live-model run

Tests would have used the real key once `.env` existed · rate limits were retried at once · the report named a retired model · empty readings erased good ones · "less spicy" led nowhere · strict MCP clients saw a schema error instead of our refusal reason.

## Fixed during the interface review

"Yes, replace it" not understood · wrong claim after a lost connection · dessert-only group dinners · seat at a table surviving sign-out · voice transcript overlapping the reply · cramped mobile suggestions · a crash when the pointer type changed (a hook behind `&&`; CI now lints for this).

## Fixed during the experience refinement

Blank page when a tab outlived a rebuild · slow model replies looked stuck · a long reply opened at its end instead of its start · constellation off-centre on phones · small touch targets.

## Fixed during stabilisation

Second and later instructions in a message were dropped silently · a later limit could discard dishes added by hand (the check compared an object with itself) · "yes, and make it two" lost its "yes" · refusals said "on your allergen list" for something excluded only in this order · a dead-end suggestion to order food no menu sells.

## Fixed during the deployment rehearsal

Every open chat or group table kept a database connection: with 40 chats at once 30 failed, and 30 open tables stopped the health check · a forged header avoided every per-address limit · no ceiling on model calls · CI failed in its clean-up step because the test server was left running · on a serverless database, polling each second would have used the free month in about 16 days, so the simulator now sleeps until an order needs it.

## Fixed for relevance and choice

Meal and nutrition words were thrown away · cheap snacks won dinners · one answer where dozens fitted · "no rice" ignored · "no vada" left the vada in the cart · "around 350" read as a count · every search loaded a city's whole menu from the database, descriptions included · with the model's daily quota gone, a request was still wasted on it every two minutes.
