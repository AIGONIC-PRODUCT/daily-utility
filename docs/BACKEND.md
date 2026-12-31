# Backend technical document

## Stack and entry points

The backend is a FastAPI application under `backend/app/`. `app/main.py` creates the app, adds CORS, security-header, rate-limit, and observability middleware, includes the v1 API router, and starts shared resources through the lifespan handler.

## Responsibilities

- Authentication, OTP, profiles, roles, and service/worker/agency administration.
- Booking lifecycle, assignment, location sharing, messages, reviews, and invoices.
- Razorpay payment/refund integration and webhook processing.
- WebSocket booking updates, upload/storage integration, Redis cache, and queued jobs.
- BOW/MCP service authentication and API boundaries.

Routes are organized under `backend/app/endpoint/v1/`; SQLAlchemy models are in `backend/app/models.py`, request/response schemas in `backend/app/schemas.py`, and shared security/configuration under `backend/app/core/`.

## Data and supporting services

The backend uses PostgreSQL through SQLAlchemy. Alembic revisions are in `backend/migrations/`. Redis is used for cache and ARQ queue operations; `backend/app/jobs/` contains the worker and task definitions. Uploads use local storage by default and can use S3-compatible storage when configured.

## Android relationship

The APK talks to a deployed HTTPS backend URL compiled into the frontend at build time. The GitHub Android workflow builds the APK only; it does not start, migrate, or deploy this backend.
