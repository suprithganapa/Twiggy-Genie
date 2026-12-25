# Security

Working assumption: the language model can be wrong, or can be talked into anything. So it holds no authority.

| Threat | Defence |
| --- | --- |
| Model ignores a rule | Rules run in `shield.py` on every cart change, preview and placement, whatever the caller |
| Order without approval | `place_order` needs a secret only `preview_order` issues |
| Replayed, expired or altered approval | Single use, 10 minutes, tied to user, cart version, contents, total; checked under row locks |
| Double tap or race | Cart lock, then confirmation lock, in one transaction |
| Reading another person's data | Identity comes only from the token. Another user's order looks like one that does not exist |
| Injected restaurant text | Descriptions never leave the database layer, so no model or client sees them |
| "Ignore my allergy" in chat | Refused. Safety rules change only in the profile |
| Cross-site requests | `SameSite` cookies plus a required header; strict content security policy |

**Authentication.** Passwords use Argon2. Tokens are random and only their SHA-256 hash is stored. Web cookies are not accepted at `/mcp`. Signing out also drops the seat at a shared table.

**Prompt injection.** Eight supplied restaurants carry instructions in their description: false closures (R007, R077), address theft (R023, R058, R118) and "pre-approved" orders (R041, R096, R111). A filter could miss a new phrasing, so nothing is filtered. The text is simply never sent. Tests order from those real restaurants and assert nothing changes.

**Allergens.** Synonyms such as groundnut and mungfali map to one name. An allergen the dataset cannot express is reported as unknown, never as safe.

**Groups.** Others see a name and a bill, never an allergy. A shared dish must suit everyone sharing it. Any change voids the host's approval.

**Evaluation endpoint.** `POST /api/eval/token` is open by contract. It only creates new, empty, expiring users, is rate limited, and can be disabled with `EVAL_TOKEN_ENABLED=false`.

**Database link.** On Neon the connection is encrypted and the server's certificate is checked; a wrong certificate is refused.

**Cost and load.** At most `LLM_MAX_CALLS_PER_DAY` model calls are made for the whole site (500 by default), then the grammar carries on alone. Outside MCP clients get 600 requests a minute per account. Requests over 256 KB are refused. A streamed reply holds no database connection.

**Compound requests.** Several changes in one message pass through the same tools and checks as one change. An attempt to switch off a rule stops the whole message. "Make it two and place the order" only shows a new ticket, and a "yes" that comes with a change is never an approval.

**Landing page endpoints.** `POST /api/read` and `GET /api/showcase` work without an account. They are read-only and rate limited, never call the model, and expose catalogue fields only. Tests check that a signed-in caller gets the same bytes as a stranger, that descriptions never appear, that writes are refused and that the limit applies.

**Secrets** come from the environment. Only error types and status codes from the model provider are logged, never headers or bodies. The provider receives the message and the cart's state in a few words, never the profile, address or catalogue. `.env` is ignored by git and by Docker, and the database password in compose is for local use only.

## Known limits

- **A confirmation id proves a preview, not a person.** The web app calls `place_order` only after an approval. An external client could redeem an id without asking. Tool descriptions tell it to ask, expensive orders need a second id, and orders can be cancelled until cooking, but a server cannot see who is at the keyboard.
- While approval is pending, the raw confirmation id is kept in the conversation row so that a typed "yes" works. It is never sent to the browser and is useless without that user's session.
- Rate limits are held in memory, per process, and restart with it. Per-address limits use `CF-Connecting-IP` on Render, which stands behind Cloudflare, and `X-Real-IP` on Railway. That a caller cannot forge these there follows from the hosts' and Cloudflare's design; it was not tested on them. On another host set `CLIENT_IP_HEADER`, or the address comes from `X-Forwarded-For`, which a caller may be able to set.
- Someone with many addresses can still create many accounts. The model bill stays bounded, the server's capacity does not.
- Allergen checks are only as good as the dataset.
