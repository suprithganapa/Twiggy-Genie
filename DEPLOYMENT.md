# Deploying for free: Render and Neon

[Render](https://render.com) runs the one container that holds the web app, the API and the MCP endpoint. [Neon](https://neon.com) keeps the PostgreSQL data. Both are used on their free plans, **without a payment card**. Nothing depends on a laptop.

Rehearsed locally on 25 December 2026 with 0.1 CPU, 512 MB of memory, an HTTPS proxy and a TLS database posing as Neon. **It had not been run on Render or Neon when this was written.** Their limits come from their documentation on that day.

## The free limits, and what they mean here

| Limit | What the app needs |
| --- | --- |
| Render: 0.1 CPU, 512 MB | The app uses about 200 MB. One chat takes about 1 s, 5 at once 6 s, 15 at once 16 to 19 s |
| Render: sleeps after 15 minutes without a visitor, about a minute to wake | The app itself needs about 40 s of that. Step 4 prevents the sleep |
| Render: 750 hours a month | One service that never sleeps uses 744. **A second free service in the same workspace would stop both** |
| Render: 5 GB of traffic out a month | A first visit is under 4 MB, later ones far less |
| Neon: 100 compute hours a month, 400 hours at the smallest size | The database sleeps when nobody uses the site. The app makes no queries while idle |
| Neon: 5 GB of traffic out a month | About 13 KB for each chat message, or 86 KB when the menus in memory are over a minute old, so at least 55,000 |
| Neon: 1 GB of storage | About 30 KB for each visitor, so roughly 30,000 |

Neither free plan has an end date in its documentation, so both can last beyond **31 January 2027**. Neither promises uptime. Render's own free database is not used, because it expires after 30 days.

**Do not add a card.** Without one, going over a limit stops the service until the next month. With one, Render charges for the extra traffic. If a page insists on a card, stop there.

## Steps

**1. Code on GitHub.** Commit and push, then wait for the CI run to turn green.

**2. Database, on Neon.**

1. Sign up at [console.neon.tech](https://console.neon.tech) and create a project: Postgres **17**, region **AWS Asia Pacific (Singapore)**.
2. Open the project's compute settings and set the maximum size to **0.25 CU**, so that a busy hour cannot use up the month four times as fast.
3. Press **Connect** and copy the connection string. It starts with `postgresql://` and ends with `sslmode=require...`. Pooled or direct both work: the app always connects directly and checks the certificate. Treat the string as a password.

**3. App, on Render.**

1. Sign up at [dashboard.render.com](https://dashboard.render.com). New → **Web Service** → connect GitHub → `suprithganapa/Twiggy-Genie`.
2. Fill in:

| Field | Value |
| --- | --- |
| Language | Docker |
| Branch | `main` |
| Region | **Singapore**, next to the database |
| Root directory, commands | leave empty |
| Compute plan | **Free** |
| Health check path (Advanced) | `/api/live` |
| Auto-deploy | After CI checks pass |

3. Environment variables:

| Name | Value |
| --- | --- |
| `DATABASE_URL` | The Neon connection string, whole |
| `LLM_API_KEY` | Your Gemini key |
| `LLM_MODEL` | `gemini-3.5-flash-lite` |
| `LLM_MODE` | `hybrid` |
| `LLM_MAX_CALLS_PER_DAY` | `500` |

Do not set `PORT`. Secure cookies and the visitor's address header switch on by themselves. Leave `EVAL_TOKEN_ENABLED` unset: the evaluators need that endpoint. Without the Gemini values the built-in grammar does all the reading and everything else works.

4. Press **Deploy Web Service**. The first start creates the tables and loads 120 restaurants and 3,000 dishes. There is no separate migration or seed step. A good log says `dataset ready`.

The health check must be `/api/live`. `/api/health` asks the database, so checking it every few seconds would keep Neon awake and use up its month in about 16 days.

**4. Keep it awake.** At [uptimerobot.com](https://uptimerobot.com) (free, no card) add an **HTTP(s)** monitor for `https://YOUR-NAME.onrender.com/api/live`, every **5 minutes**. It also emails you when the site is down. Render's documentation says that any visit resets the timer, and I found no rule against monitors, but it gives no promise either.

**5. Check it** from PowerShell, with your own address in the first line:

```powershell
$site = "https://YOUR-NAME.onrender.com"
```

```powershell
Invoke-RestMethod "$site/api/health"
```

Expect `status: ok`, `dishes: 3000`, `mode: hybrid` and the model name. `mode: grammar` means the key or the model name is missing.

```powershell
.\backend\.venv\Scripts\python.exe evals\requirements.py --url $site
```

This checks every mandatory item on the live site and leaves a few test orders behind. Then place one order from a phone on mobile data.

**6. Next morning,** open the Neon project. Its compute must show **Idle** when nobody is on the site, and the hours used must be small. If it is always active, check the health check path and the monitor's address.

**7. Publish the address** in the README and in the repository's About box.

## For evaluators

- **Web:** open the address and continue as a guest. There is no shared password.
- **MCP:** `https://YOUR-NAME.onrender.com/mcp`, with a token that lasts 24 hours:

```powershell
$body = @{diet="veg"; allergens=@("peanut"); city="Bengaluru"; budget=500} | ConvertTo-Json
$token = (Invoke-RestMethod "$site/api/eval/token" -Method Post -ContentType "application/json" -Body $body).token
claude mcp add --transport http twiggy "$site/mcp" --header "Authorization: Bearer $token"
```

A signed-in person can create a 30-day token under You. A client must be able to send an `Authorization` header; there is no OAuth sign-in.

## What could affect an evaluation

- **A cold start.** Render may restart a free service at any time, and the monitor cannot prevent that. The site is then away for one to two minutes, and an automatic client with a short timeout fails on its first call. Suggest one warm-up request to `/api/live`.
- **Slow under load.** With 0.1 CPU, many simultaneous chats queue: 25 at once took 30 s, and all succeeded. Latency in the README was measured on a laptop and is much lower than the live site's.
- **Suspension.** Going over a monthly limit stops the site until the next month. Render may also suspend a free service for unusual traffic to outside services, which includes an outside database.
- **Gemini's free limits.** When they are reached the grammar carries on alone. Difficult wording is then more often answered with a question.
- **Backups are thin.** Neon's free plan keeps 6 hours of history and one manual snapshot. Take the snapshot after step 5. The dataset can always be loaded again; accounts and orders cannot.

## If something fails

| What you see | Cause and fix |
| --- | --- |
| `DATABASE_URL is not set` | Step 3, environment variables |
| `Waiting for the database` for over 90 seconds | Wrong host in the string, or the Neon project is suspended. See its usage page |
| `password authentication failed` | Copy the string from Neon again |
| Build stops at `Could not download the dataset` | The organisers' link is down. Deploy again later, or host the same zip and set `DATASET_URL`. The running site is not affected |
| Deploy never starts | CI has not passed, or the month's 500 build minutes are used |
| "No open ports detected" for a while | Normal in the first minute at 0.1 CPU. Render waits 15 minutes |
| Site suspended | Render → Billing → included usage, and Neon → usage |

To go back, open the service's Events or Deploys and choose Rollback.

## Until 31 January

Push to `main` only when needed: each push rebuilds and restarts the site. Look at both usage pages once a week. Afterwards delete the service, the Neon project and the Gemini key.

## Other hosts

The same image runs anywhere that offers a container, HTTPS and PostgreSQL. `render.yaml` holds the settings above as a Render Blueprint, untried. `railway.json` and the Railway settings still work with `DATABASE_URL=${{Postgres.DATABASE_URL}}`, but Railway needs a paid plan to stay up until 31 January. Run **one** instance only: rate limits, the daily model allowance and the simulator's wake-up are held in memory. On an unknown host set `SECURE_COOKIES=true` and `CLIENT_IP_HEADER`.
