from fastapi import APIRouter, Depends

from app.api.deps import get_current_settings
from app.core.config import Settings
from app.schemas.extraction import MessageResponse

router = APIRouter(tags=["health"])


@router.get("/health", response_model=MessageResponse)
def health(settings: Settings = Depends(get_current_settings)) -> MessageResponse:
    return MessageResponse(
        message=(
            f"{settings.APP_NAME} v{settings.APP_VERSION} is healthy. "
            f"Supported formats: {', '.join(sorted(settings.allowed_extensions_set))}."
        )
    )
