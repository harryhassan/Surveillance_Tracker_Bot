#!/usr/bin/env bash
set -euo pipefail

# Optional one-time setup for Flutter GUI PostgreSQL Analytics Backend (~/db_env, port 8000)
# and AI Commander Backend (~/ai_env, port 5050). Requires sudo + internet access.

echo "[1/3] Checking system packages (postgresql, python3-venv)..."
sudo apt-get update
sudo apt-get install -y postgresql postgresql-contrib python3-venv

sudo service postgresql start || true
sudo -u postgres psql -tc "SELECT 1 FROM pg_roles WHERE rolname='surveillance'" | grep -q 1 || \
  sudo -u postgres psql -c "CREATE USER surveillance WITH PASSWORD 'surveillance';"
sudo -u postgres psql -tc "SELECT 1 FROM pg_database WHERE datname='surveillance_db'" | grep -q 1 || \
  sudo -u postgres psql -c "CREATE DATABASE surveillance_db OWNER surveillance;"

echo "[2/3] Setting up ~/db_env..."
if [ ! -d "$HOME/db_env" ]; then
  python3 -m venv "$HOME/db_env"
fi
"$HOME/db_env/bin/pip" install --upgrade pip fastapi uvicorn psycopg2-binary pydantic

echo "[3/3] Setting up ~/ai_env..."
if [ ! -d "$HOME/ai_env" ]; then
  python3 -m venv "$HOME/ai_env"
fi
"$HOME/ai_env/bin/pip" install --upgrade pip fastapi uvicorn pydantic httpx google-genai

echo "Backend environments ready. Run gui/surveillance_app.exe and start DB / AI servers from the Launcher."
