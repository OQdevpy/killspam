# Deploy

The bot runs as **one process** that long-polls Telegram AND serves the web
endpoints (`/key`, `/admin`, `/health`) on `$PORT`. Two supported ways to run it:
[Docker / docker compose](#deploy-docker) (self-host) or [Railway](#deploy-railway).

<a id="deploy-docker"></a>
## Deploy (Docker)

Self-host with the bundled Postgres — no external DB needed.

1. Copy the env file and fill it in:
   ```bash
   cp .env.example .env
   # Generate the two secrets:
   python -c "from cryptography.fernet import Fernet; print(Fernet.generate_key().decode())"  # KEY_ENCRYPTION_SECRET
   # Then edit .env: BOT_TOKEN, ADMIN_TELEGRAM_IDS, KEY_ENCRYPTION_SECRET,
   # ADMIN_PANEL_PASSWORD, and (for /setkey links) BASE_URL.
   ```
   `DATABASE_URL` is set automatically to the internal `db` service — leave it.
2. Build and start:
   ```bash
   docker compose up -d --build
   ```
   `db` (Postgres 16) starts first; the bot waits for it to be healthy, then
   `docker-entrypoint.sh` migrates the schema and starts polling + the web server.
3. Verify + follow logs:
   ```bash
   curl -s localhost:8080/health          # {"status":"ok","version":"..."}
   docker compose logs -f bot
   ```
4. Update / stop:
   ```bash
   docker compose pull && docker compose up -d --build   # redeploy
   docker compose down                                   # stop (keeps the pgdata volume)
   ```

Notes:
- Data lives in the named `pgdata` volume — it survives `down`/`up`. `down -v` deletes it.
- The image runs as a non-root user and has a `/health` HEALTHCHECK.
- To publish the web endpoints externally (so `/setkey` links and `/admin` work
  from the internet), put a TLS reverse proxy (Caddy/Nginx/Cloudflare Tunnel) in
  front of port `8080` and set `BASE_URL` to that public HTTPS URL.

<a id="deploy-admin"></a>
## Admin panel (`/admin`)

Set `ADMIN_PANEL_PASSWORD` to enable a web panel at `/admin`. Log in with that
password to **view, change, remove, or add each group's Gemini key** without
touching Telegram. Keys are validated against Gemini before saving and stored
encrypted at rest; full keys are never shown (only a `••••last4` fingerprint).
Leave the variable blank to disable the panel entirely (returns 404). Always
serve `/admin` over HTTPS.

<a id="deploy-railway"></a>
## Deploy (Railway)

Railway runs the `Procfile` `web:` process, which creates/migrates tables then
starts polling + the web server. Railway assigns it a public domain — set that as
`BASE_URL`.

## First deploy

1. Install + log in to the Railway CLI:
   ```bash
   npm i -g @railway/cli   # or: brew install railway
   railway login
   ```
2. Create the project and add Postgres:
   ```bash
   railway init                 # create / link a project
   railway add --database postgres
   ```
3. Set environment variables (Dashboard → Variables, or CLI):
   ```bash
   # Generate the key-encryption secret (a Fernet key):
   python -c "from cryptography.fernet import Fernet; print(Fernet.generate_key().decode())"

   railway variables --set BOT_TOKEN=... \
                      --set ADMIN_TELEGRAM_IDS=<your-telegram-id> \
                      --set DATABASE_URL='${{Postgres.DATABASE_URL}}' \
                      --set KEY_ENCRYPTION_SECRET=<the Fernet key above> \
                      --set BASE_URL='https://<your-app>.up.railway.app'
   ```
   - `DATABASE_URL` references the Postgres plugin's internal URL — no SSL needed
     (handled in `db/session.py`). External DB requiring SSL: append `?sslmode=require`.
   - `KEY_ENCRYPTION_SECRET` (required for BYOK) encrypts stored Gemini keys at rest.
     **Keep it stable** — rotating it makes existing stored keys undecryptable (groups must re-run `/setkey`).
   - `BASE_URL` is the bot's public Railway domain — used to build the `/setkey` link. Railway sets `$PORT` automatically.
   - There is **no** shared/operator Gemini key. Every group (including yours) sets its own via `/setkey`; AI is off for a group until it does.
4. Deploy the current directory:
   ```bash
   railway up
   ```
5. Watch logs: `railway logs` — expect "Database tables created successfully!"
   then "Starting minimal spam protection bot...".

`.env` is gitignored and not uploaded; all secrets live in Railway variables.

## Rollback

- **Where deploys live:** Railway Dashboard → service → **Deployments**.
- **Roll back:** open a previous green deployment → **Redeploy**. (CLI:
  `railway redeploy`.)
- **Most recent known-good version:** see `VERSION` (tag the commit when stable).
- Deploys are immutable snapshots, so rolling back is instant and safe.

## Post-deploy verification

- `GET https://<your-app>.up.railway.app/health` → `{"status":"ok","version":"..."}`.
- In a test group: `/enable` → `/setkey` → open the DMed link → paste a Gemini key →
  confirm "AI moderation is on". Send a spam message → it's removed and the group's
  admin gets the alert.

## Notes / deferred

- If you later connect a GitHub repo for auto-deploy, gate it on CI (don't let a
  raw push deploy unconditionally) and turn on branch protection + Dependabot.
- Key-entry tokens are delivered in the URL (mitigated by single-use + 15-min TTL +
  hashed-at-rest + `no-referrer`/`no-store`). Future hardening: move the token to a
  short-lived cookie + redirect so it never lands in logs/history.
