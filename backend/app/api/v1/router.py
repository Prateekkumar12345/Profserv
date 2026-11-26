from fastapi import APIRouter

from app.api.v1.endpoints import extraction, health

router = APIRouter()
router.include_router(health.router)
router.include_router(extraction.router)
