#!/usr/bin/env bash
# Start Lead Finder on all interfaces, port 13001.
cd "$(dirname "$0")"
# API keys may live in ~/.profile rather than .env; pick them up from there.
if [ -z "$GOOGLE_PLACES_API_KEY" ] && [ -f "$HOME/.profile" ]; then
  . "$HOME/.profile" >/dev/null 2>&1
fi
exec .venv/bin/uvicorn app:app --host 0.0.0.0 --port 13001
