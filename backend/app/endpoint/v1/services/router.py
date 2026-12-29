from fastapi import APIRouter, Query
from app.endpoint.v1.shared import *
from app.endpoint.v1.shared import _haversine_km, _services_data
from app.services import redis_cache

router = APIRouter()


@router.get(f"{settings.api_prefix}/categories")
def list_categories(db: Session = Depends(get_db)):
    cached = redis_cache.get_json(redis_cache.CATEGORIES_KEY)
    if isinstance(cached, list):
        return cached
    categories = db.scalars(select(ServiceCategory).where(ServiceCategory.active.is_(True)).order_by(ServiceCategory.sort_order, ServiceCategory.name)).all()
    subcategories = db.scalars(select(ServiceSubcategory).where(ServiceSubcategory.active.is_(True)).order_by(ServiceSubcategory.name)).all()
    services = db.scalars(select(Service).where(Service.active.is_(True))).all()
    subs_by_cat: dict[str, list[dict]] = {}
    for sub in subcategories:
        subs_by_cat.setdefault(sub.category_id, []).append({"id": sub.id, "name": sub.name, "slug": sub.slug, "description": sub.description})
    counts: dict[str, int] = {}
    for svc in services:
        counts[svc.category.casefold()] = counts.get(svc.category.casefold(), 0) + 1
    payload = [
        {
            "id": cat.id, "name": cat.name, "slug": cat.slug, "description": cat.description,
            "image_key": cat.image_key, "sort_order": cat.sort_order,
            "service_count": counts.get(cat.name.casefold(), 0),
            "subcategories": subs_by_cat.get(cat.id, []),
        }
        for cat in categories
    ]
    redis_cache.set_json(redis_cache.CATEGORIES_KEY, payload, settings.cache_categories_ttl_seconds)
    return payload


@router.get(f"{settings.api_prefix}/campaigns")
def list_campaigns(db: Session = Depends(get_db)):
    cached = redis_cache.get_json(redis_cache.CAMPAIGNS_KEY)
    if isinstance(cached, list):
        return cached
    rows = db.scalars(select(PromotionalCampaign).where(PromotionalCampaign.active.is_(True)).order_by(PromotionalCampaign.created_at.desc())).all()
    payload = [
        {
            "id": r.id, "title": r.title, "subtitle": r.subtitle, "badge": r.badge,
            "discount_text": r.discount_text, "target_category": r.target_category,
        }
        for r in rows
    ]
    redis_cache.set_json(redis_cache.CAMPAIGNS_KEY, payload, settings.cache_campaigns_ttl_seconds)
    return payload


@router.get(f"{settings.api_prefix}/services")
def list_services(
    q: str | None = None,
    category: str | None = None,
    subcategory: str | None = None,
    location: str | None = Query(default=None, max_length=240),
    latitude: float | None = Query(default=None, ge=-90, le=90),
    longitude: float | None = Query(default=None, ge=-180, le=180),
    db: Session = Depends(get_db),
):
    if (latitude is None) != (longitude is None):
        raise HTTPException(status_code=422, detail="Provide both latitude and longitude for location filtering")
    cacheable = not location and latitude is None and longitude is None
    cache_key = redis_cache.services_cache_key(q=q, category=category, subcategory=subcategory) if cacheable else None
    if cache_key:
        cached = redis_cache.get_json(cache_key)
        if isinstance(cached, list):
            return cached
    query = select(Service).where(Service.active.is_(True)).order_by(Service.name)
    services = db.scalars(query).all()
    if category and category.lower() != "all":
        services = [service for service in services if service.category.lower() == category.lower() or service.worker_category.lower() == category.lower()]
    if subcategory and subcategory.lower() != "all":
        services = [service for service in services if service.subcategory.lower() == subcategory.lower()]
    if q:
        words = q.casefold().split()
        services = [service for service in services if any(word in f"{service.name} {service.category} {service.subcategory} {service.description}".casefold() for word in words)]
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
                gps_matches = _haversine_km(latitude, longitude, float(pin.latitude), float(pin.longitude)) <= 25
            if location_matches or gps_matches:
                matching_categories.add(profile.category.casefold())
                matching_worker_ids.append(profile.user_id)
        if matching_worker_ids:
            extra_categories = db.scalars(
                select(WorkerServiceCategory.category).where(WorkerServiceCategory.worker_id.in_(matching_worker_ids))
            ).all()
            matching_categories.update(cat.casefold() for cat in extra_categories)
        services = [service for service in services if service.worker_category.casefold() in matching_categories]
    payload = _services_data(services, db)
    if cache_key:
        redis_cache.set_json(cache_key, payload, settings.cache_services_ttl_seconds)
    return payload


@router.get(f"{settings.api_prefix}/workers/discover")
def discover_workers(
    category: str | None = None,
    location: str | None = None,
    latitude: float | None = Query(default=None, ge=-90, le=90),
    longitude: float | None = Query(default=None, ge=-180, le=180),
    db: Session = Depends(get_db),
):
    rows = db.execute(
        select(User, WorkerProfile, WorkerProfileLocation)
        .join(WorkerProfile, WorkerProfile.user_id == User.id)
        .outerjoin(WorkerProfileLocation, WorkerProfileLocation.user_id == User.id)
        .where(User.is_active.is_(True), WorkerProfile.verification_status == "Approved", WorkerProfile.is_available.is_(True))
    ).all()
    if not rows:
        return []
    worker_ids = [u.id for u, _, _ in rows]
    ratings = {
        wid: (round(float(avg_r or 0), 1), int(cnt or 0))
        for wid, avg_r, cnt in db.execute(
            select(Review.worker_id, func.avg(Review.rating), func.count(Review.id))
            .where(Review.worker_id.in_(worker_ids))
            .group_by(Review.worker_id)
        ).all()
    }
    cats_by_worker: dict[str, list[str]] = {}
    for wid, cat in db.execute(select(WorkerServiceCategory.worker_id, WorkerServiceCategory.category).where(WorkerServiceCategory.worker_id.in_(worker_ids))).all():
        cats_by_worker.setdefault(wid, []).append(cat)

    result = []
    for user, profile, pin in rows:
        categories = cats_by_worker.get(user.id) or [profile.category]
        if category and category.lower() != "all" and category.lower() not in {c.lower() for c in categories}:
            continue
        if location and location.casefold() not in profile.location.casefold():
            continue
        distance_km = None
        if latitude is not None and longitude is not None and pin:
            distance_km = round(_haversine_km(latitude, longitude, float(pin.latitude), float(pin.longitude)), 1)
        avg_r, rev_cnt = ratings.get(user.id, (4.8, 0))
        result.append({
            "id": user.id, "name": user.name, "category": profile.category,
            "categories": categories, "skills": profile.skills,
            "experience_years": profile.experience_years,
            "availability": profile.availability,
            "is_available": profile.is_available,
            "location": profile.location,
            "working_hours": profile.working_hours,
            "bio": profile.bio,
            "rating": avg_r, "review_count": rev_cnt,
            "distance_km": distance_km,
            "verified": True,
        })
    result.sort(key=lambda r: (not r["is_available"], r["distance_km"] if r["distance_km"] is not None else 9999, -r["rating"]))
    return result


@router.get(f"{settings.api_prefix}/professionals")
def list_professionals(category: str | None = None, location: str | None = None, db: Session = Depends(get_db)):
    query = select(User, WorkerProfile).join(WorkerProfile, WorkerProfile.user_id == User.id).where(
        User.is_active.is_(True),
        WorkerProfile.verification_status == "Approved",
        WorkerProfile.is_available.is_(True),
    )
    if category:
        query = query.where(func.lower(WorkerProfile.category) == category.lower())
    rows = db.execute(query).all()
    result = []
    for user, profile in rows:
        if location and location.casefold() not in profile.location.casefold():
            continue
        result.append({"id": user.id, "name": user.name, "category": profile.category, "skills": profile.skills, "experience_years": profile.experience_years, "availability": profile.availability, "location": profile.location})
    return result
