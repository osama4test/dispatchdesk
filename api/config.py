"""All settings come from environment variables. See .env.example."""
import os
from pathlib import Path


def load_env_file():
    """Reads .env next to the project, if there is one. Real environment variables win."""
    file = Path(__file__).parent.parent / ".env"
    if file.exists():
        for line in file.read_text(encoding="utf-8").splitlines():
            key, eq, value = line.partition("=")
            if eq and not line.startswith("#"):
                os.environ.setdefault(key.strip(), value.strip())


load_env_file()

DEMO_DEFAULTS = {
    "OPS_API_KEY": "demo-ops-key",
    "OPERATOR_PASSCODE": "demo-passcode",
    "SHOPIFY_WEBHOOK_SECRET": "demo-shopify-secret",
    "COURIER_CLIENT_SECRET": "demo-courier-secret",
    "ZAPIER_CLIENT_SECRET": "demo-zapier-secret",
}


def get(name, default=""):
    return os.environ.get(name) or DEMO_DEFAULTS.get(name, default)


DEMO_MODE = get("DEMO_MODE", "true").lower() == "true"
DB_PATH = get("DB_PATH", "dispatchdesk.db")
N8N_URL = get("N8N_URL", "http://127.0.0.1:5678")
COURIER_URL = get("COURIER_URL", "http://127.0.0.1:8000/sandbox/courier")
COURIER_CLIENT_ID = get("COURIER_CLIENT_ID", "dispatchdesk")
ZAPIER_CLIENT_ID = get("ZAPIER_CLIENT_ID", "zapier")
ZAPIER_REDIRECT_PREFIX = get("ZAPIER_REDIRECT_PREFIX", "https://zapier.com/dashboard/auth/oauth/return/")
SLACK_WEBHOOK_URL = get("SLACK_WEBHOOK_URL")

AI_PROVIDER = get("AI_PROVIDER", "offline")  # offline | anthropic | openai
AI_API_KEY = get("AI_API_KEY")
AI_MODEL = get("AI_MODEL")
AI_BASE_URL = get("AI_BASE_URL")


def check():
    """Refuse to run a real deployment on the demo secrets."""
    if DEMO_MODE:
        return
    weak = [k for k, v in DEMO_DEFAULTS.items() if get(k) == v]
    if weak:
        raise RuntimeError("DEMO_MODE is off but these still use demo values: " + ", ".join(weak))
