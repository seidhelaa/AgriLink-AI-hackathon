# AgriLink AI architecture

AgriLink AI remains a Flask/SQLite application with a React 18 interface served from `static/index.html`. The backend owns authentication, CSRF protection, password hashing, user-scoped records, AI provider calls, weather requests, Chapa checkout, and premium verification. The frontend never receives provider keys.

## Persistence and hosting

Users, diagnoses, orders, listings, posts, subscriptions, and language preferences are stored in SQLite. `DB_PATH` must point to persistent storage in production. `SECRET_KEY` must be a stable deployment secret so sessions survive process restarts. GitHub is used for source hosting; it is not a Flask runtime or database. `Dockerfile` and `render.yaml` provide a GitHub-connected deployment path with a persistent disk.

## Interaction design

The existing design is a calm field-intelligence dashboard: forest green and lime accents, white cards, clear source notices, responsive sidebar/mobile navigation, and restrained motion. The new Premium page uses the same visual system. The language selector is available before login and inside the workspace. Account switching is explicit and never stores passwords in the browser.

## AI and premium boundaries

Crop Doctor and AI Assistant use the selected language instruction but preserve transparent uncertainty. Premium status is a server-side subscription record. Chapa checkout creates a pending record; only a successful verification with a sufficient amount changes it to active. History export is gated by that active record.
