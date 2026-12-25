# Run guide (Windows PowerShell)

Run every command from the project folder:

```powershell
cd D:\Twiggy-Genie
```

If PowerShell refuses to run scripts, allow them for this window only:

```powershell
Set-ExecutionPolicy -Scope Process Bypass
```

## 1. Before the first start

Install [Docker Desktop](https://www.docker.com/products/docker-desktop/), [Node.js 24](https://nodejs.org/), Python 3.12 and [uv](https://docs.astral.sh/uv/). Open Docker Desktop and wait until it says it is running.

The app works without a language model. To use one, create `.env`:

```powershell
if (-not (Test-Path .env)) { Copy-Item .env.example .env }
notepad .env
```

```ini
LLM_API_KEY=your key
LLM_MODEL=gemini-3.5-flash-lite
LLM_MODE=hybrid
```

| `LLM_MODE` | Meaning |
| --- | --- |
| `hybrid` | The model reads only what the built-in grammar cannot. Fast, and best on the free tier |
| `always` | The model reads every message except approvals. Slower, and limited to about 15 messages a minute on the free tier |
| `off` | Grammar only |

Never commit `.env`. Git already ignores it.

## 2. Start

```powershell
.\scripts\start.ps1
```

This starts the database, fetches the dataset if needed, updates the tables, builds the web app the first time and starts the API. Then open the app:

```powershell
Start-Process http://localhost:8000
```

| Page | Address |
| --- | --- |
| Genie | http://localhost:8000 |
| Mission Control | http://localhost:8000/mission |
| Motion Lab | http://localhost:8000/lab |
| API reference | http://localhost:8000/api/docs |
| MCP endpoint | http://localhost:8000/mcp |

## 3. Check, restart, stop

Is it up, and which model answers?

```powershell
Invoke-RestMethod http://localhost:8000/api/health
```

Restart the API after changing `.env` or backend code:

```powershell
.\scripts\dev.ps1
```

Rebuild after changing the frontend:

```powershell
.\scripts\start.ps1 -Rebuild
```

Stop the API:

```powershell
.\scripts\stop.ps1
```

Stop the API and the database. Your data is kept:

```powershell
.\scripts\stop.ps1 -Database
```

## 4. Test

Backend tests, about a minute. They use their own database and never call the model:

```powershell
Push-Location backend; .\.venv\Scripts\python.exe -m pytest -q -n 3; Pop-Location
```

Code checks:

```powershell
Push-Location backend; .\.venv\Scripts\ruff.exe check . ..\evals ..\scripts; Pop-Location
```

```powershell
Push-Location frontend; npm run lint; npm run build; Pop-Location
```

### Evaluation

The app must be running. It uses whichever `LLM_MODE` the app was started with. On the free tier, keep the pace at 13 messages a minute; a full run then takes about ten minutes:

```powershell
$env:PYTHONUTF8 = '1'; .\backend\.venv\Scripts\python.exe evals\run.py --rpm 13
```

If it is interrupted, continue where it stopped:

```powershell
$env:PYTHONUTF8 = '1'; .\backend\.venv\Scripts\python.exe evals\run.py --rpm 13 --resume
```

Check every item in the brief, about three minutes. It follows one order until it is delivered:

```powershell
$env:PYTHONUTF8 = '1'; .\backend\.venv\Scripts\python.exe evals\requirements.py
```

What the model adds on awkward phrasings, about a minute and a half:

```powershell
$env:PYTHONUTF8 = '1'; .\backend\.venv\Scripts\python.exe evals\phrasing.py
```

One case only, which does not change the published results:

```powershell
$env:PYTHONUTF8 = '1'; .\backend\.venv\Scripts\python.exe evals\run.py --case intent-05
```

Without a model, start the app with `LLM_MODE=off` in `.env` and leave out `--rpm`. It then takes about 15 seconds. Results are in `evals\results\latest.md`, with one report per mode beside it.

## 5. Demonstrate

[DEMO_SCRIPT.md](DEMO_SCRIPT.md) has the order and what to say. Commands you will want ready:

**Talk to Genie from the terminal**

```powershell
.\backend\.venv\Scripts\python.exe scripts\talk.py --diet veg --allergens peanut "something spicy under 300" "make it two"
```

**Get a test token.** It stays in this window as `$token`:

```powershell
$token = (Invoke-RestMethod http://localhost:8000/api/eval/token -Method Post -ContentType 'application/json' -Body '{"diet":"veg","allergens":["peanut"],"city":"Bengaluru","budget":500}').token
```

**Use a real MCP client**

```powershell
npx -y @modelcontextprotocol/inspector --cli http://localhost:8000/mcp --transport http --header "Authorization: Bearer $token" --method tools/list
```

```powershell
npx -y @modelcontextprotocol/inspector --cli http://localhost:8000/mcp --transport http --header "Authorization: Bearer $token" --method tools/call --tool-name search_restaurants --tool-arg cuisine=Chinese
```

**Show that a made-up approval is refused**

```powershell
npx -y @modelcontextprotocol/inspector --cli http://localhost:8000/mcp --transport http --header "Authorization: Bearer $token" --method tools/call --tool-name place_order --tool-arg confirmation_id=cnf_invented
```

It shows `INVALID_CONFIRMATION` and exits with an error code. That is the refusal working.

**Add it to Claude Code**

```powershell
claude mcp add --transport http twiggy http://localhost:8000/mcp --header "Authorization: Bearer $token"
```

Tokens last 24 hours.

## 6. Run everything in Docker instead

Stop the local API first, because both use port 8000.

```powershell
.\scripts\stop.ps1
```

```powershell
docker compose up --build -d --wait
```

```powershell
docker compose down
```

`down` keeps the database. It reads the same `.env`.

## 7. If something goes wrong

| What you see | What to do |
| --- | --- |
| "Docker is not running" | Open Docker Desktop and wait |
| "Port 8000 is used by ... wslrelay" | The Docker version of the app is running. Use `docker compose down` first |
| "Port 8000 is used by" anything else | Close that program. The scripts never stop anything that is not Twiggy Genie |
| Port 5544 is taken | Another database is using it. Set `POSTGRES_PORT` in `.env`, and `DATABASE_URL` to match |
| Replies take several seconds | That is the model. Use `LLM_MODE=hybrid` |
| GlassBox says the model was unavailable | Usually the free-tier limit. The grammar carries on, and the model returns by itself |
| The API does not start | Read the log: `Get-Content .dev-server.log -Tail 30` |
| Microphone does not work | Use Chrome or Edge, and allow it. Typing in voice mode works everywhere |

Start again with an empty database. **This deletes every local account and order:**

```powershell
.\scripts\stop.ps1; docker compose down --volumes; .\scripts\start.ps1
```
