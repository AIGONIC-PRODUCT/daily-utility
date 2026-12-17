import json
import math
from functools import lru_cache
from pathlib import Path

from fastapi import APIRouter, Query
from app.endpoint.v1.shared import *
from app.endpoint.v1.shared import _services_data

router = APIRouter()

SAMPLE_PROVIDER_FILE = Path(__file__).resolve().parents[3] / "data" / "coimbatore_sample_providers.json"


@lru_cache(maxsize=1)
def _sample_provider_data() -> dict:
    return json.loads(SAMPLE_PROVIDER_FILE.read_text(encoding="utf-8"))

@router.get(f"{settings.api_prefix}/services")
def list_services(
    q: str | None = None,
    category: str | None = None,
    location: str | None = Query(default=None, max_length=240),
    latitude: float | None = Query(default=None, ge=-90, le=90),
    longitude: float | None = Query(default=None, ge=-180, le=180),
    db: Session = Depends(get_db),
):
    if (latitude is None) != (longitude is None):
        raise HTTPException(status_code=422, detail="Provide both latitude and longitude for location filtering")
    query = select(Service).where(Service.active.is_(True)).order_by(Service.name)
    services = db.scalars(query).all()
    if category:
        services = [service for service in services if service.category.lower() == category.lower() or service.worker_category.lower() == category.lower()]
    if q:
        words = q.casefold().split()
        services = [service for service in services if any(word in f"{service.name} {service.category} {service.description}".casefold() for word in words)]
    if location or latitude is not None:
        profiles = db.execute(
            select(WorkerProfile, WorkerProfileLocation, User.is_active)
            .join(User, User.id == WorkerProfile.user_id)
            .outerjoin(WorkerProfileLocation, WorkerProfileLocation.user_id == WorkerProfile.user_id)
            .where(WorkerProfile.verification_status == "Approved", User.is_active.is_(True))
        ).all()
        matching_worker_ids: list[str] = []
        matching_categories = set()
        for profile, pin, _is_active in profiles:
            location_matches = bool(location and location.casefold() in profile.location.casefold())
            gps_matches = False
            if latitude is not None and longitude is not None and pin:
                lat1 = math.radians(latitude)
                lat2 = math.radians(float(pin.latitude))
                delta_lat = lat2 - lat1
                delta_lon = math.radians(float(pin.longitude) - longitude)
                haversine = math.sin(delta_lat / 2) ** 2 + math.cos(lat1) * math.cos(lat2) * math.sin(delta_lon / 2) ** 2
                gps_matches = 6371 * 2 * math.asin(min(1, math.sqrt(haversine))) <= 25
            if location_matches or gps_matches:
                matching_categories.add(profile.category.casefold())
                matching_worker_ids.append(profile.user_id)
        if matching_worker_ids:
            extra_categories = db.scalars(
                select(WorkerServiceCategory.category).where(WorkerServiceCategory.worker_id.in_(matching_worker_ids))
            ).all()
            matching_categories.update(category.casefold() for category in extra_categories)
        services = [service for service in services if service.worker_category.casefold() in matching_categories]
    return _services_data(services, db)


@router.get(f"{settings.api_prefix}/professionals")
def list_professionals(category: str | None = None, location: str | None = None, db: Session = Depends(get_db)):
    query = select(User, WorkerProfile).join(WorkerProfile, WorkerProfile.user_id == User.id).where(User.is_active.is_(True), WorkerProfile.verification_status == "Approved")
    if category:
        query = query.where(func.lower(WorkerProfile.category) == category.lower())
    rows = db.execute(query).all()
    result = []
    for user, profile in rows:
        if location and location.casefold() not in profile.location.casefold():
            continue
        result.append({"id": user.id, "name": user.name, "category": profile.category, "skills": profile.skills, "experience_years": profile.experience_years, "availability": profile.availability, "location": profile.location})
    return result


@router.get(f"{settings.api_prefix}/sample-providers")
def list_sample_providers(
    q: str | None = Query(default=None, max_length=120),
    category: str | None = Query(default=None, max_length=100),
    region: str | None = Query(default=None, max_length=40),
    availability: str = Query(default="Available", pattern="^(Available|Busy|Unavailable|All)$"),
    limit: int = Query(default=250, ge=1, le=250),
):
    """Search the supplied Coimbatore demo directory without presenting it as verified workers."""
    payload = _sample_provider_data()
    query = (q or "").casefold().strip()
    providers = payload["providers"]
    if category and category.casefold() != "all":
        providers = [row for row in providers if row["category"].casefold() == category.casefold()]
    if region and region.casefold() != "all":
        providers = [row for row in providers if row["region"].casefold() == region.casefold()]
    if availability != "All":
        providers = [row for row in providers if row["availability"] == availability]
    if query:
        providers = [
            row for row in providers
            if query in f"{row['name']} {row['category']} {row['address_sample']} {row['region']} {row['district']}".casefold()
        ]
    availability_order = {"Available": 0, "Busy": 1, "Unavailable": 2}
    providers.sort(key=lambda row: (availability_order.get(row["availability"], 3), -row["rating"], -row["review_count"], row["name"]))
    return {
        "notice": payload["notice"],
        "currency": payload["currency"],
        "total": len(providers),
        "providers": providers[:limit],
    }
