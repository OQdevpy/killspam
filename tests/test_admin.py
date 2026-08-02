"""Run: python -m pytest tests/test_admin.py  (or full suite). No network needed.

Covers spam_bot/admin.py via aiohttp TestClient: login/auth cookie flow, key
set/change/delete through the panel, auth gating, and the disabled state.
"""
import asyncio
import os
import tempfile

_db_fd, _db_path = tempfile.mkstemp(suffix=".db")
os.close(_db_fd)
os.environ.setdefault("DATABASE_URL", f"sqlite:///{_db_path}")

from cryptography.fernet import Fernet
os.environ["KEY_ENCRYPTION_SECRET"] = Fernet.generate_key().decode()
os.environ["ADMIN_PANEL_PASSWORD"] = "s3cret-pw"

from spam_bot.db.session import engine, Base
from spam_bot.db.models import GroupConfig, AllowedGroup  # register tables  # noqa: F401
Base.metadata.create_all(bind=engine)

from spam_bot.core import keys
from spam_bot import web as spam_web
from aiohttp.test_utils import TestClient, TestServer

# No live Gemini call from the panel's validation step.
spam_web.validate_gemini_key = lambda key: True


def _client():
    return TestClient(TestServer(spam_web.build_app()))


async def _login(client):
    resp = await client.post("/admin/login", data={"password": "s3cret-pw"},
                             allow_redirects=False)
    assert resp.status == 302
    assert "adm_session" in resp.headers.get("Set-Cookie", "")
    return resp


def test_home_requires_login():
    async def _run():
        async with _client() as c:
            resp = await c.get("/admin")
            assert resp.status == 200
            text = await resp.text()
            assert "password" in text.lower()
            assert "Group keys" not in text
    asyncio.run(_run())


def test_wrong_password_rejected():
    async def _run():
        async with _client() as c:
            resp = await c.post("/admin/login", data={"password": "nope"},
                                allow_redirects=False)
            assert resp.status == 401
            assert "adm_session" not in resp.headers.get("Set-Cookie", "")
    asyncio.run(_run())


def test_login_then_dashboard():
    async def _run():
        async with _client() as c:
            await _login(c)
            resp = await c.get("/admin")   # cookie carried by the client
            assert resp.status == 200
            text = await resp.text()
            assert "Group keys" in text
    asyncio.run(_run())


def test_set_and_delete_key_via_panel():
    async def _run():
        async with _client() as c:
            await _login(c)
            # Set
            resp = await c.post("/admin/key",
                                data={"chat_id": "-100777", "action": "set",
                                      "key": "AIzaSyPanelKey"})
            assert resp.status == 200
            assert keys.get_key(-100777) == "AIzaSyPanelKey"
            text = await resp.text()
            assert "saved" in text.lower()
            # Change
            await c.post("/admin/key",
                         data={"chat_id": "-100777", "action": "set", "key": "AIzaSyNewKey"})
            assert keys.get_key(-100777) == "AIzaSyNewKey"
            # Delete
            resp = await c.post("/admin/key",
                                data={"chat_id": "-100777", "action": "delete"})
            assert resp.status == 200
            assert keys.get_key(-100777) is None
    asyncio.run(_run())


def test_invalid_key_not_saved(monkeypatch):
    async def _run():
        monkeypatch.setattr(spam_web, "validate_gemini_key", lambda key: False)
        async with _client() as c:
            await _login(c)
            resp = await c.post("/admin/key",
                                data={"chat_id": "-100888", "action": "set", "key": "bad"})
            assert resp.status == 200
            assert keys.get_key(-100888) is None
    asyncio.run(_run())


def test_key_actions_require_auth():
    async def _run():
        async with _client() as c:  # no login
            resp = await c.post("/admin/key",
                                data={"chat_id": "-100999", "action": "set", "key": "AIzaSyX"})
            assert resp.status == 401
            assert keys.get_key(-100999) is None
    asyncio.run(_run())


def test_panel_disabled_without_password(monkeypatch):
    async def _run():
        monkeypatch.delenv("ADMIN_PANEL_PASSWORD", raising=False)
        async with _client() as c:
            resp = await c.get("/admin")
            assert resp.status == 404
    asyncio.run(_run())


def test_masked_never_leaks_full_key():
    async def _run():
        keys.set_key(-100123, "AIzaSyVerySecretValue", set_by=0)
        async with _client() as c:
            await _login(c)
            resp = await c.get("/admin")
            text = await resp.text()
            assert "AIzaSyVerySecretValue" not in text
            assert "alue" in text  # last-4 fingerprint is shown
    asyncio.run(_run())
