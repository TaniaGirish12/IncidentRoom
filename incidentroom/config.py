"""Settings from the environment or a local .env file. No secret has a default."""
import os
from dataclasses import dataclass
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def _load_dotenv() -> None:
    path = ROOT / ".env"
    if not path.exists():
        return
    for line in path.read_text().splitlines():
        key, sep, value = line.partition("=")
        if sep and not line.lstrip().startswith("#"):
            os.environ.setdefault(key.strip(), value.strip().strip("\"'"))


@dataclass
class Settings:
    data_dir: Path = ROOT / "var"
    provider: str = "offline"
    gemini_api_key: str = ""
    gemini_model: str = "gemini-3.5-flash-lite"
    price_in: float = 0.30   # USD per million input tokens
    price_out: float = 2.50  # USD per million output tokens, thinking included
    demo_password: str = "incidentroom-demo"
    max_upload_bytes: int = 5_000_000
    max_lines: int = 20_000
    budget_calls: int = 12
    budget_tokens: int = 60_000
    budget_usd: float = 0.05
    max_rounds: int = 3
    demo_fail_step: str = ""  # makes a named step fail once per run, to show recovery
    background: bool = True


def load() -> Settings:
    _load_dotenv()
    s = Settings()
    env = os.environ.get
    s.data_dir = Path(env("INCIDENTROOM_DATA_DIR", str(s.data_dir))).expanduser()
    s.provider = env("INCIDENTROOM_PROVIDER", s.provider)
    s.gemini_api_key = env("GEMINI_API_KEY", "")
    s.gemini_model = env("GEMINI_MODEL", s.gemini_model)
    s.price_in = float(env("GEMINI_PRICE_IN", s.price_in))
    s.price_out = float(env("GEMINI_PRICE_OUT", s.price_out))
    s.demo_password = env("INCIDENTROOM_DEMO_PASSWORD", s.demo_password)
    s.budget_calls = int(env("CASE_BUDGET_CALLS", s.budget_calls))
    s.budget_tokens = int(env("CASE_BUDGET_TOKENS", s.budget_tokens))
    s.budget_usd = float(env("CASE_BUDGET_USD", s.budget_usd))
    s.demo_fail_step = env("INCIDENTROOM_DEMO_FAIL_STEP", "")
    if s.provider not in ("offline", "gemini"):
        raise SystemExit("INCIDENTROOM_PROVIDER must be 'offline' or 'gemini'.")
    if s.provider == "gemini" and not s.gemini_api_key:
        raise SystemExit("INCIDENTROOM_PROVIDER is 'gemini' but GEMINI_API_KEY is empty. Add the key to .env, or use 'offline'.")
    return s
