# Lendora Backend

Django REST Framework API for **Lendora**, powering neighborhood resource sharing, borrow-request lifecycles, notifications, community reviews, moderation/admin workflows, S3/local media handling, transactional SMTP emails, and optional AI assistance.

> This repository contains the standalone Django API service designed to pair with the Lendora React frontend.

---

## Key Features

- **JWT Authentication & Account Lifecycle** — Signup, login, token refresh/verify/logout (`rest_framework_simplejwt`), rate-limited auth endpoints, optional email verification, and time-limited password reset links.
- **Resource & Media Management** — Resource CRUD, multi-image uploads with MIME/type/size validation, local media storage in development, and S3-compatible / Cloudflare R2 presigned object storage in production (`django-storages`).
- **Borrowing Workflow & Reminders** — End-to-end borrow request state transitions, incoming/outgoing request tracking, in-app notifications, and `send_borrowing_reminders` management command.
- **Reviews, Reporting & Community Admin** — Resource and member reviews, evidence-backed abuse/dispute reports, user suspension/reactivation, and admin moderation endpoints.
- **Production Hardening** — Strict `DJANGO_ENV=production` fail-fast validation for `DJANGO_SECRET_KEY`, `JWT_SIGNING_KEY`, `DJANGO_ALLOWED_HOSTS`, `CORS_ALLOWED_ORIGINS`, PostgreSQL SSL, HTTPS/HSTS headers, WhiteNoise static assets, and structured logging.
- **Optional AI Assistant (`ai_assistant`)** — Image analysis, description generation, semantic resource search, recommendations, and borrowing assistant endpoints powered by Gemini and optional local `sentence-transformers`.

---

## Tech Stack

| Layer | Libraries |
| --- | --- |
| Web Framework | Django 6.1, Django REST Framework 3.18 |
| Authentication | `djangorestframework-simplejwt` |
| CORS | `django-cors-headers` |
| Database | PostgreSQL via `psycopg[binary]` |
| Storage & Static | `django-storages[s3]`, `whitenoise`, `pillow` |
| Production Server | `gunicorn` |
| Configuration | `python-dotenv` |
| Optional AI | `sentence-transformers` (`requirements-ai.txt`) + Gemini API |

---

## Folder Structure

```text
backend/
├── accounts/               # Custom user model, JWT auth, email verification, password reset, profiles
├── ai_assistant/           # Optional Gemini & embedding-powered search/listing endpoints
├── community_admin/        # Community activity feed & admin moderation/user-management endpoints
├── config/                 # Django settings, root URL routing, WSGI/ASGI, startup/config tests
├── notifications/          # In-app notifications & send_borrowing_reminders command
├── resources/              # Resources, categories, images, favorites, borrowing, reviews, reports
├── .gitignore
├── manage.py
├── requirements.txt        # Core production & development dependencies
└── requirements-ai.txt     # Optional local sentence-transformers dependency
```

---

## Prerequisites

- **Python** 3.12+
- **PostgreSQL** 15+ (local installation or managed PostgreSQL instance)
- Virtual environment (`venv` / `env`)

---

## Installation

1. Clone the repository and enter the backend folder:

   ```bash
   git clone <backend-repo-url>
   cd backend
   ```

2. Create and activate a virtual environment:

   ```bash
   python -m venv env
   ```

   - **Windows (PowerShell):** `.\env\Scripts\Activate.ps1`
   - **macOS / Linux:** `source env/bin/activate`

3. Install core dependencies:

   ```bash
   pip install -r requirements.txt
   ```

   *(Optional)* If using local semantic embedding models in `ai_assistant`:

   ```bash
   pip install -r requirements-ai.txt
   ```

4. Create a `.env` file in `backend/` (never commit `.env`; it is ignored by `.gitignore`) and configure PostgreSQL (see below).

5. Apply migrations and start the development server:

   ```bash
   python manage.py migrate
   python manage.py runserver
   ```

   The API will listen on `http://127.0.0.1:8000/`.

---

## Database Setup (PostgreSQL)

Lendora uses **PostgreSQL** for both local development and production (`django.db.backends.postgresql`).

1. Create a PostgreSQL database (default expected name: `db_lendora`):

   ```sql
   CREATE DATABASE db_lendora;
   ```

2. Configure connection settings in `backend/.env`:

   **Option A — Individual variables (great for local development):**

   ```env
   DJANGO_ENV=development
   DB_NAME=db_lendora
   DB_USER=postgres
   DB_PASSWORD=your-local-postgres-password
   DB_HOST=localhost
   DB_PORT=5432
   ```

   **Option B — Single `DATABASE_URL` (recommended for managed cloud PostgreSQL):**

   ```env
   DATABASE_URL=postgresql://USER:PASSWORD@HOST:5432/DB_NAME
   DB_SSLMODE=require
   DB_CONN_MAX_AGE=60
   ```

3. Run migrations and optionally create a superuser:

   ```bash
   python manage.py migrate
   python manage.py createsuperuser
   ```

---

## Environment Configuration

Do **not** store real credentials in version control. Set variables via `backend/.env` locally or your host's secret manager in production.

### Core & Security

| Variable | Description | Production Requirement |
| --- | --- | --- |
| `DJANGO_ENV` | `development` or `production` | Must be explicitly set (`production` in live env) |
| `DJANGO_DEBUG` | `True` / `False` | Must be `False` when `DJANGO_ENV=production` |
| `DJANGO_SECRET_KEY` | Django cryptographic secret key | Required; minimum 50 random characters in prod |
| `JWT_SIGNING_KEY` | Signing key for SimpleJWT tokens | Required in production |
| `DJANGO_ALLOWED_HOSTS` | Comma-separated hostnames (no schemes/wildcards) | Required in production |
| `CORS_ALLOWED_ORIGINS` | Comma-separated exact frontend origins | Required HTTPS origins in production |
| `CSRF_TRUSTED_ORIGINS` | Comma-separated trusted HTTPS origins | Recommended for admin/CSRF origins |
| `FRONTEND_URL` | Frontend base URL used in email links | HTTPS frontend origin (defaults to `http://localhost:5173` in dev) |
| `DJANGO_LOG_LEVEL` | `DEBUG`, `INFO`, `WARNING`, `ERROR`, `CRITICAL` | Defaults to `INFO` |
| `SECURE_HSTS_INCLUDE_SUBDOMAINS` | `true` / `false` | Optional HSTS header toggle |
| `SECURE_HSTS_PRELOAD` | `true` / `false` | Requires `SECURE_HSTS_INCLUDE_SUBDOMAINS=true` |

### Media Storage (`local` vs `s3`)

| Variable | Description | Notes |
| --- | --- | --- |
| `MEDIA_STORAGE` | `local` (default in dev) or `s3` | Use `s3` (e.g., Cloudflare R2 / AWS S3) in production |
| `MEDIA_ROOT` | Local public media folder override | Used when `MEDIA_STORAGE=local` |
| `REPORT_EVIDENCE_ROOT` | Local private report evidence folder override | Used when `MEDIA_STORAGE=local` |
| `AWS_STORAGE_BUCKET_NAME` | Bucket name | Required when `MEDIA_STORAGE=s3` |
| `AWS_S3_ENDPOINT_URL` | S3/R2 HTTPS endpoint | Required (`https://...`) when `MEDIA_STORAGE=s3` |
| `AWS_S3_REGION_NAME` | Region (e.g., `auto` for R2) | Required when `MEDIA_STORAGE=s3` |
| `AWS_ACCESS_KEY_ID` | Storage access key | Required when `MEDIA_STORAGE=s3` |
| `AWS_SECRET_ACCESS_KEY` | Storage secret key | Required when `MEDIA_STORAGE=s3` |

Uploaded files are served with private object ACLs and signed URLs (`AWS_QUERYSTRING_AUTH=True`, 1-hour expiry) when `MEDIA_STORAGE=s3`.

### Email (SMTP)

Signup and login work independently of email verification. Password reset and optional email verification use Django's SMTP backend when `EMAIL_HOST` is configured (falling back safely to console output in development when unset):

| Variable | Description | Default / Notes |
| --- | --- | --- |
| `EMAIL_HOST` | SMTP hostname | Leave blank in dev for console backend |
| `EMAIL_PORT` | SMTP port | `587` |
| `EMAIL_HOST_USER` | SMTP username | — |
| `EMAIL_HOST_PASSWORD` | SMTP password / app secret | — |
| `EMAIL_USE_TLS` | Enable STARTTLS (`true`/`false`) | Use either TLS or SSL, not both |
| `EMAIL_USE_SSL` | Enable implicit SSL (`true`/`false`) | Use either TLS or SSL, not both |
| `DEFAULT_FROM_EMAIL` | Sender address | e.g. `Lendora <noreply@yourdomain.com>` |
| `EMAIL_VERIFICATION_TIMEOUT_SECONDS` | Verification link lifetime | `86400` (24 hours) |
| `PASSWORD_RESET_TIMEOUT_SECONDS` | Password reset token lifetime | `3600` (1 hour) |

### Optional AI Assistant

| Variable | Description | Notes |
| --- | --- | --- |
| `GEMINI_API_KEY` | Google Gemini API key | Optional; enables AI analysis/chat endpoints |
| `GEMINI_MODEL` | Gemini model name | Defaults to `gemini-2.5-flash` |
| `SENTENCE_TRANSFORMER_MODEL` | HuggingFace/local embedding model name | Optional |

---

## API Overview

Base prefix: `/api/` (plus Django admin at `/admin/`).

| Group | Prefix / Key Endpoints |
| --- | --- |
| **Auth** | `/api/auth/signup/`, `/api/auth/login/`, `/api/auth/refresh/`, `/api/auth/verify/`, `/api/auth/logout/`, `/api/auth/me/`, `/api/auth/location/`, `/api/auth/verify-email/`, `/api/auth/resend-verification/`, `/api/auth/password-reset/request/`, `/api/auth/password-reset/confirm/` |
| **Profiles** | `/api/profile/`, `/api/profile/update/`, `/api/users/{user_id}/` |
| **Resources & Categories** | `/api/resources/`, `/api/resources/{id}/`, `/api/resources/my-resources/`, `/api/resources/{resource_id}/images/`, `/api/categories/` |
| **Favorites** | `/api/favourites/`, `/api/favourites/check/{resource_id}/`, `/api/favourites/{resource_id}/`, `/api/resources/favorites/`, `/api/resources/{resource_id}/favorite/` |
| **Borrowing** | `/api/borrow-requests/`, `/api/borrow-requests/incoming/`, `/api/borrow-requests/{id}/`, `/api/borrow-requests/{request_id}/{action}/` |
| **Reviews & Reports** | `/api/resources/{resource_id}/reviews/`, `/api/resources/{resource_id}/reports/`, `/api/borrow-requests/{request_id}/reviews/`, `/api/profiles/{user_id}/reviews/`, `/api/user-reviews/{review_id}/reports/`, `/api/reports/`, `/api/reports/{id}/`, `/api/reports/{report_id}/evidence/{evidence_id}/` |
| **Notifications** | `/api/notifications/`, `/api/notifications/read-all/`, `/api/notifications/{id}/read/`, `/api/notifications/{id}/` |
| **Community & Admin** | `/api/community/activity/`, `/api/admin/dashboard/`, `/api/admin/users/`, `/api/admin/users/{user_id}/suspend/`, `/api/admin/users/{user_id}/reactivate/`, `/api/admin/resource-reports/`, `/api/admin/reports/`, `/api/admin/disputes/`, `/api/admin/borrow-requests/`, `/api/admin/activity/`, `/api/admin/review-reports/`, `/api/admin/user-reviews/{id}/` |
| **AI Assistant** | `/api/ai/analyze-image/`, `/api/ai/generate-description/`, `/api/ai/search/`, `/api/ai/recommendations/`, `/api/ai/assistant/` |

---

## Testing & Verification

Run Django's configuration checks and unit/API tests against your configured PostgreSQL database:

```bash
# Production/configuration & settings validation suite
python manage.py test config

# Resource, media upload, borrowing, review, and report tests
python manage.py test resources

# Account lifecycle & email tests
python manage.py test accounts.tests.EmailLifecycleApiTests

# Notification & reminder tests
python manage.py test notifications

# Community admin tests
python manage.py test community_admin
```

To validate production settings before deploying (with production environment variables set):

```bash
python manage.py check --deploy
```

---

## Production Deployment

Lendora is ready to deploy on container or PaaS hosts (such as **Render**, **Railway**, **Fly.io**, or a VPS behind Nginx/Caddy):

1. Set all required production environment variables (`DJANGO_ENV=production`, `DJANGO_DEBUG=False`, `DJANGO_SECRET_KEY`, `JWT_SIGNING_KEY`, `DJANGO_ALLOWED_HOSTS`, `CORS_ALLOWED_ORIGINS`, `CSRF_TRUSTED_ORIGINS`, `FRONTEND_URL`, PostgreSQL `DATABASE_URL`, S3/R2 storage vars, and SMTP credentials).
2. Run build/release commands:

   ```bash
   pip install -r requirements.txt
   python manage.py migrate --noinput
   python manage.py collectstatic --noinput
   python manage.py check --deploy
   ```

3. Start the application server with Gunicorn (WhiteNoise serves collected static files):

   ```bash
   gunicorn config.wsgi:application --bind 0.0.0.0:$PORT
   ```

4. *(Optional)* Schedule periodic due-date reminders with cron or a platform scheduler:

   ```bash
   python manage.py send_borrowing_reminders
   ```
