# SIGN Command Cheatsheet

## Setup
- Create venv: `python -m venv .venv`
- Activate (PowerShell): `.\\.venv\\Scripts\\Activate.ps1`
- Install deps: `pip install -r requirements.txt`
- Copy env: `cp .env.example .env` (Windows: `copy .env.example .env`)

## Web (Django)
- Migrate: `cd Web && python manage.py migrate`
- Run dev server: `cd Web && python manage.py runserver 0.0.0.0:8000`
- Collect static: `cd Web && python manage.py collectstatic --noinput`
- Create superuser: `cd Web && python manage.py createsuperuser`
- Reset demo data (keeps superuser only): `cd Web && python manage.py reset_demo_data`

## Bot
- Run bot: `python bot.py`
- Command prefix env: set `COMMAND_PREFIX` (default `!`)
- Token env: set `DISCORD_TOKEN`

## Render (manual override)
- Web start (ASGI): `cd Web && python manage.py migrate --noinput && python manage.py collectstatic --noinput && daphne -b 0.0.0.0 -p $PORT SIGN.asgi:application`
- Worker start: `python bot.py`
