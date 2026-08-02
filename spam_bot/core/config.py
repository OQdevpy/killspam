import os
from dotenv import load_dotenv

load_dotenv()

BOT_TOKEN = os.getenv("BOT_TOKEN")
DATABASE_URL = os.getenv("DATABASE_URL")
ADMIN_TELEGRAM_IDS = [x.strip() for x in os.getenv("ADMIN_TELEGRAM_IDS", "").split(",") if x.strip()]
KEY_ENCRYPTION_SECRET = os.getenv("KEY_ENCRYPTION_SECRET")
BASE_URL = os.getenv("BASE_URL")
PORT = int(os.getenv("PORT", "8080"))

# Web admin panel (/admin): operator logs in with this password to view/change/
# remove each group's BYOK Gemini key. Unset => the panel is disabled entirely.
ADMIN_PANEL_PASSWORD = os.getenv("ADMIN_PANEL_PASSWORD")

# Gemini model for AI moderation + the /setkey validation call. Default is the
# auto-updating "latest flash" alias, which works on the FREE tier — unlike pinned
# gemini-2.5-flash, which Google now blocks for new/free API projects. Pin a
# specific version here only if you need fixed behaviour/pricing.
GEMINI_MODEL = os.getenv("GEMINI_MODEL", "gemini-flash-latest")

# Gemini pricing ($ per 1M tokens) for cost estimates in /tokens + the daily report.
# Defaults are flash-tier public rates; override per environment if they change.
GEMINI_PRICE_IN = float(os.getenv("GEMINI_PRICE_IN", "0.30"))
GEMINI_PRICE_OUT = float(os.getenv("GEMINI_PRICE_OUT", "2.50"))
# Local hour (Asia/Tashkent, UTC+5, no DST) to DM the daily usage report.
REPORT_HOUR = int(os.getenv("REPORT_HOUR", "9"))
# Abuse guard: max groups one non-operator admin may /enable. Operators are exempt.
MAX_GROUPS_PER_OWNER = int(os.getenv("MAX_GROUPS_PER_OWNER", "20"))