# Database technical document

## PostgreSQL ownership

PostgreSQL is the durable store for users, worker profiles, service catalog, bookings, payments, messages, reviews, notifications, and related marketplace records. SQLAlchemy models live in `backend/app/models.py`; Alembic configuration and revision history live in `backend/alembic.ini` and `backend/migrations/`.

The backend is the main schema owner. BOW also stores agent checkpoint/memory state in PostgreSQL. MCP has a database connection for read-only catalog queries and delegates booking mutations to the backend.

## Connection configuration

Backend configuration is read from environment settings in `backend/app/core/config.py`. Common inputs include `DATABASE_URL`/`DOCKER_DATABASE_URL` or the `POSTGRES_*` settings. BOW and MCP have their own settings modules and database connection setup. Keep production credentials in deployment secrets, not in the repository.

## Schema lifecycle in this codebase

Alembic revisions are the versioned schema history. Current backend startup also calls SQLAlchemy `create_all` and a compatibility schema helper in `backend/app/main.py`; the release workflow does not run database migrations because it only builds an Android APK. Server deployment and migration operations are separate from Android release.

## Related data services

Redis is not the system of record. It supports cache and background job queue behavior. User uploads can use local disk or configured S3-compatible object storage. PostgreSQL remains the durable source for marketplace and agent records.
