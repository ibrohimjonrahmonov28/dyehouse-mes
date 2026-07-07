# Rangxona MES

Manufacturing Execution System for textile dyeing factories.

Tracks fabric batches through all production stages in real time — via Telegram bot for workers and a web dashboard for management.

## Features

- **Telegram Bot** — workers accept, process, and send batches; QR code scanning; push notifications on batch arrival
- **Web Dashboard** — superadmin views all batches, creates orders, monitors dye vats, sees statistics and reports
- **7 production stages** — Ochma → Boyash → RAM → Pechat → Sanfor → QC → Upakovka
- **QC module** — OK or Reject with reason + photo
- **Boyash monitor** — real-time dye vat status
- **Reports** — monthly and weekly, broken down by order type (Zakaz / Dop / Namuna)
- **Role-based access** — superadmin and per-stage operators
- **PWA** — installable on mobile

## Stack

| Layer | Technology |
|-------|-----------|
| Backend | Django 5.1 + Django REST Framework |
| Bot | python-telegram-bot 20.8 (async) |
| Database | PostgreSQL 16 |
| Cache | Redis 7 |
| Frontend | Tailwind CSS + HTMX + Alpine.js + Chart.js |
| Deploy | Docker Compose |
| QR | qrcode + pyzbar |

## Quick Start

### Prerequisites
- Docker + Docker Compose
- Telegram bot token (from [@BotFather](https://t.me/BotFather))

### Setup

```bash
git clone https://github.com/ibrohimjonrahmonov28/rangxona-mes.git
cd rangxona-mes

# Copy and fill env
cp .env.example .env
# Edit .env: set DJANGO_SECRET_KEY, TELEGRAM_BOT_TOKEN, TELEGRAM_SUPERADMIN_ID

# Start
docker compose up -d

# Create superadmin web user
docker compose exec web python manage.py shell -c "
from apps.accounts.models import User
u = User.objects.create_user('superadmin', password='changeme')
u.role = 'superadmin'
u.is_approved = True
u.save()
"
```

Open `http://localhost:8000/login/` and log in.

## Environment Variables

```env
DJANGO_SECRET_KEY=your-long-random-secret-key
DJANGO_DEBUG=False
DJANGO_ALLOWED_HOSTS=localhost,your-domain.com

DATABASE_URL=postgres://user:password@db:5432/rangxona_db
REDIS_URL=redis://redis:6379/0

TELEGRAM_BOT_TOKEN=your-bot-token
TELEGRAM_SUPERADMIN_ID=your-telegram-user-id
```

## Project Structure

```
apps/
  accounts/     — Custom user model (role, stage, telegram_id)
  core/         — Batch, Stage, Qozon, BatchTransition models
  services/     — BatchService, AnalyticsService
  bot/          — Telegram bot handlers (per-stage)
  web/          — Server-side rendered views + REST API
config/         — Django settings
templates/      — HTML templates (Tailwind CSS)
```

## Stages

| Code | Name | Description |
|------|------|-------------|
| OCHMA | Ochma (qabul) | Receiving |
| BOYASH | Boyash | Dyeing — vat assignment |
| RAM | RAM (stenter) | Stenter machine |
| PECHAT | Pechat | Printing |
| SANFOR | Sanfor | Sanforizing |
| QC | Sifat nazorati | Quality control |
| UPAKOVKA | Qadoqlash | Packaging → warehouse |

## License

MIT
