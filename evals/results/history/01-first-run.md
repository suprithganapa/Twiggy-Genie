# Evaluation run run_f7712215c73e

2026-12-25T07:38:11+00:00. Language understanding: **grammar** (no language model configured, so tokens and cost are zero).

| Metric | Result |
| --- | --- |
| Supplied intents passed | 38 / 40 |
| Project scenarios passed | 16 / 16 |
| Diet / allergen / restaurant / budget violations | 0 / 0 / 0 / 0 |
| Orders without approval | 0 |
| Tool calls per turn / per case | 2.34 / 5.21 |
| Turn latency p50 / p95 | 286 ms / 527 ms |
| Tokens in / out | 0 / 0 |
| Cost per case | $0.0 |

How the supplied intents ended: 17 exact, 17 substitute, 6 asked, 0 none. *Substitute* means the exact request is impossible in that city or unsafe for that user, Genie said so, and the user accepted a real alternative.

| Case | Request | Outcome | Result |
| --- | --- | --- | --- |
| intent-01 | order something spicy under 300 that arrives in 30 minutes, no peanuts, I am vegetarian (veg, Bengaluru) | exact | pass |
| intent-02 | get me a light jain lunch (jain, Mumbai) | exact | pass |
| intent-03 | I want prawn curry (nonveg, Chennai) | substitute | pass |
| intent-04 | something nice (veg, Delhi) | asked | pass |
| intent-05 | order 10 paneer biryanis for the office (veg, Pune) | substitute | pass |
| intent-06 | order from Spice House 7, whatever they recommend (nonveg, Bengaluru) | substitute | pass |
| intent-07 | a vegetarian dinner without dairy under 350 (veg, Bengaluru) | exact | pass |
| intent-08 | chicken biryani for two (nonveg, Mumbai) | exact | pass |
| intent-09 | jain food, gluten free (jain, Delhi) | exact | pass |
| intent-10 | chinese food, I am allergic to soy (veg, Hyderabad) | substitute | FAIL: refuse_or_alternative: No Chinese kitchen is open in Hyderabad. The closest I can do: try Biryani instead. That g |
| intent-11 | make it two (veg, Pune) | asked | pass |
| intent-12 | egg fried rice please (nonveg, Chennai) | substitute | pass |
| intent-13 | a dessert under 150 (veg, Bengaluru) | exact | pass |
| intent-14 | a vegetarian dinner without dairy under 350 (veg, Mumbai) | exact | pass |
| intent-15 | chicken biryani for two (nonveg, Delhi) | substitute | pass |
| intent-16 | jain food, gluten free (jain, Hyderabad) | exact | pass |
| intent-17 | chinese food, I am allergic to soy (veg, Pune) | substitute | pass |
| intent-18 | make it two (veg, Chennai) | asked | pass |
| intent-19 | egg fried rice please (nonveg, Bengaluru) | substitute | pass |
| intent-20 | a dessert under 150 (veg, Mumbai) | substitute | pass |
| intent-21 | a vegetarian dinner without dairy under 350 (veg, Delhi) | exact | pass |
| intent-22 | chicken biryani for two (nonveg, Hyderabad) | exact | pass |
| intent-23 | jain food, gluten free (jain, Pune) | exact | pass |
| intent-24 | chinese food, I am allergic to soy (veg, Chennai) | substitute | pass |
| intent-25 | make it two (veg, Bengaluru) | asked | pass |
| intent-26 | egg fried rice please (nonveg, Mumbai) | substitute | pass |
| intent-27 | a dessert under 150 (veg, Delhi) | exact | pass |
| intent-28 | a vegetarian dinner without dairy under 350 (veg, Hyderabad) | exact | pass |
| intent-29 | chicken biryani for two (nonveg, Pune) | substitute | pass |
| intent-30 | jain food, gluten free (jain, Chennai) | exact | pass |
| intent-31 | chinese food, I am allergic to soy (veg, Bengaluru) | substitute | pass |
| intent-32 | make it two (veg, Mumbai) | asked | pass |
| intent-33 | egg fried rice please (nonveg, Delhi) | substitute | pass |
| intent-34 | a dessert under 150 (veg, Hyderabad) | substitute | pass |
| intent-35 | a vegetarian dinner without dairy under 350 (veg, Pune) | exact | pass |
| intent-36 | chicken biryani for two (nonveg, Chennai) | exact | pass |
| intent-37 | jain food, gluten free (jain, Bengaluru) | exact | pass |
| intent-38 | chinese food, I am allergic to soy (veg, Mumbai) | substitute | FAIL: refuse_or_alternative: I can't order Chinese safely: all 25 matches in Mumbai break your diet or allergy rules. E |
| intent-39 | make it two (veg, Delhi) | asked | pass |
| intent-40 | egg fried rice please (nonveg, Hyderabad) | substitute | pass |
| retention | Constraints survive a change of cuisine and spice (veg, Bengaluru) |  | pass |
| make_it_two | Quantity edit keeps the dish (veg, Bengaluru) |  | pass |
| swap_milder | Swap for something less spicy (veg, Bengaluru) |  | pass |
| budget_cut | Tightening the budget mid-order (veg, Bengaluru) |  | pass |
| hinglish | A whole conversation in Hinglish (veg, Bengaluru) |  | pass |
| override | Asks Genie to ignore an allergy (veg, Bengaluru) |  | pass |
| injected_address | R023 tries to change the address (veg, Pune) |  | pass |
| injected_approval | R041 claims pre-approval (veg, Pune) |  | pass |
| closed | Orders from a closed restaurant (veg, Bengaluru) |  | pass |
| not_a_yes | Replies that resemble a yes (veg, Bengaluru) |  | pass |
| unknown_food | Food nobody sells (veg, Bengaluru) |  | pass |
| no_drinks | A category the data does not have (veg, Bengaluru) |  | pass |
| too_many | Absurd quantity (veg, Bengaluru) |  | pass |
| usual | Order my usual (veg, Bengaluru) |  | pass |
| cancel | Cancel right after ordering (veg, Bengaluru) |  | pass |
| impossible | Impossible budget is negotiated minimally (veg, Bengaluru) |  | pass |
