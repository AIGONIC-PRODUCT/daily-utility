import re
from typing import Any

from sqlalchemy import MetaData, Table, func, select

from config.database import SessionLocal, engine

_metadata = MetaData()
_reflected_tables: dict[str, Table] | None = None


def _get_catalog_tables() -> dict[str, Table]:
    """Lazily reflect read-only Backend tables without duplicating ORM models."""
    global _reflected_tables
    if _reflected_tables is None:
        if engine is None:
            raise RuntimeError("DATABASE_URL is not configured")
        _metadata.reflect(
            bind=engine,
            only=["services", "worker_profiles", "users", "bookings", "reviews"],
        )
        _reflected_tables = dict(_metadata.tables)
    return _reflected_tables


_TERM_SYNONYMS: dict[str, tuple[str, ...]] = {
    "plumber": ("plumb", "pipe", "leak", "tap", "drain"),
    "plumbing": ("plumb", "pipe", "leak", "tap", "drain"),
    "toilet": ("plumb", "pipe", "leak", "tap", "drain", "bathroom"),
    "sink": ("plumb", "pipe", "leak", "tap", "drain", "kitchen"),
    "tap": ("plumb", "pipe", "leak", "tap", "drain"),
    "leak": ("plumb", "pipe", "leak", "tap", "drain"),
    "electrician": ("electric", "wiring", "switch", "fan", "light"),
    "electrical": ("electric", "wiring", "switch", "fan", "light"),
    "wiring": ("electric", "wiring", "switch", "fan", "light"),
    "switch": ("electric", "wiring", "switch", "fan", "light"),
    "fan": ("electric", "wiring", "switch", "fan", "light"),
    "light": ("electric", "wiring", "switch", "fan", "light"),
    "cleaner": ("clean", "housekeeping", "sanitize"),
    "cleaning": ("clean", "housekeeping", "sanitize"),
    "sanitize": ("clean", "housekeeping", "sanitize"),
    "ac": ("ac", "air conditioner", "cooling"),
    "fridge": ("refrigerator", "appliance", "ac"),
    "refrigerator": ("refrigerator", "appliance", "ac"),
    "washing": ("washing", "washer", "appliance"),
    "washer": ("washing", "washer", "appliance"),
    "appliance": ("ac", "washing", "refrigerator"),
    "carpenter": ("carpentry", "wood", "door", "furniture"),
    "painter": ("painting", "paint", "wall"),
    "elderly": ("elder", "senior", "care"),
}


_BROAD_CATALOG_TERMS: frozenset[str] = frozenset({
    "a", "all", "an", "any", "available", "book", "browse", "catalog", "catalogue",
    "categories", "category", "do", "every", "everything", "find", "fix", "for",
    "help", "hire", "i", "list", "me", "menu", "my", "need", "offer", "options",
    "order", "please", "repair", "schedule", "search", "send", "service",
    "services", "show", "the", "urgent", "urgently", "want", "what", "you",
})


def _extract_search_terms(query: str | None) -> list[str]:
    """Tokenize search text and ignore generic catalog words so broad queries list active services."""
    raw_terms = re.findall(r"[a-z0-9]+", (query or "").casefold())
    return [term for term in raw_terms if term not in _BROAD_CATALOG_TERMS]


def _contains_term(term: str, haystack: str) -> bool:
    if len(term) <= 3:
        return re.search(rf"\b{re.escape(term)}\b", haystack) is not None
    return term in haystack


def _term_matches(term: str, haystack: str) -> bool:
    if _contains_term(term, haystack):
        return True
    for candidate in _TERM_SYNONYMS.get(term, ()):
        if _contains_term(candidate, haystack):
            return True
    if len(term) > 4 and term.endswith(("er", "ing")) and _contains_term(term[:-2], haystack):
        return True
    if len(term) > 5 and term.endswith("ing") and _contains_term(term[:-3], haystack):
        return True
    return False


def query_services_and_professionals_sync(
    query: str,
    category: str | None = None,
    location: str | None = None,
    limit: int = 10,
) -> dict[str, Any]:
    """Query matching active services and approved professionals from Postgres."""
    if SessionLocal is None:
        raise RuntimeError("DATABASE_URL is not configured")
    tables = _get_catalog_tables()
    services_t = tables["services"]
    bookings_t = tables["bookings"]
    reviews_t = tables["reviews"]
    users_t = tables["users"]
    profiles_t = tables["worker_profiles"]

    bounded_limit = max(1, min(limit, 20))
    terms = _extract_search_terms(query)

    with SessionLocal() as db:
        rating_subq = (
            select(
                bookings_t.c.service_id.label("service_id"),
                func.avg(reviews_t.c.rating).label("avg_rating"),
                func.count(reviews_t.c.id).label("review_count"),
            )
            .select_from(reviews_t.join(bookings_t, reviews_t.c.booking_id == bookings_t.c.id))
            .group_by(bookings_t.c.service_id)
            .subquery()
        )
        svc_rows = db.execute(
            select(
                services_t.c.id,
                services_t.c.name,
                services_t.c.category,
                services_t.c.worker_category,
                services_t.c.description,
                services_t.c.base_price,
                services_t.c.duration,
                rating_subq.c.avg_rating,
                rating_subq.c.review_count,
            )
            .select_from(services_t.outerjoin(rating_subq, services_t.c.id == rating_subq.c.service_id))
            .where(services_t.c.active.is_(True))
            .order_by(services_t.c.name)
        ).all()

        matched_services = []
        for row in svc_rows:
            if category and category.casefold() not in {
                str(row.category).casefold(),
                str(row.worker_category).casefold(),
            }:
                continue
            haystack = f"{row.name} {row.category} {row.worker_category} {row.description}".casefold()
            score = sum(1 for term in terms if _term_matches(term, haystack)) if terms else 1
            if score > 0:
                matched_services.append((
                    score,
                    {
                        "id": row.id,
                        "name": row.name,
                        "category": row.category,
                        "worker_category": row.worker_category,
                        "description": row.description,
                        "base_price": float(row.base_price),
                        "duration": row.duration,
                        "rating": round(float(row.avg_rating or 0), 1),
                        "review_count": int(row.review_count or 0),
                    },
                ))
        matched_services.sort(key=lambda item: (-item[0], item[1]["name"]))
        services_out = [item[1] for item in matched_services[:bounded_limit]]
        if not services_out:
            return {"services": [], "professionals": []}

        worker_categories = {s["worker_category"].casefold() for s in services_out}
        prof_stmt = (
            select(
                users_t.c.id,
                users_t.c.name,
                profiles_t.c.category,
                profiles_t.c.skills,
                profiles_t.c.experience_years,
                profiles_t.c.availability,
                profiles_t.c.is_available,
                profiles_t.c.location,
            )
            .select_from(users_t.join(profiles_t, profiles_t.c.user_id == users_t.c.id))
            .where(
                users_t.c.is_active.is_(True),
                profiles_t.c.verification_status == "Approved",
                func.lower(profiles_t.c.category).in_(worker_categories),
            )
        )
        if location and location.strip():
            prof_stmt = prof_stmt.where(profiles_t.c.location.ilike(f"%{location.strip()}%"))
        prof_rows = db.execute(prof_stmt.limit(bounded_limit)).all()

        professionals_out = [
            {
                "id": row.id,
                "name": row.name,
                "category": row.category,
                "skills": row.skills,
                "experience_years": row.experience_years,
                "availability": row.availability,
                "is_available": bool(row.is_available),
                "location": row.location,
            }
            for row in prof_rows
        ]

    return {
        "services": services_out,
        "professionals": professionals_out,
    }
