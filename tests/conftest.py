import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))


@pytest.fixture(autouse=True)
def ambiente(tmp_path, monkeypatch):
    monkeypatch.setenv("LLM_PROVIDER", "fake")
    monkeypatch.setenv("CRM_DB", str(tmp_path / "crm.db"))
    monkeypatch.setenv("SEED", "0")
    monkeypatch.setenv("WHATSAPP_VERIFY_TOKEN", "token-teste")
    monkeypatch.setenv("WHATSAPP_APP_SECRET", "segredo-teste")
    monkeypatch.setenv("WHATSAPP_TOKEN", "tok-wa")
    monkeypatch.setenv("WHATSAPP_PHONE_NUMBER_ID", "12345")
    monkeypatch.setenv("RATE_LIMIT_MAX", "50")
    for v in ("TELEGRAM_BOT_TOKEN", "TELEGRAM_CHAT_ID", "GOOGLE_SHEETS_WEBHOOK_URL", "AIRTABLE_TOKEN",
              "AIRTABLE_BASE_ID", "AIRTABLE_TABELA", "CRM_MASCARAR_CONTATO"):
        monkeypatch.delenv(v, raising=False)
    monkeypatch.setattr("dotenv.load_dotenv", lambda *a, **k: False)
    monkeypatch.setattr("app.main.load_dotenv", lambda *a, **k: False)


@pytest.fixture
def crm(tmp_path):
    from app.crm import CRM
    return CRM(tmp_path / "t.db")


@pytest.fixture
def cliente():
    from fastapi.testclient import TestClient
    from app.main import criar_app
    return TestClient(criar_app())
