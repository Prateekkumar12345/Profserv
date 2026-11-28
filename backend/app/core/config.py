from functools import lru_cache

from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    """Application settings. Values can be overridden in a `.env` file or env vars."""

    model_config = SettingsConfigDict(
        env_file=".env",
        env_file_encoding="utf-8",
        extra="ignore",
        case_sensitive=False,
    )

    APP_NAME: str = "Blood Report Extraction API"
    APP_VERSION: str = "0.1.0"
    API_V1_PREFIX: str = "/api/v1"
    DEBUG: bool = False

    BACKEND_CORS_ORIGINS: list[str] = [
        "http://localhost:5173",
        "http://127.0.0.1:5173",
        "http://localhost:3000",
    ]

    MAX_UPLOAD_SIZE_MB: int = 25
    ALLOWED_EXTENSIONS: list[str] = [".pdf", ".docx"]

    # MongoDB persistence for raw document extractions.
    MONGODB_URI: str = "mongodb://localhost:27017/"
    MONGODB_DB_NAME: str = "profserv"
    RAW_EXTRACTION_COLLECTION: str = "document_raw_extractions"
    MONGODB_TIMEOUT_MS: int = 5000

    # Defaults used when the API is called without explicit organization/master IDs.
    DEFAULT_ORGANIZATION_ID: str = "66f100000000000000000001"
    DEFAULT_DOCUMENT_MASTER_ID: str = "66f100000000000000000005"
    DEFAULT_USER_ID: str = "66f100000000000000000002"
    # Uploaded files and generated annotated PDFs live in GridFS. The legacy
    # UPLOAD_DIR setting is retained only so older local:// records can still be
    # read until they are migrated with scripts/migrate_uploads_to_gridfs.py.
    GRIDFS_BUCKET_NAME: str = "document_files"
    DOCUMENT_STORAGE_BASE_URL: str = "gridfs"
    UPLOAD_DIR: str = "uploads"

    # Optional OCR fallback for scanned PDFs (needs poppler + tesseract installed).
    OCR_ENABLED: bool = False
    TESSERACT_CMD: str | None = None

    # Azure OpenAI used for AI field extraction against the active document master.
    AZURE_OPENAI_KEY: str | None = None
    AZURE_OPENAI_ENDPOINT: str | None = None
    AZURE_OPENAI_DEPLOYMENT: str = "gpt-oss-120b"
    AZURE_OPENAI_API_VERSION: str = "2024-10-21"
    AI_FIELD_EXTRACTION_ENABLED: bool = True
    # When true, a failed AI pass fails the job instead of silently falling back
    # to deterministic text matching.
    AI_FIELD_EXTRACTION_REQUIRED: bool = True
    AI_FIELD_EXTRACTION_TIMEOUT_SECONDS: float = 90.0
    AI_FIELD_EXTRACTION_MAX_CHARS: int = 20000
    AI_FIELD_EXTRACTION_MAX_OUTPUT_TOKENS: int = 8000

    @property
    def ai_field_extraction_configured(self) -> bool:
        return bool(
            self.AZURE_OPENAI_KEY
            and self.AZURE_OPENAI_ENDPOINT
            and self.AZURE_OPENAI_DEPLOYMENT
        )

    @property
    def max_upload_bytes(self) -> int:
        return self.MAX_UPLOAD_SIZE_MB * 1024 * 1024

    @property
    def allowed_extensions_set(self) -> set[str]:
        return {ext.lower() for ext in self.ALLOWED_EXTENSIONS}


@lru_cache
def get_settings() -> Settings:
    return Settings()


settings = get_settings()
