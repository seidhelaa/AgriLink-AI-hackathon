import os
import tempfile
import unittest
from unittest.mock import patch


class AgriLinkApiTests(unittest.TestCase):
    def setUp(self):
        self.temp_dir = tempfile.TemporaryDirectory()
        os.environ["PUBLIC_PREVIEW"] = "0"
        os.environ.pop("ANTHROPIC_API_KEY", None)
        os.environ.pop("OPENAI_API_KEY", None)
        os.environ.pop("OPENAI_API_BASE", None)
        os.environ.pop("MANUS_API_URL", None)
        os.environ.pop("MANUS_API_KEY", None)
        from app import app, init_db

        self.app = app
        self.app.config.update(TESTING=True, DB_PATH=os.path.join(self.temp_dir.name, "test.db"))
        init_db()
        self.client = self.app.test_client()
        self.csrf = self.client.get("/api/csrf").get_json()["token"]

    def tearDown(self):
        self.temp_dir.cleanup()

    def headers(self):
        return {"X-CSRF-Token": self.csrf, "Content-Type": "application/json"}

    def test_health_and_route_manifest(self):
        self.assertEqual(self.client.get("/api/health").status_code, 200)
        manifest = self.client.get("/manus-routes.json")
        self.assertEqual(manifest.get_json()["routes"][0]["path"], "/")
        manifest.close()

    def test_register_profile_listing_and_price_comparison(self):
        response = self.client.post(
            "/api/register",
            json={"name": "Aster Farmer", "email": "aster@example.com", "password": "securepass"},
        )
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.get_json()["user"]["name"], "Aster Farmer")
        self.csrf = response.get_json()["csrf"]

        profile = self.client.put(
            "/api/profile",
            json={"name": "Aster Farmer", "region": "Bahir Dar", "farm_size": "2 hectares", "phone": "0911000000", "bio": "Teff grower"},
            headers=self.headers(),
        )
        self.assertEqual(profile.status_code, 200)
        self.assertEqual(profile.get_json()["user"]["region"], "Bahir Dar")

        listing = self.client.post(
            "/api/products",
            json={"crop": "Teff", "quantity": 100, "unit": "kg", "location": "Bahir Dar", "price": 1200},
            headers=self.headers(),
        )
        self.assertEqual(listing.status_code, 200)

        post = self.client.post("/api/posts", json={"body": "Scout leaves before spraying."}, headers=self.headers())
        self.assertEqual(post.status_code, 200)

        data = self.client.get("/api/data")
        self.assertEqual(data.status_code, 200)
        self.assertEqual(data.get_json()["price_comparison"][0]["average_price"], 1200)
        self.assertEqual(len(data.get_json()["posts"]), 1)

    def test_accounts_keep_separate_history_and_language_after_logout_login(self):
        first = self.client.post(
            "/api/register",
            json={
                "name": "First Farmer",
                "email": "first@example.com",
                "password": "securepass",
                "language": "Afaan Oromo",
            },
        )
        self.assertEqual(first.status_code, 200)
        self.csrf = first.get_json()["csrf"]
        self.assertEqual(first.get_json()["user"]["language"], "Afaan Oromo")
        from app import execute

        with self.app.app_context():
            execute("INSERT INTO diagnoses(user_id,result) VALUES(?,?)", first.get_json()["user"]["id"], "First private scan")
        self.assertEqual(len(self.client.get("/api/data").get_json()["diagnoses"]), 1)

        logout = self.client.post("/api/logout", headers=self.headers())
        self.assertEqual(logout.status_code, 200)
        self.csrf = self.client.get("/api/csrf").get_json()["token"]
        second = self.client.post(
            "/api/register",
            json={"name": "Second Farmer", "email": "second@example.com", "password": "securepass", "language": "Tigrinya"},
        )
        self.assertEqual(second.status_code, 200)
        self.csrf = second.get_json()["csrf"]
        self.assertEqual(second.get_json()["user"]["language"], "Tigrinya")
        self.assertEqual(self.client.get("/api/data").get_json()["diagnoses"], [])

        self.client.post("/api/logout", headers=self.headers())
        self.csrf = self.client.get("/api/csrf").get_json()["token"]
        login = self.client.post("/api/login", json={"email": "first@example.com", "password": "securepass"})
        self.assertEqual(login.status_code, 200)
        self.csrf = login.get_json()["csrf"]
        self.assertEqual(login.get_json()["user"]["language"], "Afaan Oromo")
        self.assertEqual(self.client.get("/api/data").get_json()["diagnoses"][0]["result"], "First private scan")

        preferences = self.client.put("/api/preferences", json={"language": "Somali"}, headers=self.headers())
        self.assertEqual(preferences.status_code, 200)
        self.assertEqual(preferences.get_json()["user"]["language"], "Somali")

    @patch("app.chapa")
    def test_premium_checkout_and_verified_history_export(self, mocked_chapa):
        response = self.client.post(
            "/api/register",
            json={"name": "Premium Farmer", "email": "premium@example.com", "password": "securepass"},
        )
        self.assertEqual(response.status_code, 200)
        self.csrf = response.get_json()["csrf"]

        with patch.dict(os.environ, {"CHAPA_SECRET_KEY": "test-chapa", "BASE_URL": "https://agrilink.example"}):
            mocked_chapa.return_value = {"data": {"checkout_url": "https://checkout.example/premium"}}
            checkout = self.client.post("/api/premium/checkout", json={}, headers=self.headers())
            self.assertEqual(checkout.status_code, 200)
            reference = checkout.get_json()["reference"]
            self.assertEqual(checkout.get_json()["amount"], 199)
            self.assertEqual(self.client.get("/api/data").get_json()["premium"]["active"], False)

            from app import execute

            with self.app.app_context():
                execute("UPDATE subscriptions SET status='active' WHERE tx_ref=?", reference)
                execute("INSERT INTO diagnoses(user_id,result) VALUES(?,?)", response.get_json()["user"]["id"], "Premium export scan")
            exported = self.client.get("/api/history/export")
            self.assertEqual(exported.status_code, 200)
            self.assertIn("Premium export scan", exported.get_data(as_text=True))

    def test_mutations_require_csrf_and_ai_does_not_fake_answer(self):
        response = self.client.post("/api/register", json={"name": "Test Farmer", "email": "test@example.com", "password": "securepass"})
        self.csrf = response.get_json()["csrf"]
        no_csrf = self.client.post("/api/products", json={"crop": "Maize", "location": "Jimma", "price": 500})
        self.assertEqual(no_csrf.status_code, 403)
        chat = self.client.post("/api/chat", json={"question": "When should I plant?"}, headers=self.headers())
        self.assertEqual(chat.status_code, 503)
        self.assertIn("not configured", chat.get_json()["error"])

    @patch("app.requests.post")
    def test_manus_text_adapter_uses_project_service_when_configured(self, mocked_post):
        mocked_post.return_value.raise_for_status.return_value = None
        mocked_post.return_value.json.return_value = {"choices": [{"message": {"content": "managed response"}}]}
        from app import ai_configuration, ask_ai

        with patch.dict(os.environ, {"MANUS_API_URL": "https://manus.example", "MANUS_API_KEY": "test-key"}):
            self.assertEqual(ai_configuration()["provider"], "Manus AI")
            self.assertTrue(ai_configuration()["vision"])
            self.assertEqual(ask_ai("hello"), "managed response")
        self.assertIn("/v1/chat/completions", mocked_post.call_args.args[0])

    @patch("app.requests.get")
    def test_weather_returns_source_and_recommendations(self, mocked_get):
        mocked_get.return_value.raise_for_status.return_value = None
        mocked_get.return_value.json.return_value = {
            "current": {"temperature_2m": 27, "relative_humidity_2m": 55, "precipitation": 0, "wind_speed_10m": 8},
            "daily": {"time": ["2026-12-11"], "precipitation_sum": [0], "temperature_2m_max": [29], "temperature_2m_min": [16], "precipitation_probability_max": [5]},
        }
        response = self.client.get("/api/weather?location=Jimma")
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.get_json()["source"], "Open-Meteo")
        self.assertTrue(response.get_json()["recommendations"])


if __name__ == "__main__":
    unittest.main()
