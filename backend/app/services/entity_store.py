"""Entity lookups and document counts for entity-based management APIs."""

import re
from datetime import datetime, timezone
from typing import Any

from bson import ObjectId
from pymongo.collection import Collection

from app.db.mongo import get_collection
from app.schemas.document_management import EntityType

ENTITY_COLLECTIONS: dict[str, str] = {
    "PATIENT": "patients",
    "USER": "users",
    "EMPLOYEE": "employees",
    "STUDENT": "students",
    "CLIENT": "clients",
    "ORGANIZATION": "organizations",
}

NAME_FIELDS = ("name", "entityName", "fullName", "patientName")
REVIEW_IN_PROGRESS_STATUSES = {"PENDING", "IN_REVIEW"}


def review_status(document: dict[str, Any]) -> str:
    """Normalize legacy PENDING records to the current IN_REVIEW stage."""
    status = (document.get("review") or {}).get("status")
    return "IN_REVIEW" if status == "PENDING" else status


def _oid(value: str | ObjectId) -> ObjectId:
    if isinstance(value, ObjectId):
        return value
    try:
        return ObjectId(str(value))
    except Exception as exc:
        raise ValueError(f"Invalid ObjectId: {value}") from exc


def _base_query(organization_id: ObjectId | str) -> dict[str, Any]:
    return {
        "organizationId": _oid(organization_id),
        "isDeleted": {"$ne": True},
    }


def _entity_query(entity_type: str, organization_id: ObjectId | str) -> dict[str, Any]:
    if entity_type == "ORGANIZATION":
        # The organization is its own entity; its seed document has no
        # organizationId of its own.
        return {"_id": _oid(organization_id), "isDeleted": {"$ne": True}}
    return _base_query(organization_id)


def display_name(entity: dict[str, Any]) -> str:
    for field in NAME_FIELDS:
        if entity.get(field):
            return str(entity[field])
    return str(entity["_id"])


def _entity_type_expression() -> str:
    return "$entityType"


def _entity_id_expression() -> str:
    return "$entityId"


def _sort_timestamp(value: Any) -> float:
    """Make naive and timezone-aware MongoDB dates comparable for sorting."""
    if not isinstance(value, datetime):
        return 0.0
    if value.tzinfo is None:
        return value.replace(tzinfo=datetime.now().astimezone().tzinfo).timestamp()
    return value.timestamp()


def entity_document_summary(organization_id: ObjectId | str) -> dict[str, int]:
    """Document counts per entity type, including zero-count types."""
    pipeline = [
        {"$match": _base_query(organization_id)},
        {"$project": {"entityType": _entity_type_expression()}},
        {"$group": {"_id": "$entityType", "totalDocuments": {"$sum": 1}}},
    ]
    counts = {
        row["_id"]: row["totalDocuments"]
        for row in get_collection("document_records").aggregate(pipeline)
        if row.get("_id")
    }
    return {
        entity_type: counts.get(entity_type, 0)
        for entity_type in ENTITY_COLLECTIONS
    }


def _entity_document_stats(
    organization_id: ObjectId | str,
    entity_type: str,
) -> dict[ObjectId, dict[str, Any]]:
    pipeline = [
        {
            "$match": {
                **_base_query(organization_id),
                "$expr": {"$eq": [_entity_type_expression(), entity_type]},
            }
        },
        {
            "$group": {
                "_id": _entity_id_expression(),
                "totalDocuments": {"$sum": 1},
                "lastUploadedAt": {"$max": "$documentFile.uploadedAt"},
                "pendingReviewCount": {
                    "$sum": {
                        "$cond": [
                            {"$in": ["$review.status", sorted(REVIEW_IN_PROGRESS_STATUSES)]},
                            1,
                            0,
                        ]
                    }
                },
            }
        },
    ]
    return {
        row["_id"]: row
        for row in get_collection("document_records").aggregate(pipeline)
        if row.get("_id")
    }


def get_entity(
    entity_type: str,
    entity_id: str | ObjectId,
    organization_id: ObjectId | str,
) -> dict[str, Any] | None:
    collection_name = ENTITY_COLLECTIONS.get(entity_type)
    if collection_name is None:
        return None
    return get_collection(collection_name).find_one(
        {"_id": _oid(entity_id), **_entity_query(entity_type, organization_id)}
    )


def find_entity_by_name(
    entity_type: str,
    name: str,
    organization_id: ObjectId | str,
) -> dict[str, Any] | None:
    """Find an entity by one of its display-name fields, case-insensitively."""
    collection_name = ENTITY_COLLECTIONS.get(entity_type)
    clean = str(name or "").strip()
    if collection_name is None or not clean:
        return None
    pattern = re.escape(clean)
    return get_collection(collection_name).find_one(
        {
            **_entity_query(entity_type, organization_id),
            "$or": [
                {field: {"$regex": f"^{pattern}$", "$options": "i"}}
                for field in NAME_FIELDS
            ],
        }
    )


def resolve_or_create_entity(
    entity_type: str,
    name: str,
    organization_id: ObjectId | str,
    user_id: ObjectId | str | None = None,
) -> dict[str, Any]:
    """Reuse an entity with this name or create it for the organization."""
    if entity_type not in ENTITY_COLLECTIONS:
        raise ValueError(f"Invalid entityType: {entity_type}")
    clean = str(name or "").strip()
    if not clean:
        raise ValueError("Entity name is required.")

    if entity_type == "ORGANIZATION":
        organization = get_entity("ORGANIZATION", organization_id, organization_id)
        if organization is not None:
            return organization

    existing = find_entity_by_name(entity_type, clean, organization_id)
    if existing is not None:
        return existing

    now = datetime.now(timezone.utc)
    entity: dict[str, Any] = {
        "_id": ObjectId(),
        "organizationId": _oid(organization_id),
        "name": clean,
        "entityName": clean,
        "isDeleted": False,
        "createdAt": now,
        "updatedAt": now,
    }
    if user_id:
        entity["createdBy"] = _oid(user_id)
        entity["updatedBy"] = _oid(user_id)
    get_collection(ENTITY_COLLECTIONS[entity_type]).insert_one(entity)
    return entity


def list_entities(
    entity_type: str,
    organization_id: ObjectId | str,
    *,
    page: int = 1,
    limit: int = 10,
    search: str | None = None,
    sort_by: str = "entityName",
    sort_dir: str = "asc",
) -> tuple[list[dict[str, Any]], int]:
    """Return entities with their document counts, searchable/sortable/paginated."""
    collection_name = ENTITY_COLLECTIONS.get(entity_type)
    if collection_name is None:
        return [], 0

    query = _entity_query(entity_type, organization_id)
    if search:
        pattern = re.escape(search)
        clauses: list[dict[str, Any]] = [
            {field: {"$regex": pattern, "$options": "i"}} for field in NAME_FIELDS
        ]
        if ObjectId.is_valid(search):
            clauses.append({"_id": _oid(search)})
        query["$or"] = clauses

    stats = _entity_document_stats(organization_id, entity_type)
    items: list[dict[str, Any]] = []
    for entity in get_collection(collection_name).find(query):
        stat = stats.get(entity["_id"], {})
        items.append(
            {
                "entityType": entity_type,
                "entityId": str(entity["_id"]),
                "entityName": display_name(entity),
                "totalDocuments": stat.get("totalDocuments", 0),
                "lastUploadedAt": stat.get("lastUploadedAt"),
            }
        )

    sort_keys = {
        "entityName": lambda item: item["entityName"].lower(),
        "entityId": lambda item: item["entityId"],
        "totalDocuments": lambda item: item["totalDocuments"],
        "lastUploadedAt": lambda item: _sort_timestamp(item["lastUploadedAt"]),
    }
    items.sort(
        key=sort_keys.get(sort_by, sort_keys["entityName"]),
        reverse=sort_dir.lower() == "desc",
    )

    total = len(items)
    start = (page - 1) * limit
    return items[start : start + limit], total


def all_entities(
    organization_id: ObjectId | str,
    *,
    limit: int = 500,
) -> list[dict[str, Any]]:
    """Return a flat picker list across every entity collection."""
    items: list[dict[str, Any]] = []
    for entity_type in ENTITY_COLLECTIONS:
        page_items, _ = list_entities(
            entity_type,
            organization_id,
            page=1,
            limit=limit,
        )
        items.extend(page_items)
    return items


def documents_for_entity(
    entity_type: str,
    entity_id: str | ObjectId,
    organization_id: ObjectId | str,
    *,
    page: int = 1,
    limit: int = 10,
    sort_by: str = "uploadedAt",
    sort_dir: str = "desc",
) -> tuple[list[dict[str, Any]], int, int]:
    """Return document summaries for one entity, plus total and pending counts."""
    oid = _oid(entity_id)
    query = {
        **_base_query(organization_id),
        "entityType": entity_type,
        "entityId": oid,
    }
    collection: Collection = get_collection("document_records")
    docs = list(collection.find(query))
    pending = sum(
        1 for doc in docs if review_status(doc) in REVIEW_IN_PROGRESS_STATUSES
    )

    sort_keys = {
        "uploadedAt": lambda doc: _sort_timestamp(
            (doc.get("documentFile") or {}).get("uploadedAt")
        ),
        "documentName": lambda doc: doc.get("documentName", "") or "",
        "reviewStatus": lambda doc: doc.get("review", {}).get("status", "") or "",
    }
    docs.sort(
        key=lambda doc: sort_keys.get(sort_by, sort_keys["uploadedAt"])(doc),
        reverse=sort_dir.lower() == "desc",
    )
    total = len(docs)
    start = (page - 1) * limit
    return docs[start : start + limit], total, pending
