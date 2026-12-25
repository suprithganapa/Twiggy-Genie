# Architecture

One FastAPI process serves the web app, the REST API, the agent and the MCP endpoint, backed by PostgreSQL. There is no Redis, queue or vector database: 3,000 structured dishes fit in SQL, and nothing here needs them.

```mermaid
flowchart LR
  UI[React app] -->|SSE /api/chat| A[LangGraph agent]
  UI -->|REST| C[Commerce services]
  A -->|real MCP client, HTTP| M["/mcp"]
  X[Claude, Cursor, Inspector] -->|bearer token| M
  M --> C
  C --> S[Genie Shield]
  C --> O[SmartMeal optimiser]
  C --> P[(PostgreSQL)]
  A -. optional, fills a schema only .-> L[LLM]
```

| Module | Job |
| --- | --- |
| `shield.py` | Every diet, allergen, limit and availability rule, plus the passport |
| `carts.py`, `orders.py` | Locked cart changes, preview, confirm, place, simulator |
| `optimizer.py` | Ranking, CP-SAT combinations, Pareto front, negotiation |
| `mcp_server.py` | 13 typed tools |
| `agent/` | `nlu.py` grammar, `llm.py` optional model, `graph.py` state machine, `tools.py` MCP client |
| `groups.py`, `memory.py` | Shared tables, taste memory |

## Agent

```mermaid
stateDiagram-v2
  [*] --> Understand
  Understand --> Clarify: nothing to act on
  Understand --> Recommend: a craving or a limit
  Understand --> Edit: change, swap, add, remove
  Understand --> Several: more than one instruction
  Several --> [*]: a contradiction or an unclear "it", ask and change nothing
  Several --> Preview: every change made, one new approval
  Understand --> Place: a yes to a pending approval
  Recommend --> Negotiate: nothing fits
  Negotiate --> Recommend: person accepts a change
  Recommend --> Preview
  Edit --> Preview
  Preview --> [*]: wait for approval
  Place --> Preview: second approval needed
  Place --> Track
  Track --> [*]
```

- **Understanding** produces a typed `Turn`. A grammar reads English and Hinglish first. A configured model reads the message too, when the grammar doubts its own reading (`hybrid`, see `is_unsure`) or always (`always`), and can fill in that schema and nothing else.
- **Two readings, one meaning.** The model decides taste and intent. Limits and exclusions found by either reader stand. An empty reading never erases a real one. A model alone cannot approve, cancel or empty anything; Genie asks first.
- **Ask or act.** Act when there is at least one usable constraint: a draft is free to change. Ask when there is nothing to go on, when "that one" could mean two things, or when acting would discard something the person picked by hand.
- **Several instructions** ([plan.py](backend/app/agent/plan.py)). A message is *split* into instructions, limits are *folded* into the order, and every "it" is *resolved* against the cart before anything changes. Then the changes run in a fixed order (remove, count, swap, move, add) through the same tools as single edits, with one preview at the end. A question holds the whole message until it is answered. Anything not done is named. Splitting, folding and resolving are pure functions; at most two unclear parts go to the model.
- **Limits belong to the order, not the chat.** A new conversation, another MCP client and the web catalogue all inherit the limits on the cart. Exclusions only grow.
- Turns have a tool-call cap, timeouts and bounded retries. If the model fails or is rate limited, the grammar carries on at once and the model is left alone until the provider's stated retry time.

## Placing an order

```mermaid
sequenceDiagram
  participant P as Person
  participant G as Agent or MCP client
  participant S as Server
  G->>S: preview_order
  S->>S: re-check every rule, hash the cart
  S-->>G: confirmation_id (256-bit, 10 min)
  G->>P: exact items, total, passport
  P->>G: approve
  G->>S: place_order(id)
  S->>S: lock cart, lock confirmation, re-check, compare hash
  alt above ₹2,000 or over profile budget, first time
    S-->>G: ADDITIONAL_CONFIRMATION_REQUIRED + new id
  else
    S->>S: create order, spend id, empty cart (one transaction)
    S-->>G: order
  end
```

If the reply is lost, the web app asks the server what happened instead of guessing. Placing empties the cart in the same transaction, so the cart is the evidence.

**Lifecycle**: PLACED → ACCEPTED (15 s) → PREPARING (60 s) → OUT_FOR_DELIVERY → DELIVERED, the last steps at 20× speed. State is stored, so restarts lose nothing. Cancelling works until cooking starts.

## SmartMeal

Hard rules filter first: city, open, diet, allergens, spice, budget, time. Only valid dishes are ever scored.

`score = 0.30 dish rating + 0.20 value + 0.18 speed + 0.12 restaurant rating + 0.12 spice fit + 0.08 history`

**Relevance comes first.** [suitability.py](backend/app/suitability.py) grades each of the 46 dish names for breakfast, main meal and snack (0 to 2), and for protein, lightness, healthiness and fillingness (0 to 3). These are judgements about a *kind* of dish. The dataset has no nutrition figures, and replies say so.

- When a request names a meal or a wish, a dish that does not suit it is **filtered out** before anything is scored. No price can bring it back.
- The four best come from dishes *typical* of that meal, as long as some fit. Relevance is then 40% of the score, and the formula above the rest.
- Naming a dish outranks the meal: pani puri for dinner is allowed if someone asks for it. Desserts appear only when asked for.
- When no dish suits, negotiation may offer a milder match, such as moderate instead of high protein. It never swaps a meal for a snack.

**More matches.** `optimize_meal` can also return a page of further dishes that pass the same filter: one entry per dish and kitchen, with a small penalty for each repeat of a dish, kitchen or cuisine. `POST /api/matches` serves later pages and other sort orders without the agent or a model. It takes the tighter of the page's limits and the order's own, so a client cannot loosen them.

- **One dish**: sort. O(n log n) on at most 450–600 dishes a city, which a solver would only slow down.
- **Several dishes**: CP-SAT with one boolean per dish and slot, exactly one kitchen, total within budget. Linearised maximum of prep times gives the ETA.
- **Universes** are four objectives over the same valid set. Equal answers are merged, not padded.
- **Negotiation** relaxes one soft or numeric limit at a time and reports the smallest value that yields a real meal. Diet and allergens are not in the list it can relax.
- **Group table**: one dish each plus one shared, one kitchen, each person within budget. Maximises total fit plus 3× the worst-off person's fit. A dessert is a main only for someone who asked, variety earns a little, and the shared dish is never one already on a plate.

ETA = slowest preparation + ⌈haversine × 1.3 ÷ 25 km/h⌉. Money is whole rupees, and paise when splitting bills. No floats.

## Generative UI

The agent streams `{name, props}` events. The client maps `name` through a fixed table (`FoodUniverse`, `MoreMatches`, `ConfirmationPanel`, `ConstraintNegotiation`, `OrderTimeline`, `MealComparison`, `CartPreview`, `QuickReplies` and so on) and ignores anything else. No HTML or script from the server or a model is ever rendered.

## Design system

All colour lives in `frontend/src/index.css` as semantic variables. Four values from the art direction were adjusted because they fell below AA for text:

| Use | Brief | Used | Contrast before → after |
| --- | --- | --- | --- |
| Light secondary text | `#946C56` | `#7A5643` | 4.20 → 5.88 |
| Light button fill under text | `#B96548` | `#B05C40` | 4.06 → 4.58 |
| Light accent text | `#B96548` | `#944730` | 3.80 → 5.95 |
| Dark accent text | `#CE9873` | `#E0AF8C` | 3.56 → 4.55 on selected surfaces |

`#B96548` stays as the brand accent for shapes. Chart colours were checked for colour-blind separation in both themes and always carry a label. The orb is a fragment shader on one shared WebGL context, copied into each canvas, with a 2D fallback.

**The Genie's states come from events, not timers.** Typing, listening and speaking come from the page. Searching, optimising and safety checks follow the MCP tool that is running. Waiting for approval, success, "nothing fits" and unavailable follow the server's answer. Real steps can take 30 ms, so each is held on screen for at least 260 ms; none is invented. With reduced motion the shape still changes, without moving.

**Landing page endpoints.** `POST /api/read` runs the ordinary grammar over what is being typed and returns the limits it found. `GET /api/showcase` returns a few well-rated or cheap dishes from open kitchens. Both are public, rate limited and read-only. Neither calls the model, stores the text or returns a description.

Motion timing lives in `lib/motion/tokens.ts`. Each animation follows a real event: chips fly from words the parser used, dishes fly only after the server's cart contains them, and "Order placed" appears only once an order exists.

## Data

```mermaid
erDiagram
  USERS ||--|| USER_PROFILES : has
  USERS ||--o{ USER_ALLERGENS : avoids
  USERS ||--o{ ACCESS_TOKENS : "hashed"
  USERS ||--o{ ADDRESSES : has
  RESTAURANTS ||--o{ DISHES : serves
  DISHES ||--o{ DISH_ALLERGENS : lists
  USERS ||--o{ CARTS : owns
  CARTS ||--o{ CART_ITEMS : holds
  CARTS ||--o{ CONFIRMATIONS : "previewed as"
  CONFIRMATIONS |o--o| ORDERS : "spent on"
  ORDERS ||--|{ ORDER_ITEMS : contains
  ORDERS ||--|{ ORDER_STATUS_EVENTS : logs
  USERS ||--o{ CONVERSATIONS : has
  CONVERSATIONS ||--|| CONVERSATION_STATES : remembers
  USERS ||--o{ PREFERENCES : states
  GROUP_SESSIONS ||--|{ GROUP_PARTICIPANTS : seats
  GROUP_PARTICIPANTS ||--o{ GROUP_ALLOCATIONS : eats
  EVALUATION_RUNS ||--|{ EVALUATION_RESULTS : has
```

Also `audit_events`, `tool_calls` and `agent_turns`, which feed Mission Control. Dataset ids are the primary keys.

## Trade-offs

| Choice | Why | Cost |
| --- | --- | --- |
| Grammar first, model optional | Fast, free, repeatable; works with no key | Alone it understands 4 of 14 awkward phrasings, 11 with the model |
| Agent calls its own tools over HTTP | One path, so one set of rules and tests | A few ms per call |
| Stateless MCP transport | Identity checked on every request, scales out | No server-pushed messages |
| Opaque tokens, not JWT | Can be revoked at once | A lookup per request |
| A city's menus are kept in memory for 60 s | One database read for many requests, and about a twelfth of the traffic | Search can be a minute old. Cart, preview and order always read the database |
| Suitability is a table, not a model | Same answer every time, can be read and tested | A new dish name is unknown until someone grades it |
| One process | Easy to run and judge | Rate limits are per process |
