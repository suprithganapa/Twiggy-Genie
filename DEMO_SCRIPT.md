# Demo, about eight minutes

Open the app signed out. Set `LLM_MODE=hybrid` for quick replies. Have Mission Control in a second tab and a terminal with a token ready.

| # | Do | Say |
| --- | --- | --- |
| 1 | Type "something spicy, vegetarian, under ₹300, no peanuts" slowly. Continue as guest | Each limit appears as it is understood, and the dishes around the Genie change to fit. No model is called |
| 2 | Open "How Genie chose", then switch between universes | Four objectives over the same safe dishes, each proven optimal |
| 3 | "make it two", then "something less spicy" | Limits survive every change |
| 4 | "veg biryani for 12 people" | Bengaluru has none. It says so and offers the nearest real option |
| 5 | Open the Trust Passport, then **hold** to approve | The approval is a secret the server issued. The model cannot invent one |
| 6 | Watch tracking | Stored simulator events, labelled as simulated |
| 7 | Mission Control → "Try to break it": allergen, injection, replay | These call the real MCP endpoint |
| 8 | Order through MCP Inspector or Claude | Same tools, same rules, no special path |
| 9 | Voice: "Bhai kuch spicy veg mangwa de, 300 ke andar" | A bare "yes" never orders by voice |
| 10 | Together: share the link, set the table | Fair by construction: the worst-off person counts three times |
| 11 | Mission Control: evaluation | 40/40 in hybrid mode, by a judge that shares no code with the app. The first live run was 36 |

## Questions to expect

**Why is the confirmation id in code?** An instruction can be argued with; a missing 256-bit secret cannot. The server re-checks everything at placement, so a caller can only choose which valid preview to spend.

**When does it ask instead of act?** It acts with one usable constraint, because a draft costs nothing to change. It asks when there is nothing to go on, when a reference is ambiguous, or before discarding something you chose.

**How does the optimiser work?** Rules filter first. One dish is a sort; several dishes are a CP-SAT model with one kitchen and a budget. When nothing fits, it relaxes one limit at a time and reports the smallest change. Allergies are not on that list.

**Why not trust the model with safety?** It is probabilistic, and it reads text written by strangers. Here its whole output is a typed form.

**How is injection stopped?** The text is never sent. Eight real injected restaurants are in the tests.

**What does MCP add?** The web agent and Claude use one tool path, so there is one place to secure and test.

**How are users isolated?** Every query is scoped by the token's user. Ids sent by clients prove nothing.

**Tell me about a failure.** Use number 2 in [EVALUATION.md](EVALUATION.md): a reload dropped a peanut exclusion while every test was green. The fix moved limits from the conversation to the order.

**What does the model add if the grammar also scores 40/40?** Unusual language: 11 of 14 awkward phrasings instead of 4. It costs about a second a message, so `hybrid` uses it only when needed.

**What if the model is down or rate limited?** The grammar answers at once. Safety does not change, because it never depended on the model.

**What would you do next?** Test on unseen phrasings from real users, move rate limits to shared storage, and add out-of-band approval for external clients.
