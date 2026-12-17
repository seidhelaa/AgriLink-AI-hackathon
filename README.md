# AgriLink AI

AgriLink AI is a responsive agricultural technology prototype for farmers and buyers. It combines a Flask API, SQLite persistence, and a React UI served from `static/index.html`. The app preserves the original prototype's working authentication, Open-Meteo weather, managed Manus AI, Chapa payment, marketplace, and community paths while adding a farmer dashboard, editable profiles, weather recommendations, crop price comparison, secure mutation checks, account switching, localized UI, response font controls, premium history export, and transparent unavailable-integration states.

## Run locally

```bash
python3 -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt
PUBLIC_PREVIEW=0 SECRET_KEY="replace-with-a-long-random-value" PORT=5000 python app.py
```

Open `http://localhost:5000`. The frontend loads React and Babel from CDN, so local browser access needs internet. Open-Meteo also needs outbound internet. Use `python -m unittest discover -s tests -v` to run the isolated API tests.

## Environment variables

`SECRET_KEY` must be a stable deployment secret for sessions to survive restarts. `PUBLIC_PREVIEW=1` is the default for HTTPS embedded Preview and sets `SameSite=None; Secure`; set `PUBLIC_PREVIEW=0` for plain HTTP localhost. `DB_PATH` must point to persistent storage in production; the default is `agrilink.db` beside `app.py` for local development.

Managed Preview uses the project-provided Manus AI service (`MANUS_API_URL` and `MANUS_API_KEY`) for real server-side text and image analysis without exposing a provider key. In local environments, set `ANTHROPIC_API_KEY` to enable real Crop Doctor image analysis and AI Assistant responses through Anthropic. Alternatively, set `OPENAI_API_KEY` and optionally `OPENAI_API_BASE` plus `OPENAI_MODEL` to use a real OpenAI-compatible provider; the default model is `gpt-5-mini`. If no provider is configured, those endpoints return a clear configuration error and the UI does not show fake answers. Set `CHAPA_SECRET_KEY` to enable real Chapa checkout for marketplace purchases and subscriptions; without it the UI clearly says that payment is unavailable and never creates demo orders or subscriptions. Set `CHAPA_WEBHOOK_SECRET` to the random secret configured for the Chapa webhook, set the webhook URL to `/api/chapa/webhook`, and set `BASE_URL` to the public return URL used by Chapa. `ADMIN_EMAILS` is a comma-separated allowlist for the revenue dashboard and plan controls. `MARKETPLACE_COMMISSION_RATE` defaults to `0.02` and `PROMOTED_LISTING_PRICE` defaults to `25` ETB.

## Accounts, history, and GitHub hosting

Each email address is a separate account. Diagnoses and orders are queried without an artificial history limit and remain attached to the authenticated user after logout and later login. The Profile page includes **Add another account**; it signs out the current session and opens account creation or a saved-email switcher. Passwords are never stored in browser local storage.

GitHub stores the source code but GitHub Pages cannot run this Flask API, create secure sessions, or persist private user history. To host from GitHub, connect the repository to a server host such as Render, Railway, Fly.io, or a similar container service. Use the included `Dockerfile` or `render.yaml`, configure a persistent disk or managed database for `DB_PATH`, set a stable `SECRET_KEY`, and add the AI/Chapa secrets in the host dashboard. The included Render blueprint mounts `/var/data` so users and histories survive app restarts.

## Languages and readability

The interface offers English, Amharic, Afaan Oromo, Tigrinya, Somali, and Arabic. The selected language is stored per account and used in AI prompts. Crop Doctor and AI Assistant responses include Default, Readable, Serif, and Mono font choices; the selected response style is remembered locally for each feature.

## Revenue and payments

The revenue foundation provides configurable Free Farmer, Farmer Pro (99 ETB/month), and Business Pro (499 ETB/month) plans; a server-side payment ledger; exact amount/currency verification; idempotent Chapa webhook handling; subscription expiry fields; payment history; customer refund requests; promoted listing checkout; marketplace commission records; and administrator summary, payment, plan, and CSV report endpoints. Configure `ADMIN_EMAILS` before exposing admin surfaces. Chapa must be configured in test mode first and its webhook must be set to `https://your-domain.example/api/chapa/webhook` with the same `CHAPA_WEBHOOK_SECRET` value. The application never marks a subscription or order paid from a browser redirect alone.

## Premium

The Premium page contains a real Chapa checkout path when `CHAPA_SECRET_KEY` is configured. The server creates a pending subscription and marks it active only after Chapa verification. Active Premium accounts can download a CSV containing their full saved crop-diagnosis and marketplace-order history. No payment is simulated when Chapa is unavailable.

## Production notes

Run with `gunicorn --bind 0.0.0.0:${PORT:-3000} app:app`, set a persistent `DB_PATH`, a stable `SECRET_KEY`, use HTTPS, and keep all provider keys server-side. SQLite with a persistent volume is appropriate for this hackathon prototype; a managed relational database should replace it before high-volume production use. The app does not claim official market prices: price comparison is calculated only from user-published AgriLink listings. Weather recommendations are general guidance derived from live Open-Meteo fields and should be verified locally.

## Current limitations

Managed Preview AI is verified through the project-provided Manus service for both text and image requests. Local AI requires a configured Anthropic key or a vision-capable OpenAI-compatible provider; Chapa checkout requires a configured test or live key; the supported weather locations are a curated set of Ethiopian forecast points; and translations are focused on the primary workspace flows and should be reviewed by native speakers. Rate limiting, expert escalation, admin moderation, and a managed production database are not included in this hackathon prototype.
