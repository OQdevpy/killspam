#!/usr/bin/env sh
# Same startup as the Railway Procfile: migrate the schema, then run the bot.
set -e
python init_db.py
exec python -m spam_bot.main
