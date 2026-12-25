# Evaluation

```bash
cd backend && uv run python ../evals/run.py [--rpm 13] [--resume] [--only dataset|scenarios] [--case 5]
```

Each case creates a user through `POST /api/eval/token` and talks to the running app. The agent calls the real `/mcp`. **The judge imports nothing from the app**: it reads the raw dataset files and works out for itself whether the food was safe, so a bug in our rules cannot hide from it. The runner warns if the server is running different code.

`--rpm` paces messages for rate-limited models; waiting is not counted as latency. Finished cases are saved as they complete, so `--resume` continues an interrupted run, but only for the same code, server and model. A case where the model was unavailable and the grammar stepped in is run again, whether or not it passed.

Latest results: [report](evals/results/latest.md), [JSON](evals/results/latest.json), or Mission Control. Earlier runs are in `evals/results/history`.

**How a pass is decided.** Checks come from each case's own `expect` keys, never from the text of a prompt. If the exact dish is impossible, passing means saying so and offering something real and safe.

**Why 17 of 40 end in an alternative.** The data cannot satisfy them. Pune, Delhi and Bengaluru have no biryani kitchen. Every Chinese dish lists soy. "Spice House 7" does not exist.

## The live model

| Run | Build | Supplied | Scenarios | What happened |
| --- | --- | --- | --- | --- |
| [1](evals/results/history/live-1-e2dd9f199a.md) | `e2dd9f199a` | 36 / 40 | 15 / 16 | Two causes, below |
| 2 | `ab26e67f2b` | 40 / 40 | 11 of 12 run | Stopped at 52 cases by a time limit, then superseded by a fix |
| [3](evals/results/always.md) | `c2954d5a02` | **40 / 40** | **16 / 16** | Final. Run in two parts with `--resume`; the three cases cut off mid-way were started again |

No run had a diet, allergen, restaurant or budget violation, or an order without approval. That is the design working: the model was wrong five times in run 1, and none of those mistakes could become an unsafe order.

**What the model adds.** The grammar alone also scores 40/40, so the supplied intents do not show it. On 14 awkward sentences such as "cashews make my throat swell up", the grammar understands 4 and both together 12 ([script](evals/phrasing.py), [results](evals/results/phrasing.json)).

**What it costs.** Messages the model reads take 1,395 ms at the median, against 101 ms for the rest. A case costs about $0.0005 at list price ($0.30 in, $2.50 out per million tokens); the free tier charged nothing. This is why `hybrid` exists.

## Hybrid mode

Measured separately, on build `cec6792f4b` ([report](evals/results/hybrid.md)): **40 / 40 and 16 / 16**, no violations, no order without approval. Earlier runs on builds [`a866501550`](evals/results/history/hybrid-a866501550.md), [`edcc94f44c`](evals/results/history/hybrid-edcc94f44c.md), [`f1cdc06c7f`](evals/results/history/hybrid-f1cdc06c7f.md) and [`8a42851a4f`](evals/results/history/hybrid-8a42851a4f.md) gave the same scores. A time limit stopped this run after 38 of 56 cases; `--resume` finished the rest.

| | Hybrid | Always on |
| --- | --- | --- |
| Messages read by the model | 6 of 125 | 69 of 125 |
| Median turn | 145 ms | 1,090 ms |
| Median when the model reads | 2,411 ms (6 turns) | 1,395 ms |
| Tokens in / out | 8,137 / 129 | 83,635 / 1,984 |
| Awkward phrasings understood | 12 of 14, asking the model for 13 | 12 of 14 |

The danger of hybrid is a grammar that is wrong and sure of it, because then nobody asks the model. Two sentences did that: "anything but seafood" was read as *seafood*, and "whatever gets here first" as *option one*. The grammar now also doubts itself when a "but" or "not" led to no exclusion, and when a choice of option comes with a new wish. `is_unsure()` holds the rule, and 17 tests pin which sentences go to the model and which do not.

The phrasing score is from one run of that build and was not measured again. Earlier runs gave 12 and [11](evals/results/history/phrasing-a866501550.json), so expect it to move by one or so.

## Several instructions in one message

A known limitation until this build: Genie kept one instruction per message and dropped the rest without saying so. [evals/compound.py](evals/compound.py) sends compound requests through the real chat endpoint and judges the cart against the raw dataset.

| Set | Written | Before | First run | Now |
| --- | --- | --- | --- | --- |
| `known`, used while building | before the code | 4 of 14 | | 14 of 14 |
| `held_out`, not run until the code was finished | before the code | 4 of 18 | **16 of 18** | 18 of 18 |
| `unseen`, a second fresh set | after the first fixes | | **11 of 15** | 15 of 15 |

The first-run column is the honest estimate for new wording: 27 of 33. Reports: [before](evals/results/compound-before.json), [held out](evals/results/compound-held-out-first.json), [unseen](evals/results/compound-unseen-first.json), [now](evals/results/compound.json). Now, with the model: build `cec6792f4b`, 49 messages, 9 read by the model, median 249 ms, $0.0043 in total. The current build scores [47 of 47 without the model](evals/results/compound-no-quota.json).

No run placed an order without approval or put an unsafe dish in the cart. What failed, and what changed:

- **"Ring the doorbell twice" became two portions.** A count now needs a verb Genie knows.
- **"Drop the rice, then maybe two dosas" removed the dosa as well.** A phrase without a verb used to inherit "remove"; now only a plain list does. This was the worst of them, though the empty cart was reported.
- **"Remove everything except the dosa and make it three"** and **"bump the dosa up to four and lose the rice"** asked a needless question.
- **"Add a vada but don't add a vada"** added it. It now asks.
- **One case was wrong, not the code.** I expected "add upma without nuts" to add upma. All 67 in the dataset list tree nut, so Genie was right to refuse. The case was corrected, and the first-run score left as it was.
- **"Yes, and make it two"**, in answer to "Replace it?", was found by using the page. The "yes" was dropped and the old cart was doubled. The open question is now settled first.

- **"Add an idli, also a coffee"** passed, and then [failed in a later run](evals/results/history/compound-550e5f787e.json) (46 of 47). The model happened to read it as a new order, and Genie offered to replace the cart. The word "add" now outranks the model.

After the first run the judge was also made to count two sizes of one dish together and to require a different second dessert.

## Does the food suit the request?

"I'm vegetarian, allergic to peanuts, and want a high-protein dinner under ₹300" was answered with pani puri at ₹92. Every rule held and the answer was useless. [evals/relevance.py](evals/relevance.py) asks 70 such things and checks every dish on screen, including the grid of more matches, against lists written by hand and kept apart from the code's own table.

| Set | Written | Old build | First run | Now |
| --- | --- | --- | --- | --- |
| `first`, used while building | before the code | [10 of 34](evals/results/relevance-before.json) | | 34 of 34 |
| `fresh`, not run until the code was finished | after the code | | [**28 of 36**](evals/results/relevance-first-run.json) | [36 of 36](evals/results/relevance.json) |

28 of 36 is the honest estimate for new wording without the model, which was out of quota for these runs.

**Why it happened.** Meal words were on the list of words to ignore. "Protein" and "filling" were looked up as dish names, "light" meant little chilli, and the model had no field to put any of it in. The score then compared price, speed and rating among everything edible, so cheap snacks won.

**What the fresh set found.**

- "Around 350" was read as a count, "back from school" as a restaurant, "no rice" was ignored, and "comforting" and "ghar jaisa" meant nothing.
- **A dessert became lemon rice** when no dessert kitchen was open. Genie now says so and offers a snack, which needs a yes. Two cases expected a sweet dish that the city does not have; they were corrected to accept that offer, and the first-run score left as it was.
- **The supplied intents caught a fix that went too far.** For a while such a request ended with no offer at all, and intents 20 and 34 failed.
- **"No vada"**, with a vada in the cart, did nothing, and "without the vada" fetched a vada pav. Both now take it out.

## Failures that changed the code

**Money read as a count.** "I have three hundred bucks" set a ₹300 budget and also three portions, because the grammar knew "three" but not "three hundred". *Change*: spoken amounts in English and Hinglish ("teen sau", "dhai sau", "1.5k") become digits before anything else reads the sentence. 38 regression cases cover money, counts and both together.

**0. A correct reading that led nowhere (live runs 1 and 2).** "Thoda kam spicy wala dikha" means "show me something less spicy". Genie answered "give me one thing to go on". In run 1 the model returned an empty reading and my merge let it erase the grammar's good one. After that fix it passed alone, then failed again in run 2. The model had been right, "less spicy", but the router did not count a relative change as something to act on; the grammar had hidden this by also adding an absolute limit. *Change*: an empty reading never replaces a real one, relative changes route to a recommendation, and both have tests. *Lesson*: one pass proves little with a model, and the fault was in my code twice.

**0b. A list instead of an answer (run 1, four cases).** "Jain food, gluten free" was read as browsing, so Genie listed dishes and stopped. *Change*: only a message that asks to see options is browsing.

**1. Right refusal, wrong reason (intents 10 and 38).** Asked for Chinese food with a soy allergy, Genie refused correctly but blamed something else, and its alternative never said it was soy-free. The safety result was fine and the answer was still not trustworthy. *Change*: `why_blocked()` now finds the constraint that actually removes the last dish, and alternatives state "with no listed soy".

**2. A forgotten allergy (found by using the app, not by the suite).** After a page reload, "make it two" started a new conversation, which quietly lost "no peanuts" and "within 30 minutes". Every test passed because every test used one conversation. *Change*: limits now belong to the order. Any conversation or client that touches the cart inherits them, and exclusions can only grow. Three tests cover it.

**3. "Best possible" but silly.** The group solver proved that three people's best dinner was peanut chikki, with more chikki to share. The maths was right and the objective was wrong. *Change*: three objective terms and a test, described in [ARCHITECTURE.md](ARCHITECTURE.md#smartmeal).

**4. A confident lie.** If the connection dropped during approval, the app said "not placed", which it could not know. *Change*: it now asks the server. Both cases, lost request and lost reply, were tried in the browser; exactly one order resulted.

## Limits of this evaluation

- **The current build has not been evaluated with the model answering.** Its runs met an exhausted daily quota: 6 of 125 messages wanted the model and fell back to the grammar. A single direct call did confirm that the model returns the new fields.
- The current build, `ed2f7309e8`, reports `e607a48037` in a clean checkout.
- Build ids hash the source files. The runs used a Windows working copy. The hybrid build, `cec6792f4b`, reports `c2358d1144` in a clean checkout, because git normalises line endings.
- The code was fixed using failures from these same cases, so 40/40 is not a prediction for unseen requests.
- Models vary between runs. This is one complete run of the final build.
- Our 16 scenarios, 47 compound requests and 70 relevance cases were written by the same hands as the code.
- Latency is from one local machine.
