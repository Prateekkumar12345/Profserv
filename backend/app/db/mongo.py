"""MongoDB connection and collection helpers."""

from pymongo import ASCENDING, DESCENDING, IndexModel, MongoClient
from pymongo.collection import Collection
from pymongo.database import Database

from app.core.config import settings

_client: MongoClient | None = None
_collections: dict[str, Collection] = {}
LEGACY_RELATED_TO_INDEX = "relatedTo.entityType_1_relatedTo.entityId_1"


def _drop_legacy_related_to_index(collection: Collection) -> None:
    if LEGACY_RELATED_TO_INDEX in collection.index_information():
        collection.drop_index(LEGACY_RELATED_TO_INDEX)


def get_client() -> MongoClient:
    global _client
    if _client is None:
        _client = MongoClient(
            settings.MONGODB_URI,
            serverSelectionTimeoutMS=settings.MONGODB_TIMEOUT_MS,
        )
    return _client


def get_database() -> Database:
    return get_client()[settings.MONGODB_DB_NAME]


def get_collection(name: str) -> Collection:
    """Return a cached collection handle, creating indexes on first use."""
    if name not in _collections:
        collection = get_database()[name]
        if name == settings.RAW_EXTRACTION_COLLECTION:
            collection.create_indexes(
                [
                    IndexModel([("organizationId", ASCENDING), ("processingStatus", ASCENDING)]),
                    IndexModel([("documentMasterId", ASCENDING)]),
                    IndexModel([("entityType", ASCENDING), ("entityId", ASCENDING)]),
                    IndexModel([("createdAt", DESCENDING)]),
                    IndexModel([("isDeleted", ASCENDING)]),
                ]
            )
            _drop_legacy_related_to_index(collection)
        elif name == "document_records":
            collection.create_indexes(
                [
                    IndexModel([("organizationId", ASCENDING), ("documentType", ASCENDING)]),
                    IndexModel([("documentMasterId", ASCENDING)]),
                    IndexModel([("rawExtractionId", ASCENDING)], sparse=True),
                    IndexModel([("entityType", ASCENDING), ("entityId", ASCENDING)]),
                    IndexModel([("createdAt", DESCENDING)]),
                    IndexModel([("isDeleted", ASCENDING)]),
                ]
            )
            _drop_legacy_related_to_index(collection)
        _collections[name] = collection
    return _collections[name]


def get_raw_extractions_collection() -> Collection:
    return get_collection(settings.RAW_EXTRACTION_COLLECTION)


def get_document_records_collection() -> Collection:
    return get_collection("document_records")


def get_document_master_data_collection() -> Collection:
    return get_collection("document_master_data")
