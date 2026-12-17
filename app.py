import base64
import csv
import hashlib
import hmac
import io
import json
import os
import secrets
import sqlite3
from datetime import datetime, timedelta, timezone
from pathlib import Path
from functools import wraps
from urllib.parse import quote

import requests
from flask import Flask, Response, g, has_request_context, jsonify, request, send_from_directory, session
from werkzeug.security import check_password_hash, generate_password_hash

BASE_DIR = Path(__file__).resolve().parent
DB_PATH = os.getenv("DB_PATH", str(BASE_DIR / "agrilink.db"))
PREVIEW_MODE = os.getenv("PUBLIC_PREVIEW", "1") != "0"

app = Flask(__name__, static_folder="static", static_url_path="")
app.secret_key = os.getenv("SECRET_KEY", secrets.token_hex(32))
app.config.update(
    MAX_CONTENT_LENGTH=5 * 1024 * 1024,
    SESSION_COOKIE_HTTPONLY=True,
    SESSION_COOKIE_SAMESITE="None" if PREVIEW_MODE else "Lax",
    SESSION_COOKIE_SECURE=PREVIEW_MODE,
)

SCHEMA = """
CREATE TABLE IF NOT EXISTS users(
    id INTEGER PRIMARY KEY,
    name TEXT NOT NULL,
    email TEXT UNIQUE NOT NULL,
    password TEXT NOT NULL,
    phone TEXT DEFAULT '',
    farm_size TEXT DEFAULT '',
    region TEXT DEFAULT '',
    bio TEXT DEFAULT '',
    language TEXT DEFAULT 'English',
    created TEXT DEFAULT CURRENT_TIMESTAMP
);
CREATE TABLE IF NOT EXISTS products(
    id INTEGER PRIMARY KEY,
    user_id INTEGER NOT NULL REFERENCES users(id),
    crop TEXT NOT NULL,
    quantity REAL DEFAULT 0,
    unit TEXT DEFAULT 'kg',
    location TEXT NOT NULL,
    price REAL NOT NULL CHECK(price > 0),
    created TEXT DEFAULT CURRENT_TIMESTAMP
);
CREATE TABLE IF NOT EXISTS orders(
    id INTEGER PRIMARY KEY,
    user_id INTEGER NOT NULL,
    product_id INTEGER NOT NULL,
    tx_ref TEXT UNIQUE NOT NULL,
    amount REAL NOT NULL,
    status TEXT NOT NULL,
    created TEXT DEFAULT CURRENT_TIMESTAMP
);
CREATE TABLE IF NOT EXISTS diagnoses(
    id INTEGER PRIMARY KEY,
    user_id INTEGER NOT NULL,
    result TEXT NOT NULL,
    created TEXT DEFAULT CURRENT_TIMESTAMP
);
CREATE TABLE IF NOT EXISTS posts(
    id INTEGER PRIMARY KEY,
    user_id INTEGER NOT NULL,
    body TEXT NOT NULL,
    created TEXT DEFAULT CURRENT_TIMESTAMP
);
CREATE TABLE IF NOT EXISTS subscriptions(
    id INTEGER PRIMARY KEY,
    user_id INTEGER NOT NULL REFERENCES users(id),
    tx_ref TEXT UNIQUE NOT NULL,
    plan TEXT NOT NULL DEFAULT 'premium-monthly',
    amount REAL NOT NULL,
    status TEXT NOT NULL DEFAULT 'pending',
    created TEXT DEFAULT CURRENT_TIMESTAMP
);
CREATE TABLE IF NOT EXISTS plans(
    id INTEGER PRIMARY KEY,
    code TEXT UNIQUE NOT NULL,
    name TEXT NOT NULL,
    price REAL NOT NULL CHECK(price >= 0),
    currency TEXT NOT NULL DEFAULT 'ETB',
    interval TEXT NOT NULL DEFAULT 'month',
    features TEXT NOT NULL DEFAULT '[]',
    active INTEGER NOT NULL DEFAULT 1,
    created TEXT DEFAULT CURRENT_TIMESTAMP,
    updated TEXT DEFAULT CURRENT_TIMESTAMP
);
CREATE TABLE IF NOT EXISTS payments(
    id INTEGER PRIMARY KEY,
    user_id INTEGER NOT NULL REFERENCES users(id),
    tx_ref TEXT UNIQUE NOT NULL,
    kind TEXT NOT NULL,
    plan_code TEXT,
    order_id INTEGER,
    amount REAL NOT NULL CHECK(amount >= 0),
    currency TEXT NOT NULL DEFAULT 'ETB',
    status TEXT NOT NULL DEFAULT 'pending',
    chapa_reference TEXT,
    payment_method TEXT,
    raw_status TEXT,
    created TEXT DEFAULT CURRENT_TIMESTAMP,
    updated TEXT DEFAULT CURRENT_TIMESTAMP
);
CREATE TABLE IF NOT EXISTS commissions(
    id INTEGER PRIMARY KEY,
    order_id INTEGER UNIQUE NOT NULL REFERENCES orders(id),
    gross_amount REAL NOT NULL,
    commission_rate REAL NOT NULL,
    commission_amount REAL NOT NULL,
    seller_amount REAL NOT NULL,
    status TEXT NOT NULL DEFAULT 'pending',
    created TEXT DEFAULT CURRENT_TIMESTAMP,
    updated TEXT DEFAULT CURRENT_TIMESTAMP
);
CREATE TABLE IF NOT EXISTS advertisements(
    id INTEGER PRIMARY KEY,
    user_id INTEGER NOT NULL REFERENCES users(id),
    product_id INTEGER REFERENCES products(id),
    title TEXT NOT NULL,
    amount REAL NOT NULL CHECK(amount > 0),
    status TEXT NOT NULL DEFAULT 'pending',
    starts_at TEXT,
    ends_at TEXT,
    created TEXT DEFAULT CURRENT_TIMESTAMP
);
CREATE TABLE IF NOT EXISTS refunds(
    id INTEGER PRIMARY KEY,
    payment_id INTEGER NOT NULL REFERENCES payments(id),
    amount REAL NOT NULL CHECK(amount > 0),
    status TEXT NOT NULL DEFAULT 'requested',
    reason TEXT DEFAULT '',
    chapa_reference TEXT,
    created TEXT DEFAULT CURRENT_TIMESTAMP,
    updated TEXT DEFAULT CURRENT_TIMESTAMP
);
CREATE TABLE IF NOT EXISTS payment_events(
    id INTEGER PRIMARY KEY,
    event_key TEXT UNIQUE NOT NULL,
    tx_ref TEXT,
    event TEXT,
    payload TEXT NOT NULL,
    signature TEXT,
    processed INTEGER NOT NULL DEFAULT 0,
    created TEXT DEFAULT CURRENT_TIMESTAMP,
    processed_at TEXT
);
"""

LOCATIONS = {
    "Addis Ababa": {"lat": 9.03, "lon": 38.74},
    "Bahir Dar": {"lat": 11.59, "lon": 37.39},
    "Hawassa": {"lat": 7.06, "lon": 38.48},
    "Mekelle": {"lat": 13.50, "lon": 39.47},
    "Jimma": {"lat": 7.67, "lon": 36.83},
}

SUPPORTED_LANGUAGES = {
    "English": "English",
    "Amharic": "Amharic (አማርኛ)",
    "Afaan Oromo": "Afaan Oromo",
    "Tigrinya": "Tigrinya (ትግርኛ)",
    "Somali": "Somali (Soomaali)",
    "Arabic": "Arabic (العربية)",
}
PREMIUM_AMOUNT = 99
DEFAULT_COMMISSION_RATE = 0.02


def get_db():
    if "db" not in g:
        g.db = sqlite3.connect(app.config.get("DB_PATH", DB_PATH))
        g.db.row_factory = sqlite3.Row
        g.db.execute("PRAGMA foreign_keys = ON")
    return g.db


@app.teardown_appcontext
def close_db(_error=None):
    if "db" in g:
        g.db.close()


def init_db():
    Path(app.config.get("DB_PATH", DB_PATH)).parent.mkdir(parents=True, exist_ok=True)
    connection = sqlite3.connect(app.config.get("DB_PATH", DB_PATH))
    connection.executescript(SCHEMA)
    columns = {row[1] for row in connection.execute("PRAGMA table_info(users)").fetchall()}
    if "language" not in columns:
        connection.execute("ALTER TABLE users ADD COLUMN language TEXT DEFAULT 'English'")
    migrations = {
        "orders": {
            "seller_id": "INTEGER",
            "currency": "TEXT DEFAULT 'ETB'",
            "paid_at": "TEXT",
            "refunded_amount": "REAL DEFAULT 0",
        },
        "subscriptions": {
            "starts_at": "TEXT",
            "expires_at": "TEXT",
            "cancelled_at": "TEXT",
            "renewal_status": "TEXT DEFAULT 'manual'",
        },
    }
    for table, additions in migrations.items():
        existing = {row[1] for row in connection.execute(f"PRAGMA table_info({table})").fetchall()}
        for column, definition in additions.items():
            if column not in existing:
                connection.execute(f"ALTER TABLE {table} ADD COLUMN {column} {definition}")
    connection.executemany(
        "INSERT OR IGNORE INTO plans(code,name,price,features) VALUES(?,?,?,?)",
        [
            ("free", "Free Farmer", 0, '["Dashboard", "Community access"]'),
            ("farmer-pro", "Farmer Pro", 99, '["AI tools", "History export", "Priority listings"]'),
            ("business-pro", "Business Pro", 499, '["Business tools", "Promoted listings", "Revenue reports"]'),
        ],
    )
    connection.commit()
    connection.close()


def query(sql, *args):
    return [dict(row) for row in get_db().execute(sql, args).fetchall()]


def execute(sql, *args):
    cursor = get_db().execute(sql, args)
    get_db().commit()
    return cursor.lastrowid


def error(message, status=400):
    return jsonify(error=message), status


def json_body():
    return request.get_json(silent=True) or {}


def csrf_token():
    token = session.get("csrf_token")
    if not token:
        token = secrets.token_urlsafe(32)
        session["csrf_token"] = token
    return token


def csrf_protected(function):
    @wraps(function)
    def wrapped(*args, **kwargs):
        expected = session.get("csrf_token")
        supplied = request.headers.get("X-CSRF-Token")
        if not expected or not supplied or not secrets.compare_digest(expected, supplied):
            return error("Your session needs to be refreshed. Please try again.", 403)
        return function(*args, **kwargs)

    return wrapped


def auth(function):
    @wraps(function)
    def wrapped(*args, **kwargs):
        if "uid" not in session:
            return error("Please log in to continue.", 401)
        return function(*args, **kwargs)

    return wrapped


def public_user(user):
    return {
        "id": user["id"],
        "name": user["name"],
        "email": user["email"],
        "phone": user.get("phone", "") or "",
        "farm_size": user.get("farm_size", "") or "",
        "region": user.get("region", "") or "",
        "bio": user.get("bio", "") or "",
        "language": user.get("language", "English") or "English",
        "created": user.get("created", ""),
        "is_admin": admin_email_allowed(user),
    }


def premium_status(user_id):
    active = query(
        "SELECT plan, amount, tx_ref, status, created FROM subscriptions "
        "WHERE user_id=? AND status='active' ORDER BY id DESC LIMIT 1",
        user_id,
    )
    latest = query(
        "SELECT plan, amount, tx_ref, status, created FROM subscriptions "
        "WHERE user_id=? ORDER BY id DESC LIMIT 1",
        user_id,
    )
    return {
        "active": bool(active),
        "plan": active[0]["plan"] if active else "free",
        "latest": latest[0] if latest else None,
        "amount": PREMIUM_AMOUNT,
        "currency": "ETB",
    }


def configured_plans(include_inactive=False):
    suffix = "" if include_inactive else " WHERE active=1"
    plans = query("SELECT * FROM plans" + suffix + " ORDER BY price, id")
    for plan in plans:
        try:
            plan["features"] = __import__("json").loads(plan.get("features") or "[]")
        except Exception:
            plan["features"] = []
    return plans


def admin_email_allowed(user):
    allowed = {item.strip().lower() for item in os.getenv("ADMIN_EMAILS", "").split(",") if item.strip()}
    return bool(user and user.get("email", "").lower() in allowed)


def admin_required(function):
    @wraps(function)
    @auth
    def wrapped(*args, **kwargs):
        if not admin_email_allowed(current_user()):
            return error("Administrator access is required.", 403)
        return function(*args, **kwargs)

    return wrapped


def utc_now():
    return datetime.now(timezone.utc).replace(microsecond=0).isoformat()


def payment_signature_valid(raw_body, supplied):
    secret = os.getenv("CHAPA_WEBHOOK_SECRET") or os.getenv("CHAPA_SECRET_KEY")
    if not secret or not supplied:
        return False
    expected = hmac.new(secret.encode(), raw_body, hashlib.sha256).hexdigest()
    return hmac.compare_digest(expected, supplied)


def language_instruction(language):
    return SUPPORTED_LANGUAGES.get(language, SUPPORTED_LANGUAGES["English"])


def current_user():
    users = query("SELECT * FROM users WHERE id = ?", session["uid"])
    return users[0] if users else None


def validate_text(value, label, limit=120, required=True):
    text = str(value or "").strip()
    if required and not text:
        raise ValueError(f"{label} is required.")
    if len(text) > limit:
        raise ValueError(f"{label} must be {limit} characters or fewer.")
    return text


def ai_configuration():
    if os.getenv("MANUS_API_URL") and os.getenv("MANUS_API_KEY"):
        return {"provider": "Manus AI", "configured": True, "vision": True}
    if os.getenv("ANTHROPIC_API_KEY"):
        return {"provider": "Anthropic", "configured": True, "vision": True}
    if os.getenv("OPENAI_API_KEY"):
        base_url = os.getenv("OPENAI_API_BASE", "https://api.openai.com/v1")
        default_vision = "manus.im" not in base_url
        vision = os.getenv("OPENAI_VISION_SUPPORTED", "1" if default_vision else "0") == "1"
        return {"provider": "OpenAI-compatible", "configured": True, "vision": vision}
    return {"provider": "AI provider", "configured": False, "vision": False}


def openai_content(content):
    if isinstance(content, str):
        return content
    converted = []
    for block in content:
        if block.get("type") == "text":
            converted.append({"type": "text", "text": block.get("text", "")})
        elif block.get("type") == "image":
            source = block.get("source", {})
            converted.append(
                {
                    "type": "image_url",
                    "image_url": {
                        "url": f"data:{source.get('media_type', 'image/jpeg')};base64,{source.get('data', '')}"
                    },
                }
            )
    return converted


def manus_image_url(source):
    api_url = os.getenv("MANUS_API_URL", "").rstrip("/")
    api_key = os.getenv("MANUS_API_KEY", "")
    if not api_url or not api_key:
        raise RuntimeError("Managed AI storage is not configured for image analysis.")
    media_type = source.get("media_type", "image/jpeg")
    extension = media_type.split("/")[-1].replace("jpeg", "jpg")
    owner = session.get("uid", "anonymous") if has_request_context() else "anonymous"
    path = f"private/diagnoses/{owner}/{secrets.token_hex(12)}.{extension}"
    headers = {"Authorization": "Bearer " + api_key}
    presign = requests.get(
        api_url + "/v1/storage/presign/put",
        params={"path": path},
        headers=headers,
        timeout=30,
    )
    presign.raise_for_status()
    upload_url = presign.json().get("url")
    if not upload_url:
        raise RuntimeError("Managed AI image storage did not return an upload URL.")
    upload = requests.put(
        upload_url,
        data=base64.b64decode(source.get("data", "")),
        headers={"Content-Type": media_type},
        timeout=30,
    )
    upload.raise_for_status()
    signed = requests.get(
        api_url + "/v1/storage/presign/get",
        params={"path": path, "expires": 300},
        headers=headers,
        timeout=30,
    )
    signed.raise_for_status()
    image_url = signed.json().get("url")
    if not image_url:
        raise RuntimeError("Managed AI image storage did not return a signed image URL.")
    return image_url


def manus_content(content):
    if isinstance(content, str):
        return content
    converted = []
    for block in content:
        if block.get("type") == "text":
            converted.append({"type": "text", "text": block.get("text", "")})
        elif block.get("type") == "image":
            converted.append(
                {
                    "type": "image_url",
                    "image_url": {"url": manus_image_url(block.get("source", {})), "detail": "auto"},
                }
            )
    return converted


def completion_text(payload):
    message = payload.get("choices", [{}])[0].get("message", {}).get("content", "")
    if isinstance(message, list):
        return "".join(block.get("text", "") for block in message if isinstance(block, dict))
    return message


def ask_ai(content):
    manus_url = os.getenv("MANUS_API_URL")
    manus_key = os.getenv("MANUS_API_KEY")
    if manus_url and manus_key:
        response = requests.post(
            manus_url.rstrip("/") + "/v1/chat/completions",
            timeout=90,
            headers={
                "Authorization": "Bearer " + manus_key,
                "content-type": "application/json",
            },
            json={
                "model": os.getenv("MANUS_AI_MODEL", "gemini-3.8-flash"),
                "max_tokens": 2000,
                "messages": [
                    {
                        "role": "system",
                        "content": (
                            "You advise Ethiopian farmers. Be practical and safe. Never claim a confirmed "
                            "diagnosis. Explain uncertainty and advise a local agronomist when unsure."
                        ),
                    },
                    {"role": "user", "content": manus_content(content)},
                ],
            },
        )
        response.raise_for_status()
        answer = completion_text(response.json())
        if not answer.strip():
            raise RuntimeError("Managed AI returned an empty response.")
        return answer

    anthropic_key = os.getenv("ANTHROPIC_API_KEY")
    if anthropic_key:
        response = requests.post(
            "https://api.anthropic.com/v1/messages",
            timeout=60,
            headers={
                "x-api-key": anthropic_key,
                "anthropic-version": "2023-06-01",
                "content-type": "application/json",
            },
            json={
                "model": os.getenv("AI_MODEL", "claude-3-5-sonnet-20241022"),
                "max_tokens": 2000,
                "system": (
                    "You advise Ethiopian farmers. Be practical and safe. Never claim a confirmed "
                    "diagnosis. Explain uncertainty and advise a local agronomist when unsure."
                ),
                "messages": [{"role": "user", "content": content}],
            },
        )
        response.raise_for_status()
        return "".join(block.get("text", "") for block in response.json().get("content", []))

    openai_key = os.getenv("OPENAI_API_KEY")
    if not openai_key:
        raise RuntimeError(
            "AI analysis is unavailable because the server-side AI provider is not configured. "
            "Add the managed Manus AI service, ANTHROPIC_API_KEY, or OPENAI_API_KEY to enable real analysis."
        )
    base_url = os.getenv("OPENAI_API_BASE", "https://api.openai.com/v1").rstrip("/")
    response = requests.post(
        base_url + "/chat/completions",
        timeout=60,
        headers={
            "Authorization": "Bearer " + openai_key,
            "content-type": "application/json",
        },
        json={
            "model": os.getenv("OPENAI_MODEL", "gpt-5-mini"),
            "max_tokens": 2000,
            "messages": [
                {
                    "role": "system",
                    "content": (
                        "You advise Ethiopian farmers. Be practical and safe. Never claim a confirmed "
                        "diagnosis. Explain uncertainty and advise a local agronomist when unsure."
                    ),
                },
                {"role": "user", "content": openai_content(content)},
            ],
        },
    )
    response.raise_for_status()
    return completion_text(response.json())


def weather_recommendations(payload):
    current = payload.get("current", {})
    daily = payload.get("daily", {})
    recommendations = []
    rain_today = float((daily.get("precipitation_sum") or [0])[0] or 0)
    humidity = float(current.get("relative_humidity_2m") or 0)
    temperature = float(current.get("temperature_2m") or 0)
    if rain_today >= 5:
        recommendations.append("Rain is forecast today; delay spraying and check drainage before field work.")
    elif humidity >= 82:
        recommendations.append("High humidity can increase fungal pressure; scout leaves early and avoid wet-canopy work.")
    else:
        recommendations.append("Conditions look suitable for routine scouting; check soil moisture before irrigating.")
    if temperature >= 30:
        recommendations.append("Plan strenuous field work and irrigation for the cooler morning hours.")
    elif temperature <= 10:
        recommendations.append("Cool conditions are expected; protect sensitive seedlings and monitor overnight lows.")
    else:
        recommendations.append("Moderate temperatures support field activity, but confirm conditions on your farm.")
    return recommendations


def comparison_rows(products):
    groups = {}
    for product in products:
        key = product["crop"].strip().lower()
        item = groups.setdefault(
            key,
            {
                "crop": product["crop"],
                "listings": 0,
                "min_price": product["price"],
                "max_price": product["price"],
                "average_price": 0,
                "unit": product.get("unit") or "kg",
                "locations": set(),
            },
        )
        item["listings"] += 1
        item["min_price"] = min(item["min_price"], product["price"])
        item["max_price"] = max(item["max_price"], product["price"])
        item["average_price"] += product["price"]
        item["locations"].add(product["location"])
    rows = []
    for item in groups.values():
        count = item["listings"]
        rows.append(
            {
                "crop": item["crop"],
                "listings": count,
                "min_price": round(item["min_price"], 2),
                "max_price": round(item["max_price"], 2),
                "average_price": round(item["average_price"] / count, 2),
                "unit": item["unit"],
                "locations": sorted(item["locations"]),
                "source": "AgriLink community listings",
            }
        )
    return sorted(rows, key=lambda row: row["crop"].lower())


@app.get("/")
def home():
    return send_from_directory(str(BASE_DIR / "static"), "index.html")


@app.get("/manus-routes.json")
def routes_manifest():
    return send_from_directory(BASE_DIR, "manus-routes.json")


@app.get("/api/health")
def health():
    return jsonify(ok=True, service="AgriLink AI")


@app.get("/api/csrf")
def get_csrf():
    return jsonify(token=csrf_token())


@app.get("/api/me")
def me():
    user = current_user() if "uid" in session else None
    return jsonify(
        user=public_user(user) if user else None,
        ai=ai_configuration(),
        payments=bool(os.getenv("CHAPA_SECRET_KEY")),
        premium=premium_status(user["id"]) if user else None,
    )


@app.post("/api/<any(register,login):mode>")
def account(mode):
    data = json_body()
    email = str(data.get("email", "")).strip().lower()
    password = str(data.get("password", ""))
    if "@" not in email or len(password) < 8:
        return error("Enter a valid email and a password with at least 8 characters.")
    if mode == "register":
        try:
            name = validate_text(data.get("name"), "Name", 80)
            language = str(data.get("language", "English")).strip()
            if language not in SUPPORTED_LANGUAGES:
                language = "English"
            execute(
                "INSERT INTO users(name, email, password, language) VALUES(?,?,?,?)",
                name,
                email,
                generate_password_hash(password),
                language,
            )
        except ValueError as exc:
            return error(str(exc))
        except sqlite3.IntegrityError:
            return error("That email is already registered. Try logging in instead.")
    users = query("SELECT * FROM users WHERE email = ?", email)
    if not users or not check_password_hash(users[0]["password"], password):
        return error("Email or password is incorrect.", 401)
    session.clear()
    session["uid"] = users[0]["id"]
    csrf_token()
    return jsonify(user=public_user(users[0]), ai=ai_configuration(), payments=bool(os.getenv("CHAPA_SECRET_KEY")), csrf=csrf_token())


@app.post("/api/logout")
@auth
@csrf_protected
def logout():
    session.clear()
    return jsonify(ok=True)


@app.route("/api/profile", methods=["GET", "PUT"])
@auth
def profile():
    if request.method == "GET":
        return jsonify(user=public_user(current_user()))
    if not session.get("csrf_token") or not secrets.compare_digest(session["csrf_token"], request.headers.get("X-CSRF-Token", "")):
        return error("Your session needs to be refreshed. Please try again.", 403)
    data = json_body()
    try:
        name = validate_text(data.get("name"), "Name", 80)
        phone = validate_text(data.get("phone"), "Phone", 40, required=False)
        farm_size = validate_text(data.get("farm_size"), "Farm size", 40, required=False)
        region = validate_text(data.get("region"), "Region", 80, required=False)
        bio = validate_text(data.get("bio"), "Bio", 280, required=False)
    except ValueError as exc:
        return error(str(exc))
    execute(
        "UPDATE users SET name=?, phone=?, farm_size=?, region=?, bio=? WHERE id=?",
        name,
        phone,
        farm_size,
        region,
        bio,
        session["uid"],
    )
    return jsonify(user=public_user(current_user()))


@app.put("/api/preferences")
@auth
@csrf_protected
def preferences():
    language = str(json_body().get("language", "English")).strip()
    if language not in SUPPORTED_LANGUAGES:
        return error("Choose one of the supported languages.")
    execute("UPDATE users SET language=? WHERE id=?", language, session["uid"])
    return jsonify(user=public_user(current_user()))


@app.post("/api/chat")
@auth
@csrf_protected
def chat():
    data = json_body()
    try:
        question = validate_text(data.get("question"), "Question", 2000)
        language = validate_text(data.get("lang", "English"), "Language", 40)
    except ValueError as exc:
        return error(str(exc))
    return jsonify(
        answer=ask_ai(f"Answer in {language_instruction(language)}. Question: {question}"),
        source=ai_configuration()["provider"],
    )


@app.post("/api/diagnose")
@auth
@csrf_protected
def diagnose():
    if not ai_configuration()["vision"]:
        return error(
            "Crop image analysis is unavailable because the configured AI provider is text-only. "
            "Use Anthropic or a vision-capable OpenAI provider for Crop Doctor.",
            503,
        )
    uploaded = request.files.get("image")
    if not uploaded or uploaded.mimetype not in ("image/jpeg", "image/png", "image/webp"):
        return error("Upload a JPG, PNG, or WEBP image up to 5 MB.")
    image_data = base64.b64encode(uploaded.read()).decode()
    prompt = (
        f"In {language_instruction(request.form.get('lang', 'English'))}, review this crop image. Describe visible symptoms, "
        "possible diseases or pests, visual evidence, uncertainty, and safe next steps. "
        "Do not claim a confirmed diagnosis."
    )
    answer = ask_ai(
        [
            {"type": "image", "source": {"type": "base64", "media_type": uploaded.mimetype, "data": image_data}},
            {"type": "text", "text": prompt},
        ]
    )
    execute("INSERT INTO diagnoses(user_id, result) VALUES(?,?)", session["uid"], answer)
    return jsonify(answer=answer, source=ai_configuration()["provider"], disclaimer="AI suggestions are not a confirmed diagnosis.")


@app.get("/api/weather")
def weather():
    location_name = request.args.get("location", "Addis Ababa")
    location = LOCATIONS.get(location_name)
    if not location:
        try:
            location = {"lat": float(request.args["lat"]), "lon": float(request.args["lon"])}
            location_name = "Selected location"
        except (KeyError, ValueError):
            return error("Choose a supported location or provide valid coordinates.")
    response = requests.get(
        "https://api.open-meteo.com/v1/forecast",
        timeout=15,
        params={
            "latitude": location["lat"],
            "longitude": location["lon"],
            "timezone": "Africa/Addis_Ababa",
            "forecast_days": 5,
            "current": "temperature_2m,relative_humidity_2m,precipitation,wind_speed_10m,weather_code",
            "daily": "temperature_2m_max,temperature_2m_min,precipitation_sum,precipitation_probability_max",
        },
    )
    response.raise_for_status()
    payload = response.json()
    return jsonify(
        source="Open-Meteo",
        location=location_name,
        coordinates=location,
        current=payload.get("current", {}),
        daily=payload.get("daily", {}),
        recommendations=weather_recommendations(payload),
        disclaimer="Forecast data is live from Open-Meteo; recommendations are general guidance, not agronomic advice.",
    )


@app.get("/api/data")
@auth
def data():
    products = query(
        """SELECT p.*, u.name AS seller, u.email AS seller_email
           FROM products p JOIN users u ON u.id = p.user_id ORDER BY p.id DESC"""
    )
    posts = query(
        """SELECT p.body, p.created, u.name FROM posts p
           JOIN users u ON u.id = p.user_id ORDER BY p.id DESC LIMIT 40"""
    )
    diagnoses = query("SELECT result, created FROM diagnoses WHERE user_id=? ORDER BY id DESC", session["uid"])
    orders = query(
        """SELECT o.tx_ref, o.amount, o.status, o.created, p.crop, p.location
           FROM orders o JOIN products p ON p.id=o.product_id
           WHERE o.user_id=? ORDER BY o.id DESC""",
        session["uid"],
    )
    stats = query("SELECT crop AS label, COUNT(*) AS n FROM products GROUP BY crop ORDER BY n DESC")
    user = current_user()
    return jsonify(
        user=public_user(user),
        products=products,
        posts=posts,
        diagnoses=diagnoses,
        orders=orders,
        stats=stats,
        price_comparison=comparison_rows(products),
        ai=ai_configuration(),
        payments=bool(os.getenv("CHAPA_SECRET_KEY")),
        premium=premium_status(session["uid"]),
        plans=configured_plans(),
        billing_payments=query("SELECT tx_ref, kind, plan_code, amount, currency, status, payment_method, created FROM payments WHERE user_id=? ORDER BY id DESC LIMIT 50", session["uid"]),
        is_admin=admin_email_allowed(user),
    )


@app.post("/api/products")
@auth
@csrf_protected
def add_product():
    data = json_body()
    try:
        crop = validate_text(data.get("crop"), "Crop", 80)
        location = validate_text(data.get("location"), "Location", 80)
        unit = validate_text(data.get("unit", "kg"), "Unit", 20)
        quantity = float(data.get("quantity", 0) or 0)
        price = float(data.get("price") or 0)
        if quantity < 0 or quantity > 1e9 or not 0 < price < 1e9:
            raise ValueError("Enter a valid positive price and a non-negative quantity.")
    except (TypeError, ValueError) as exc:
        return error(str(exc) or "Enter a valid crop, quantity, location, and price.")
    execute(
        "INSERT INTO products(user_id,crop,quantity,unit,location,price) VALUES(?,?,?,?,?,?)",
        session["uid"],
        crop,
        quantity,
        unit,
        location,
        price,
    )
    return jsonify(ok=True)


@app.post("/api/posts")
@auth
@csrf_protected
def add_post():
    try:
        text = validate_text(json_body().get("body"), "Post", 1000)
    except ValueError as exc:
        return error(str(exc))
    execute("INSERT INTO posts(user_id,body) VALUES(?,?)", session["uid"], text)
    return jsonify(ok=True)


def chapa(method, path, **kwargs):
    key = os.getenv("CHAPA_SECRET_KEY")
    if not key:
        raise RuntimeError("Payments are not configured. No money moved.")
    response = requests.request(
        method,
        "https://api.chapa.co/v1/transaction/" + path,
        timeout=30,
        headers={"Authorization": "Bearer " + key},
        **kwargs,
    )
    response.raise_for_status()
    return response.json()


def checkout_customer(user):
    parts = (user.get("name") or "AgriLink Farmer").split(None, 1)
    return {
        "email": user["email"],
        "first_name": parts[0][:60],
        "last_name": (parts[1] if len(parts) > 1 else "Farmer")[:60],
        **({"phone_number": user["phone"]} if user.get("phone") else {}),
    }


def exact_payment_match(result, payment):
    return (
        result.get("status") == "success"
        and str(result.get("currency", "ETB")).upper() == str(payment["currency"]).upper()
        and abs(float(result.get("amount", 0) or 0) - float(payment["amount"])) < 0.01
        and str(result.get("tx_ref") or result.get("reference") or payment["tx_ref"]) == payment["tx_ref"]
    )


def apply_verified_payment(payment, result):
    """Apply a verified payment exactly once; callers have already checked amount/currency."""
    now = utc_now()
    execute(
        "UPDATE payments SET status='paid', chapa_reference=?, payment_method=?, raw_status=?, updated=? WHERE id=? AND status!='paid'",
        result.get("reference") or result.get("ref_id"),
        result.get("payment_method"),
        result.get("status"),
        now,
        payment["id"],
    )
    if payment["kind"] == "subscription":
        start = datetime.now(timezone.utc)
        expires = start + timedelta(days=31)
        execute(
            "UPDATE subscriptions SET status='active', starts_at=?, expires_at=?, renewal_status='manual' WHERE tx_ref=?",
            start.replace(microsecond=0).isoformat(),
            expires.replace(microsecond=0).isoformat(),
            payment["tx_ref"],
        )
    elif payment["kind"] == "order" and payment.get("order_id"):
        order = query("SELECT * FROM orders WHERE id=?", payment["order_id"])
        if order:
            execute("UPDATE orders SET status='paid', paid_at=?, currency='ETB' WHERE id=?", now, payment["order_id"])
            rate = float(os.getenv("MARKETPLACE_COMMISSION_RATE", DEFAULT_COMMISSION_RATE))
            gross = float(order[0]["amount"])
            commission = round(gross * rate, 2)
            execute(
                "INSERT OR IGNORE INTO commissions(order_id,gross_amount,commission_rate,commission_amount,seller_amount,status) VALUES(?,?,?,?,?,?)",
                payment["order_id"],
                gross,
                rate,
                commission,
                round(gross - commission, 2),
                "pending_settlement",
            )
    elif payment["kind"] == "advertisement" and payment.get("order_id"):
        execute("UPDATE advertisements SET status='active' WHERE id=?", payment["order_id"])


def verify_payment_record(tx_ref, expected_user_id=None):
    payments = query("SELECT * FROM payments WHERE tx_ref=?", tx_ref)
    if not payments:
        return None, {"status": "not_found"}
    payment = payments[0]
    if expected_user_id is not None and payment["user_id"] != expected_user_id:
        return None, {"status": "not_found"}
    result = chapa("GET", "verify/" + quote(tx_ref, safe="")).get("data", {})
    if exact_payment_match(result, payment):
        apply_verified_payment(payment, result)
        return payment, result
    execute(
        "UPDATE payments SET status=?, raw_status=?, updated=? WHERE id=? AND status='pending'",
        result.get("status", "failed"),
        result.get("status", "unknown"),
        utc_now(),
        payment["id"],
    )
    return payment, result


@app.get("/api/plans")
def plans():
    return jsonify(plans=configured_plans())


@app.get("/api/billing")
@auth
def billing():
    subscriptions = query(
        "SELECT s.*, p.name AS plan_name, p.currency FROM subscriptions s "
        "LEFT JOIN plans p ON p.code=s.plan WHERE s.user_id=? ORDER BY s.id DESC",
        session["uid"],
    )
    payments = query(
        "SELECT tx_ref, kind, plan_code, order_id, amount, currency, status, payment_method, created, updated "
        "FROM payments WHERE user_id=? ORDER BY id DESC LIMIT 100",
        session["uid"],
    )
    return jsonify(plans=configured_plans(), subscriptions=subscriptions, payments=payments)


@app.post("/api/billing/checkout")
@auth
@csrf_protected
def billing_checkout():
    data = json_body()
    plan_code = str(data.get("plan_code", "")).strip().lower()
    selected = query("SELECT * FROM plans WHERE code=? AND active=1", plan_code)
    if not selected:
        return error("That plan is not available.", 404)
    plan = selected[0]
    if float(plan["price"]) <= 0:
        return error("The Free Farmer plan does not require checkout.")
    user = current_user()
    reference = "agri-plan-" + secrets.token_hex(10)
    return_url = os.getenv("BASE_URL", request.host_url.rstrip("/")) + "?payment_ref=" + quote(reference)
    checkout = chapa(
        "POST",
        "initialize",
        json={
            **checkout_customer(user),
            "amount": str(plan["price"]),
            "currency": plan["currency"],
            "tx_ref": reference,
            "callback_url": os.getenv("BASE_URL", request.host_url.rstrip("/")) + "/api/chapa/callback",
            "return_url": return_url,
            "customization": {"title": plan["name"], "description": "AgriLink AI subscription"},
            "meta": {"user_id": session["uid"], "plan_code": plan_code},
        },
    )
    execute(
        "INSERT INTO payments(user_id,tx_ref,kind,plan_code,amount,currency,status) VALUES(?,?,?,?,?,?,?)",
        session["uid"], reference, "subscription", plan_code, plan["price"], plan["currency"], "pending",
    )
    execute(
        "INSERT INTO subscriptions(user_id,tx_ref,plan,amount,status) VALUES(?,?,?,?,?)",
        session["uid"], reference, plan_code, plan["price"], "pending",
    )
    return jsonify(url=checkout["data"]["checkout_url"], reference=reference, plan=plan)


@app.post("/api/billing/verify/<reference>")
@auth
@csrf_protected
def billing_verify(reference):
    payment, result = verify_payment_record(reference, session["uid"])
    if not payment:
        return error("Payment not found.", 404)
    return jsonify(ok=True, payment_status=result.get("status", "unknown"), billing=billing().get_json())


@app.get("/api/chapa/callback")
def chapa_callback():
    reference = request.args.get("trx_ref") or request.args.get("tx_ref")
    if not reference:
        return error("Missing transaction reference.", 400)
    _payment, result = verify_payment_record(reference)
    target = os.getenv("BASE_URL", request.host_url.rstrip("/"))
    return jsonify(ok=bool(result.get("status") == "success"), reference=reference, status=result.get("status", "unknown"), return_url=target)


@app.post("/api/chapa/webhook")
def chapa_webhook():
    raw = request.get_data()
    signature = request.headers.get("x-chapa-signature") or request.headers.get("chapa-signature")
    if not payment_signature_valid(raw, signature):
        return error("Invalid webhook signature.", 401)
    payload = request.get_json(silent=True) or {}
    tx_ref = str(payload.get("tx_ref") or payload.get("reference") or "")
    event_key = hashlib.sha256(raw).hexdigest()
    try:
        execute(
            "INSERT INTO payment_events(event_key,tx_ref,event,payload,signature) VALUES(?,?,?,?,?)",
            event_key, tx_ref, payload.get("event", ""), raw.decode("utf-8"), signature,
        )
    except sqlite3.IntegrityError:
        return jsonify(ok=True, duplicate=True)
    if tx_ref:
        payment = query("SELECT * FROM payments WHERE tx_ref=?", tx_ref)
        if payment:
            _record, verified = verify_payment_record(tx_ref)
            execute("UPDATE payment_events SET processed=1, processed_at=? WHERE event_key=?", utc_now(), event_key)
            return jsonify(ok=True, status=verified.get("status", "unknown"))
    execute("UPDATE payment_events SET processed=1, processed_at=? WHERE event_key=?", utc_now(), event_key)
    return jsonify(ok=True, ignored=True)


@app.get("/api/billing/transactions")
@auth
def billing_transactions():
    return jsonify(payments=query("SELECT * FROM payments WHERE user_id=? ORDER BY id DESC", session["uid"]))


@app.post("/api/billing/refunds/<int:payment_id>")
@auth
@csrf_protected
def request_refund(payment_id):
    payment = query("SELECT * FROM payments WHERE id=? AND user_id=? AND status='paid'", payment_id, session["uid"])
    if not payment:
        return error("Paid payment not found.", 404)
    data = json_body()
    reason = validate_text(data.get("reason", "Customer requested refund"), "Reason", 300, required=False)
    refund_id = execute("INSERT INTO refunds(payment_id,amount,reason) VALUES(?,?,?)", payment_id, payment[0]["amount"], reason)
    return jsonify(ok=True, refund_id=refund_id, status="requested")


@app.post("/api/products/<int:product_id>/promote")
@auth
@csrf_protected
def promote_product(product_id):
    product = query("SELECT * FROM products WHERE id=? AND user_id=?", product_id, session["uid"])
    if not product:
        return error("Listing not found.", 404)
    amount = float(json_body().get("amount") or os.getenv("PROMOTED_LISTING_PRICE", "25"))
    if amount <= 0:
        return error("Promoted listing amount must be positive.")
    reference = "agri-ad-" + secrets.token_hex(10)
    return_url = os.getenv("BASE_URL", request.host_url.rstrip("/")) + "?payment_ref=" + quote(reference)
    checkout = chapa(
        "POST", "initialize",
        json={**checkout_customer(current_user()), "amount": str(amount), "currency": "ETB", "tx_ref": reference,
              "callback_url": os.getenv("BASE_URL", request.host_url.rstrip("/")) + "/api/chapa/callback", "return_url": return_url,
              "customization": {"title": "Promoted AgriLink listing", "description": product[0]["crop"]}},
    )
    ad_id = execute("INSERT INTO advertisements(user_id,product_id,title,amount) VALUES(?,?,?,?)", session["uid"], product_id, product[0]["crop"], amount)
    execute("INSERT INTO payments(user_id,tx_ref,kind,order_id,amount,currency,status) VALUES(?,?,?,?,?,?,?)", session["uid"], reference, "advertisement", ad_id, amount, "ETB", "pending")
    return jsonify(url=checkout["data"]["checkout_url"], reference=reference, advertisement_id=ad_id)


@app.get("/api/admin/summary")
@admin_required
def admin_summary():
    totals = query("SELECT COALESCE(SUM(CASE WHEN status='paid' THEN amount ELSE 0 END),0) AS gross, COUNT(*) AS payments, SUM(status='paid') AS successful, SUM(status IN ('failed','cancelled')) AS failed FROM payments")[0]
    by_kind = query("SELECT kind, COALESCE(SUM(CASE WHEN status='paid' THEN amount ELSE 0 END),0) AS amount, COUNT(*) AS count FROM payments GROUP BY kind ORDER BY amount DESC")
    commissions = query("SELECT COALESCE(SUM(commission_amount),0) AS amount FROM commissions WHERE status!='refunded'")[0]["amount"]
    active = query("SELECT COUNT(*) AS count FROM subscriptions WHERE status='active' AND (expires_at IS NULL OR expires_at>?)", utc_now())[0]["count"]
    refunds = query("SELECT COALESCE(SUM(amount),0) AS amount, COUNT(*) AS count FROM refunds WHERE status IN ('requested','approved','paid')")[0]
    return jsonify(gross_revenue=totals["gross"], net_revenue=round(float(totals["gross"])-float(refunds["amount"]),2), marketplace_commissions=commissions, active_subscriptions=active, refunds=refunds, payment_counts=totals, by_kind=by_kind)


@app.get("/api/admin/payments")
@admin_required
def admin_payments():
    return jsonify(payments=query("SELECT p.*, u.email FROM payments p JOIN users u ON u.id=p.user_id ORDER BY p.id DESC LIMIT 500"))


@app.get("/api/admin/plans")
@admin_required
def admin_plans():
    return jsonify(plans=configured_plans(True))


@app.put("/api/admin/plans/<code>")
@admin_required
@csrf_protected
def admin_update_plan(code):
    data = json_body()
    plan = query("SELECT * FROM plans WHERE code=?", code)
    if not plan:
        return error("Plan not found.", 404)
    try:
        price = float(data.get("price", plan[0]["price"]))
        if price < 0:
            raise ValueError
        name = validate_text(data.get("name", plan[0]["name"]), "Plan name", 100)
        features = data.get("features", json.loads(plan[0]["features"] or "[]"))
        if not isinstance(features, list):
            raise ValueError
    except (TypeError, ValueError, json.JSONDecodeError):
        return error("Enter a valid plan name, non-negative price, and feature list.")
    execute("UPDATE plans SET name=?, price=?, features=?, active=?, updated=? WHERE code=?", name, price, json.dumps(features), int(bool(data.get("active", plan[0]["active"]))), utc_now(), code)
    return jsonify(plan=configured_plans(True))


@app.get("/api/admin/reports/revenue.csv")
@admin_required
def admin_revenue_csv():
    rows = query("SELECT created, kind, tx_ref, amount, currency, status, plan_code, order_id FROM payments ORDER BY id ASC")
    output = io.StringIO(); writer = csv.writer(output)
    writer.writerow(["created", "kind", "reference", "amount", "currency", "status", "plan", "order_id"])
    for row in rows:
        writer.writerow([row[key] for key in ("created", "kind", "tx_ref", "amount", "currency", "status", "plan_code", "order_id")])
    return Response(output.getvalue(), mimetype="text/csv", headers={"Content-Disposition": "attachment; filename=agrilink-revenue.csv"})


@app.post("/api/pay/<int:product_id>")
@auth
@csrf_protected
def pay(product_id):
    products = query("SELECT * FROM products WHERE id=?", product_id)
    if not products:
        return error("Listing not found.", 404)
    product = products[0]
    reference = "agri-" + secrets.token_hex(8)
    checkout = chapa(
        "POST",
        "initialize",
        json={
            **checkout_customer(current_user()),
            "amount": str(product["price"]),
            "currency": "ETB",
            "tx_ref": reference,
            "callback_url": os.getenv("BASE_URL", request.host_url.rstrip("/")) + "/api/chapa/callback",
            "return_url": os.getenv("BASE_URL", "http://localhost:5000"),
        },
    )
    order_id = execute(
        "INSERT INTO orders(user_id,product_id,seller_id,tx_ref,amount,currency,status) VALUES(?,?,?,?,?,?,?)",
        session["uid"],
        product_id,
        product["user_id"],
        reference,
        product["price"],
        "ETB",
        "pending",
    )
    execute(
        "INSERT INTO payments(user_id,tx_ref,kind,order_id,amount,currency,status) VALUES(?,?,?,?,?,?,?)",
        session["uid"], reference, "order", order_id, product["price"], "ETB", "pending",
    )
    return jsonify(url=checkout["data"]["checkout_url"], reference=reference)


@app.post("/api/premium/checkout")
@auth
@csrf_protected
def premium_checkout():
    status = premium_status(session["uid"])
    if status["active"]:
        return error("Premium is already active on this account.")
    reference = "agripremium-" + secrets.token_hex(8)
    return_url = os.getenv("BASE_URL", request.host_url.rstrip("/")) + "?premium_ref=" + quote(reference)
    checkout = chapa(
        "POST",
        "initialize",
        json={
            "amount": str(PREMIUM_AMOUNT),
            "currency": "ETB",
            "tx_ref": reference,
            **checkout_customer(current_user()),
            "callback_url": os.getenv("BASE_URL", request.host_url.rstrip("/")) + "/api/chapa/callback",
            "return_url": return_url,
            "customization": {
                "title": "AgriLink AI Premium",
                "description": "One month of premium AgriLink history tools",
            },
        },
    )
    execute(
        "INSERT INTO subscriptions(user_id,tx_ref,plan,amount,status) VALUES(?,?,?,?,?)",
        session["uid"],
        reference,
        "farmer-pro",
        PREMIUM_AMOUNT,
        "pending",
    )
    execute(
        "INSERT INTO payments(user_id,tx_ref,kind,plan_code,amount,currency,status) VALUES(?,?,?,?,?,?,?)",
        session["uid"], reference, "subscription", "farmer-pro", PREMIUM_AMOUNT, "ETB", "pending",
    )
    return jsonify(url=checkout["data"]["checkout_url"], reference=reference, amount=PREMIUM_AMOUNT, currency="ETB")


@app.post("/api/premium/verify/<reference>")
@auth
@csrf_protected
def premium_verify(reference):
    subscriptions = query(
        "SELECT * FROM subscriptions WHERE tx_ref=? AND user_id=?",
        reference,
        session["uid"],
    )
    if not subscriptions:
        return error("Premium payment not found for this account.", 404)
    payment, result = verify_payment_record(reference, session["uid"])
    if not payment and result.get("status") == "not_found":
        result = chapa("GET", "verify/" + quote(reference, safe="")).get("data", {})
    return jsonify(ok=True, payment_status=result.get("status", "unknown"), premium=premium_status(session["uid"]))


@app.get("/api/history/export")
@auth
def export_history():
    if not premium_status(session["uid"])["active"]:
        return error("History export is a Premium feature. Upgrade this account first.", 403)
    diagnoses = query("SELECT created, result FROM diagnoses WHERE user_id=? ORDER BY id ASC", session["uid"])
    orders = query(
        """SELECT o.created, o.status, o.amount, o.tx_ref, p.crop, p.location
           FROM orders o JOIN products p ON p.id=o.product_id
           WHERE o.user_id=? ORDER BY o.id ASC""",
        session["uid"],
    )
    output = io.StringIO()
    writer = csv.writer(output)
    writer.writerow(["type", "created", "status", "crop", "location", "amount_etb", "reference", "details"])
    for item in diagnoses:
        writer.writerow(["crop_diagnosis", item["created"], "saved", "", "", "", "", item["result"]])
    for item in orders:
        writer.writerow(
            [
                "marketplace_order",
                item["created"],
                item["status"],
                item["crop"],
                item["location"],
                item["amount"],
                item["tx_ref"],
                "",
            ]
        )
    return Response(
        output.getvalue(),
        mimetype="text/csv",
        headers={"Content-Disposition": "attachment; filename=agrilink-history.csv"},
    )


@app.post("/api/verify/<reference>")
@auth
@csrf_protected
def verify(reference):
    orders = query("SELECT * FROM orders WHERE tx_ref=? AND user_id=?", reference, session["uid"])
    if not orders:
        return error("Order not found.", 404)
    payment, result = verify_payment_record(reference, session["uid"])
    if not payment:
        result = chapa("GET", "verify/" + quote(reference, safe="")).get("data", {})
    return jsonify(ok=True, status=result.get("status", "unknown"))


@app.errorhandler(RuntimeError)
@app.errorhandler(requests.RequestException)
def upstream(exc):
    if isinstance(exc, RuntimeError):
        return error(str(exc), 503)
    return error("The external service is unavailable right now. Try again later.", 502)


@app.errorhandler(413)
def too_large(_exc):
    return error("The uploaded file is larger than 5 MB.", 413)


init_db()

if __name__ == "__main__":
    app.run(host="0.0.0.0", port=int(os.getenv("PORT", "3000")))
