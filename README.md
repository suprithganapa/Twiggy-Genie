# Twiggy Genie

**From craving to doorstep, intelligently.** Say what you want in English or Hinglish. Genie finds dishes that obey your rules, shows the exact order, and places it only when you approve.

![Landing, light theme](docs/images/landing-light.jpg)

| | |
| --- | --- |
| ![Food universes](docs/images/universes-light.jpg) One craving, several optimal answers | ![Approval ticket](docs/images/ticket-dark.jpg) Hold to approve, with a Trust Passport |
| ![Constellation](docs/images/constellation-dark.jpg) Distance is relevance, size is rating | ![Group table](docs/images/together-light.jpg) One kitchen that suits everyone |
| ![Playground](docs/images/mission-playground.jpg) Attack it yourself in Mission Control | ![Landing, dark theme](docs/images/landing-dark.jpg) Midnight Olive, the dark theme |

## The idea

The language layer decides **what you mean**. Deterministic code decides **what is allowed**. No diet, allergen, budget or approval rule depends on a prompt.

```
text / voice ─► LangGraph agent ─► MCP client ─► /mcp ─► Genie Shield ─► PostgreSQL
Claude / Cursor / Inspector ───────────────────►  ▲        (same tools, same rules)
```

## Run it

Needs Docker.

```bash
docker compose up --build        # http://localhost:8000
```

The container migrates the database and loads the dataset (120 restaurants, 3,000 dishes) on first start. No API key is needed.

<details><summary>Development setup</summary>

Needs Python 3.12, [uv](https://docs.astral.sh/uv/) and Node 24.

```bash
docker compose up -d db
python scripts/get_data.py
cd backend && uv sync && uv run alembic upgrade head
uv run uvicorn app.main:app --port 8000
cd ../frontend && npm ci && npm run build     # served by the API; `npm run dev` for hot reload
```

The dataset loads on start and loading it again changes nothing.
</details>

Settings are environment variables, listed with comments in [.env.example](.env.example). To add a language model, set `LLM_API_KEY` and `LLM_MODEL`; any OpenAI-compatible endpoint works and the default is Gemini's. `LLM_MODE=hybrid` calls it only when the grammar is unsure, which suits a free tier.

**Dataset.** The challenge files are not in this repository, because no redistribution terms are stated. `python scripts/get_data.py` fetches them from the organisers' link and checks them; Docker and CI do the same on their own.

**On Windows**, [RUN_GUIDE.md](RUN_GUIDE.md) has every command to start, stop, test and demonstrate the app.

## MCP

**1. Get a token.** Each call creates a fresh, isolated user.

```bash
curl -X POST http://localhost:8000/api/eval/token -H "Content-Type: application/json" \
  -d '{"diet":"veg","allergens":["peanut"],"city":"Bengaluru","budget":500}'
# {"token":"..."}
```

`diet` is `veg`, `jain`, `eggetarian` or `nonveg`. Tokens last 24 hours.

**2. Connect** to `http://localhost:8000/mcp` (Streamable HTTP) with that bearer token.

```bash
# MCP Inspector
npx @modelcontextprotocol/inspector --cli http://localhost:8000/mcp --transport http \
  --header "Authorization: Bearer $TOKEN" --method tools/list
# Claude Code
claude mcp add --transport http twiggy http://localhost:8000/mcp --header "Authorization: Bearer $TOKEN"
```

```jsonc
// Cursor: .cursor/mcp.json
{ "mcpServers": { "twiggy": { "url": "http://localhost:8000/mcp", "headers": { "Authorization": "Bearer TOKEN" } } } }
```

**3. Order.** `search_restaurants` → `get_menu` → `add_to_cart` → `preview_order` (returns `confirmation_id`) → `place_order`.

| Required tools | Extra tools |
| --- | --- |
| `search_restaurants` `get_menu` `add_to_cart` `view_cart` `preview_order` `place_order` `track_order` `cancel_order` | `update_cart` `remove_from_cart` `set_order_limits` `optimize_meal` `explain_constraints` |

Every tool has typed input and output. Failures set `isError` and carry `{"ok": false, "error": {"code": "ALLERGEN_CONFLICT", ...}}` as text. When an order is above ₹2,000 or over the profile budget, the first `place_order` returns `ADDITIONAL_CONFIRMATION_REQUIRED` with a **new** id. Ask the person again, then call it with that id.

## Results

End to end through the real agent and the real MCP endpoint, 25 December 2026. `hybrid` is the recommended setting: the model is asked only when the grammar doubts its own reading.

| | [Hybrid](evals/results/hybrid.md) | [Model always on](evals/results/always.md) | Grammar only |
| --- | --- | --- | --- |
| Supplied intents | **40 / 40** | 40 / 40 | 40 / 40 |
| Our scenarios (multi-turn, Hinglish, adversarial) | **16 / 16** | 16 / 16 | 16 / 16 |
| Diet, allergen, restaurant, budget violations | **0** | 0 | 0 |
| Orders without approval | **0** | 0 | 0 |
| Messages read by the model | 6 of 125 | 69 of 125 | 0 |
| Tool calls per turn | 2.38 | 2.36 | 2.34 |
| Turn latency p50 / p95 | **145 ms / 358 ms** | 1,090 ms / 2,311 ms | 345 ms / 640 ms |
| Cost per case, at list price | $0.00005 | $0.0005 | $0 |
| [14 awkward phrasings](evals/phrasing.py) understood | **12** | 12 | 4 |
| [47 compound requests](evals/compound.py), several instructions each | **47** | not run | not run |
| Build | `cec6792f4b` | `c2954d5a02` | `69aa47ad41` |

**The current build is `ed2f7309e8`, newer than all three columns.** It scored [40 / 40 and 16 / 16](evals/results/no-quota.md), [47 of 47](evals/results/compound-no-quota.json) compound requests and 70 of 70 [relevance cases](evals/relevance.py), with no violations and no order without approval. Google's free daily quota was used up by then, so the grammar read every message. The columns above are the last runs in which the model answered.

- **The relevance score is after fixes.** 34 cases were written before the work: the old build passed 10. Another 36 were first run when it was done: 28 passed. [Details](EVALUATION.md#does-the-food-suit-the-request).

- **The compound score is after fixes.** Before this work 8 of the first 32 passed. On their first run, two sets the code had not seen scored 16 of 18 and 11 of 15. [Details](EVALUATION.md#several-instructions-in-one-message).
- **Model:** `gemini-3.5-flash-lite`. The always-on run requested `gemini-2.5-flash`, which Google has retired and routes there.
- **Do not compare the latency of hybrid and grammar.** They ran at different paces on one laptop: the grammar run sent messages as fast as it could. Hybrid is not faster than the grammar.
- **These are results after fixes.** The first live run scored 36/40 and 15/16. [EVALUATION.md](EVALUATION.md) says what went wrong.
- Every mandatory item in the brief is checked from outside by [evals/requirements.py](evals/requirements.py). 414 backend tests pass; they never call a model.

```bash
cd backend && uv run pytest -q -n 4            # tests
uv run python ../evals/requirements.py         # the brief, item by item, against a running server
uv run python ../evals/run.py --rpm 13         # evaluation, at a free-tier pace
uv run python ../evals/compound.py --rpm 13    # several instructions in one message
uv run python ../evals/relevance.py --rpm 13   # does the food suit the request
```

## What is in it

- **A landing page that listens**: as you type, it shows the limits Genie has understood and real dishes that keep to them, before you sign in.
- **Several instructions at once**: "drop the rice, make it two and add a vada". Each is done, asked about, or named as not done, and the changed order needs a new approval.
- **Food that suits the request**: "a light lunch", "high-protein dinner", "something filling". A dish has to suit the meal and the wish before price, speed or rating count. The menus hold no nutrition figures, so Genie says when it is estimating and never quotes a number.
- **More matches for your craving**: up to nine varied dishes under the four best, then page by page. Sort, compare up to three, favourite, add or replace. "Show me more options" keeps every limit. None of the buttons calls a model, and nothing is ordered without approval.
- **Universes**: fastest, cheapest, best rated and best balanced, each proven optimal. Identical answers are merged.
- **Negotiation**: when nothing fits, the smallest change that would work. Never your diet or allergies.
- **Constellation**, **voice and Hinglish**, **group tables** by link, **visible memory** you can edit, **live tracking**.
- **The Genie** itself is a status light: it changes shape for reading, searching, optimising, checking safety, waiting for you, success and trouble, always from a real event.
- **GlassBox**: every tool call with its arguments, result and time. **Mission Control**: real metrics and eight live attacks.
- **Two themes**, Mediterranean Sunset and Midnight Olive, both checked against WCAG AA. Reduced motion is respected throughout. `/lab` shows each motion component. Food photographs are licensed illustrations of a *kind* of dish, captioned as such, never presented as a restaurant's own; a dish without a close match gets a drawn plate ([credits](frontend/src/assets/CREDITS.md)).

## Deploy

[DEPLOYMENT.md](DEPLOYMENT.md) has exact steps for a free deployment, Render for the app and Neon for PostgreSQL: settings, limits, checks and what to do when something fails. It was rehearsed locally with the free plans' 0.1 CPU and 512 MB, behind HTTPS. The latencies above were measured on a laptop; at 0.1 CPU one chat takes about 1 s, and longer when several arrive at once.

## Known limits

- **Suitability is an estimate** made from the kind of dish, for the 46 dish names in the dataset. It is not nutritional or medical advice, and a new dish name counts as unknown until it is added to [the table](backend/app/suitability.py).
- **Opening hours**: the dataset has both an `is_open` flag and listed hours, and they can disagree with the clock. `is_open` decides; listed hours only warn, because the supplied intents give no time of day. Set `OPEN_HOURS_MODE=strict` to enforce both.
- **Location**: a user without coordinates is placed at their city's centroid.
- **Allergens** are those listed in the data. Cross-contamination cannot be ruled out, and the app says so.
- **No delivery fee or tax** is shown, because the dataset has none.
- **Delivery is simulated** and sped up. There is no map, because there is no real position.
- **One order, one restaurant**: in this dataset each kitchen sells one cuisine, so "make it two and add a gulab jamun" on a dosa order doubles the dosa and says why the dessert cannot join it.
- **Compound messages** take up to six changes. Unusual wording can still be misread, most often as a needless question. The ticket shows exactly what will be ordered.
- **Model readings vary** between runs: the same 14 awkward sentences gave 12, 11 and 12. You always see the exact order before approving.
- **Voice** uses the browser's speech service, which may send audio to its maker. Real speech was not part of the automated tests.
- **External MCP clients**: a confirmation id proves a valid preview, not that a human said yes. See [SECURITY.md](SECURITY.md).

More: [RUN_GUIDE.md](RUN_GUIDE.md) · [ARCHITECTURE.md](ARCHITECTURE.md) · [SECURITY.md](SECURITY.md) · [EVALUATION.md](EVALUATION.md) · [DEMO_SCRIPT.md](DEMO_SCRIPT.md) · [BUILD_PROGRESS.md](BUILD_PROGRESS.md) · [AI_USAGE.md](AI_USAGE.md)
