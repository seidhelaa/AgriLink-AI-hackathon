# AgriLink AI implementation plan

## Product approach
AgriLink AI is a responsive agricultural technology platform for Ethiopian farmers and buyers. The existing Flask/SQLite app is the baseline: preserve its working authentication, persistence, Open-Meteo weather, optional Anthropic AI, and optional Chapa payment integrations. Complete the missing dashboard, profile, weather recommendations, marketplace comparison, and transparent integration states without fabricating AI, weather, or price data.

## Architecture
- `app.py`: Flask server, SQLite persistence, authentication, validation, external integrations, profile, marketplace, weather, and AI endpoints.
- `static/index.html`: single-page responsive interface served by Flask; React remains CDN-loaded to avoid a build toolchain migration during the hackathon.
- `requirements.txt`: pinned minimum runtime dependencies.
- `tests/test_app.py`: read-only/isolated endpoint tests using Flask's test client and a temporary SQLite database.
- `manus-routes.json`: managed preview route manifest.

## Design
- Design movement: editorial farm-tech dashboard: calm field greens, warm paper surfaces, and data panels that feel useful in the field rather than corporate.
- Core principles: trustworthy data states, glanceable summaries, low-friction mobile actions, and accessible contrast/typography.
- Color philosophy: deep forest ink anchors trust; leaf green signals action and growth; pale sage backgrounds keep long sessions comfortable; amber is reserved for uncertainty and configuration notices.
- Layout paradigm: a left rail on desktop becomes a bottom action dock on mobile, with a wide dashboard canvas and stacked task cards rather than a centered marketing grid.
- Signature elements: crop-row progress bars, rounded field-note cards, and a compact sprout mark used as the brand signature.
- Interaction philosophy: every external-data action exposes its source or unavailable state; forms return inline feedback; destructive/financial actions are never disguised as demos.
- Animation: subtle 180ms card and button transitions only; no looping decorative motion that would distract in a farm setting.
- Typography system: system UI stack with strong display weights, 13–15px body text, 11px uppercase eyebrow labels, and generous line height for readability.
- Brand essence: practical AI and market visibility for farmers who need confident next steps. Personality: grounded, capable, transparent.
- Brand voice: direct, encouraging, never overpromising. Example lines: “Turn a crop photo into a safer next step.” and “See what is known, what is live, and what still needs your local expert.”
- Wordmark & logo: a sprout inside a location pin paired with the AgriLink wordmark.
- Signature brand color: #2f7d4a leaf green.

## Functional scope
- Secure registration/login/logout with stronger session cookie settings, profile editor, and server validation.
- Dashboard with activity counts, recent diagnoses, listings, orders, and source-aware weather recommendations.
- Crop Doctor upload with clear AI availability/error states and saved history.
- Farming Assistant with clear provider configuration messaging.
- Weather location selection using Open-Meteo when available; recommendation copy is rule-based from live response fields and marked as guidance.
- Marketplace listings with quantity/unit, search, seller contact, buyer checkout, and explicit demo/payment states.
- Crop Price Comparison using only user-provided marketplace listings, clearly labeled as an internal comparison rather than an external market feed.
- Community posts and language labels preserved.

## Constraints
External API keys remain server-side environment variables. The application never renders placeholder weather, prices, or AI analysis as real data. SQLite remains the prototype persistence layer and can be moved to managed database storage later without changing the HTTP contract.
