"""앱 설정: .streamlit/secrets.toml 값을 읽고, 없으면 체험용 기본값을 씁니다."""
from __future__ import annotations

import streamlit as st

DEFAULT_MASTER_PASSWORD = "master1234"
DEFAULT_TEST_PIN = "1111"

TEST_ACCOUNTS = {
    "test01": {"student_id": "99901", "name": "체험학생1"},
    "test02": {"student_id": "99902", "name": "체험학생2"},
    "test03": {"student_id": "99903", "name": "체험학생3"},
}


def _secrets() -> dict:
    try:
        return st.secrets.to_dict()
    except Exception:  # secrets.toml 이 없을 때
        return {}


def app_cfg() -> dict:
    s = _secrets()
    app = dict(s.get("app", {}))
    app.setdefault("master_password", DEFAULT_MASTER_PASSWORD)
    app.setdefault("teacher_emails", [])
    app.setdefault("allowed_domains", [])
    app.setdefault("test_accounts", True)
    app.setdefault("test_pin", DEFAULT_TEST_PIN)
    app.setdefault("chat_provider", "auto")
    app.setdefault("claude_model", "claude-haiku-5-5")
    app.setdefault("gemini_model", "gemini-2.5-flash")
    app.setdefault("ANTHROPIC_API_KEY", "")
    app.setdefault("GEMINI_API_KEY", "")
    app["teacher_emails"] = [e.strip().lower() for e in app["teacher_emails"] if e.strip()]
    app["allowed_domains"] = [d.strip().lower().lstrip("@") for d in app["allowed_domains"] if d.strip()]
    return app


def google_login_ready() -> bool:
    auth = _secrets().get("auth", {})
    need = ("redirect_uri", "cookie_secret", "client_id", "client_secret", "server_metadata_url")
    return all(str(auth.get(k, "")).strip() for k in need)


def sheets_cfg() -> tuple[dict | None, str | None]:
    s = _secrets()
    sa = s.get("gcp_service_account")
    sid = s.get("sheets", {}).get("spreadsheet_id")
    if sa and sid and sa.get("client_email"):
        return dict(sa), str(sid)
    return None, None
