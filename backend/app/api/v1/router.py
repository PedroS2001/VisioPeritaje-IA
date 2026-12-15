"""Router principal de la API v1."""

from fastapi import APIRouter

from app.api.v1 import admin, analytics, auth, claims, health, settlement, vehicles

api_v1_router = APIRouter()
api_v1_router.include_router(health.router)
api_v1_router.include_router(auth.router)
api_v1_router.include_router(vehicles.router)
api_v1_router.include_router(claims.router)
api_v1_router.include_router(settlement.router)
api_v1_router.include_router(analytics.router)
api_v1_router.include_router(admin.router)
