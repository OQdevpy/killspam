"""Web admin panel (/admin): the operator logs in with ADMIN_PANEL_PASSWORD and
can view, change, remove, or add each group's BYOK Gemini key.

Auth is a stateless, HMAC-signed cookie (no session store): the cookie carries an
expiry and a signature keyed on the password (+ KEY_ENCRYPTION_SECRET), so
changing either instantly invalidates every outstanding cookie. Keys are always
validated against Gemini before being stored, and the panel never renders a full
key back to the browser (only a ••••last4 fingerprint).
"""
import base64
import hashlib
import hmac
import html
import logging
import os
import time

from aiohttp import web

from .core import keys
from .core.ratelimit import RateLimiter

_COOKIE = "adm_session"
_SESSION_TTL = 12 * 3600           # 12h login
_login_limit = RateLimiter(limit=8, window=300.0)   # per client IP / 5 min


def _password() -> str | None:
    # Read at call time (not import) so tests/env changes take effect.
    return os.getenv("ADMIN_PANEL_PASSWORD")


def enabled() -> bool:
    return bool(_password())


def _secret() -> bytes:
    """Cookie-signing key: bound to the password AND the encryption secret so
    rotating either logs everyone out."""
    return ((_password() or "") + "|" + (os.getenv("KEY_ENCRYPTION_SECRET") or "")).encode()


def _sign(msg: str) -> str:
    sig = hmac.new(_secret(), msg.encode(), hashlib.sha256).digest()
    return base64.urlsafe_b64encode(sig).decode().rstrip("=")


def _make_cookie() -> str:
    exp = str(int(time.time()) + _SESSION_TTL)
    return f"{exp}.{_sign(exp)}"


def _cookie_valid(raw: str | None) -> bool:
    if not raw or "." not in raw:
        return False
    exp, sig = raw.rsplit(".", 1)
    if not hmac.compare_digest(sig, _sign(exp)):
        return False
    try:
        return int(exp) > time.time()
    except ValueError:
        return False


def _authed(request: web.Request) -> bool:
    return _cookie_valid(request.cookies.get(_COOKIE))


# --- HTML ---------------------------------------------------------------------

_STYLE = (
    "font-family:system-ui,sans-serif;max-width:56rem;margin:2rem auto;padding:0 1rem;"
    "color:#1a1a1a"
)


def _page(title: str, body: str, status: int = 200) -> web.Response:
    doc = (
        "<!doctype html><meta name=viewport content='width=device-width,initial-scale=1'>"
        f"<title>{html.escape(title)}</title>"
        f"<body style='{_STYLE}'>{body}</body>"
    )
    return web.Response(text=doc, status=status, content_type="text/html",
                        headers={"Referrer-Policy": "no-referrer", "Cache-Control": "no-store"})


def _login_page(msg: str = "", status: int = 200) -> web.Response:
    note = f"<p style='color:#b00'>{html.escape(msg)}</p>" if msg else ""
    body = (
        "<h2>🔒 Admin panel</h2>"
        f"{note}"
        "<form method=post action='/admin/login'>"
        "<input type=password name=password placeholder='Admin password' "
        "autocomplete=current-password style='width:100%;padding:.5rem'>"
        "<button style='margin-top:1rem;padding:.5rem 1rem'>Log in</button></form>"
    )
    return _page("Admin login", body, status=status)


def _fmt_ts(ts) -> str:
    return ts.strftime("%Y-%m-%d %H:%M UTC") if ts else "—"


def _dashboard(msg: str = "") -> web.Response:
    from .core import groups
    configs = {c["chat_id"]: c for c in keys.list_configs()}
    # Union of protected groups and any group that has a key row.
    chat_ids = sorted(set(groups.allowed_ids()) | set(configs))

    note = f"<p style='padding:.5rem;background:#eef;border-radius:.3rem'>{html.escape(msg)}</p>" if msg else ""
    rows = []
    for cid in chat_ids:
        cfg = configs.get(cid, {})
        has = cfg.get("has_key")
        fp = keys.masked(cid) if has else None
        status = (f"<b style='color:#0a0'>✅ {html.escape(fp)}</b>"
                  if fp else "<span style='color:#999'>— none —</span>")
        set_by = cfg.get("key_set_by") or "—"
        set_at = _fmt_ts(cfg.get("key_set_at"))
        del_btn = (
            f"<form method=post action='/admin/key' style='display:inline' "
            f"onsubmit=\"return confirm('Remove key for {cid}?')\">"
            f"<input type=hidden name=chat_id value='{cid}'>"
            f"<input type=hidden name=action value='delete'>"
            f"<button style='color:#b00'>Remove</button></form>" if has else "")
        rows.append(
            f"<tr style='border-top:1px solid #ddd'>"
            f"<td style='padding:.4rem'><code>{cid}</code></td>"
            f"<td style='padding:.4rem'>{status}</td>"
            f"<td style='padding:.4rem'>{html.escape(str(set_by))}</td>"
            f"<td style='padding:.4rem'>{set_at}</td>"
            f"<td style='padding:.4rem'>"
            f"<form method=post action='/admin/key' style='display:flex;gap:.3rem'>"
            f"<input type=hidden name=chat_id value='{cid}'>"
            f"<input type=hidden name=action value='set'>"
            f"<input name=key placeholder='new key' autocomplete=off "
            f"style='padding:.3rem;width:9rem'>"
            f"<button>Save</button></form>{del_btn}</td></tr>"
        )
    table = (
        "<table style='width:100%;border-collapse:collapse;margin-top:1rem'>"
        "<tr style='text-align:left'><th style='padding:.4rem'>Group</th>"
        "<th style='padding:.4rem'>Key</th><th style='padding:.4rem'>Set by</th>"
        "<th style='padding:.4rem'>Set at</th><th style='padding:.4rem'>Actions</th></tr>"
        + "".join(rows) + "</table>"
    ) if chat_ids else "<p>No protected groups yet.</p>"

    add_form = (
        "<h3 style='margin-top:2rem'>Add / change a key by chat id</h3>"
        "<form method=post action='/admin/key' style='display:flex;gap:.5rem;flex-wrap:wrap'>"
        "<input name=chat_id placeholder='chat id (e.g. -1001234567890)' "
        "style='padding:.4rem;width:16rem'>"
        "<input type=hidden name=action value='set'>"
        "<input name=key placeholder='Gemini API key' autocomplete=off style='padding:.4rem;width:16rem'>"
        "<button style='padding:.4rem 1rem'>Save key</button></form>"
    )
    body = (
        "<div style='display:flex;justify-content:space-between;align-items:center'>"
        "<h2>🔑 Group keys</h2>"
        "<form method=post action='/admin/logout'><button>Log out</button></form></div>"
        f"{note}{table}{add_form}"
        "<p style='margin-top:2rem;color:#888;font-size:.85rem'>Keys are validated "
        "against Gemini before saving and stored encrypted at rest. Full keys are "
        "never displayed.</p>"
    )
    return _page("Admin panel", body)


# --- Handlers -----------------------------------------------------------------

async def admin_home(request: web.Request) -> web.Response:
    if not enabled():
        return _page("Disabled", "<h2>Admin panel isn't configured.</h2>"
                     "<p>Set ADMIN_PANEL_PASSWORD to enable it.</p>", status=404)
    if not _authed(request):
        return _login_page()
    return _dashboard()


async def admin_login(request: web.Request) -> web.Response:
    if not enabled():
        return _page("Disabled", "<h2>Admin panel isn't configured.</h2>", status=404)
    ip = request.remote or "?"
    if not _login_limit.allow(ip):
        return _login_page("Too many attempts. Wait a few minutes.", status=429)
    data = await request.post()
    supplied = (data.get("password") or "")
    if not hmac.compare_digest(supplied, _password() or ""):
        logging.info("admin login failed from %s", ip)
        return _login_page("Wrong password.", status=401)
    resp = web.HTTPFound("/admin")
    resp.set_cookie(_COOKIE, _make_cookie(), max_age=_SESSION_TTL, httponly=True,
                    samesite="Strict", secure=request.secure)
    return resp


async def admin_logout(request: web.Request) -> web.Response:
    resp = web.HTTPFound("/admin")
    resp.del_cookie(_COOKIE)
    return resp


async def admin_key(request: web.Request) -> web.Response:
    if not enabled() or not _authed(request):
        return _login_page("Please log in.", status=401)
    data = await request.post()
    action = data.get("action", "set")
    raw_id = (data.get("chat_id") or "").strip()
    try:
        chat_id = int(raw_id)
    except ValueError:
        return _dashboard(f"⚠️ Invalid chat id: {raw_id!r}")

    if action == "delete":
        ok = keys.delete_key(chat_id)
        return _dashboard(f"🗑️ Key removed for {chat_id}." if ok
                          else f"No key was set for {chat_id}.")

    key = (data.get("key") or "").strip()
    if not key:
        return _dashboard("⚠️ No key entered.")
    # Reuse the same live validation the public /key form uses.
    from .web import validate_gemini_key
    if not validate_gemini_key(key):
        return _dashboard(f"❌ That key didn't validate against Gemini — not saved for {chat_id}.")
    # set_by=0: marks an operator/panel-set key (vs a group admin's Telegram id).
    if not keys.set_key(chat_id, key, set_by=0):
        return _dashboard("❌ Key storage isn't configured (KEY_ENCRYPTION_SECRET missing).")
    return _dashboard(f"✅ Key saved for {chat_id}.")


def add_admin_routes(app: web.Application) -> None:
    app.add_routes([
        web.get("/admin", admin_home),
        web.post("/admin/login", admin_login),
        web.post("/admin/logout", admin_logout),
        web.post("/admin/key", admin_key),
    ])
