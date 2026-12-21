"""Version 1 API router composed from domain feature routers."""

from fastapi import APIRouter

from app.endpoint.v1.agency.router import router as agency_router
from app.endpoint.v1.agent.router import router as agent_router
from app.endpoint.v1.ai.router import router as ai_router
from app.endpoint.v1.auth.router import router as auth_router
from app.endpoint.v1.bookings.router import router as bookings_router
from app.endpoint.v1.invoices.router import router as invoices_router
from app.endpoint.v1.notifications.router import router as notifications_router
from app.endpoint.v1.payments.router import router as payments_router
from app.endpoint.v1.profile.router import router as profile_router
from app.endpoint.v1.services.router import router as services_router
from app.endpoint.v1.system.router import router as system_router
from app.endpoint.v1.workers.router import router as workers_router

api_v1_router = APIRouter()

for feature_router in (
    auth_router,
    services_router,
    bookings_router,
    invoices_router,
    workers_router,
    agency_router,
    notifications_router,
    payments_router,
    profile_router,
    ai_router,
    agent_router,
    system_router,
):
    api_v1_router.include_router(feature_router)
