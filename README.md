# AgriLink AI

AgriLink AI is a responsive agricultural technology prototype for farmers and buyers. It combines a Flask API, SQLite persistence, and a React UI served from `static/index.html`. The app preserves the original prototype's working authentication, Open-Meteo weather, optional Anthropic AI, Chapa payment, marketplace, and community paths while adding a farmer dashboard, editable profiles, weather recommendations, crop price comparison, secure mutation checks, and transparent unavailable-integration states.

## Run locally

```bash
python3 -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt
PUBLIC_PREVIEW=0 SECRET_KEY="replace-with-a-long-random-value" PORT=5000 python app.py
```

Open `http://localhost:5000`. The frontend loads React and Babel from CDN, so local browser access needs internet. Open-Meteo also needs outbound internet. Use `python -m unittest discover -s tests -v` to run the isolated API tests.

## Environment variables

`SECRET_KEY` is required for stable secure sessions. `PUBLIC_PREVIEW=1` is the default for HTTPS embedded Preview and sets `SameSite=None; Secure`; set `PUBLIC_PREVIEW=0` for plain HTTP localhost. `DB_PATH` can point to a persistent SQLite file; the default is `agrilink.db` beside `app.py`.

Managed Preview uses the project-provided Manus AI service (`MANUS_API_URL` and `MANUS_API_KEY`) for real server-side text and image analysis without exposing a provider key. In local environments, set `ANTHROPIC_API_KEY` to enable real Crop Doctor image analysis and AI Assistant responses through Anthropic. Alternatively, set `OPENAI_API_KEY` and optionally `OPENAI_API_BASE` plus `OPENAI_MODEL` to use a real OpenAI-compatible provider; the default model is `gpt-5-mini`. If no provider is configured, those endpoints return a clear configuration error and the UI does not show fake answers. Set `CHAPA_SECRET_KEY` to enable real Chapa checkout; without it the UI keeps checkout disabled and never creates demo orders. Set `BASE_URL` to the public return URL used by Chapa.

## Production notes

Run with `gunicorn --bind 0.0.0.0:${PORT:-3000} app:app`, set a persistent `DB_PATH`, use HTTPS, and keep all provider keys server-side. SQLite is appropriate for this hackathon prototype; a managed relational database should replace it before high-volume production use. The app does not claim official market prices: price comparison is calculated only from user-published AgriLink listings. Weather recommendations are general guidance derived from live Open-Meteo fields and should be verified locally.

## Current limitations

Managed Preview AI is verified through the project-provided Manus service for both text and image requests. Local AI requires a configured Anthropic key or a vision-capable OpenAI-compatible provider; Chapa checkout requires a configured test or live key; the supported weather locations are a curated set of Ethiopian forecast points; and Amharic/Afaan Oromo labels remain partial and should be reviewed by native speakers. Rate limiting, expert escalation, admin moderation, and a managed production database are not included in this hackathon prototype.
