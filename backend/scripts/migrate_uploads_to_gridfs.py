"""Move existing local uploads into MongoDB GridFS.

New uploads already go straight to GridFS. Run this once for records created by
older versions so the annotated-PDF and reprocess flows can stop reading
``UPLOAD_DIR``.

Usage (from the backend directory):
    python scripts/migrate_uploads_to_gridfs.py
    python scripts/migrate_uploads_to_gridfs.py --delete-local
"""

import argparse
import sys
from pathlib import Path
from typing import Any

from bson import ObjectId

BACKEND_ROOT = Path(__file__).resolve().parents[1]
if str(BACKEND_ROOT) not in sys.path:
    sys.path.insert(0, str(BACKEND_ROOT))

from app.core.config import settings
from app.db.mongo import get_document_records_collection, get_raw_extractions_collection
from app.services.document_file_store import DocumentFileStore
from app.utils.file_utils import resolve_uploaded_path, safe_filename

def _upload_dir() -> Path:
    path = Path(settings.UPLOAD_DIR)
    if not path.is_absolute():
        path = BACKEND_ROOT / path
    return path


def _migrate(
    *,
    delete_local: bool = False,
) -> None:
    file_store = DocumentFileStore()
    raw_collection = get_raw_extractions_collection()
    records_collection = get_document_records_collection()
    upload_dir = _upload_dir()

    migrated_ids: dict[str, ObjectId] = {}
    local_paths: set[Path] = set()
    raw_updates = 0
    record_updates = 0

    def _existing_gridfs_id(file_name: str | None) -> ObjectId | None:
        if not file_name:
            return None
        name = safe_filename(file_name)
        for item in file_store.bucket.find({"metadata.kind": "original"}):
            if safe_filename((item.metadata or {}).get("fileName") or item.filename) == name:
                return item._id
        return None

    def _store_local_file(
        file_info: dict[str, Any],
    ) -> tuple[ObjectId, str, Path | None] | None:
        old_url = str(file_info.get("fileUrl") or "")
        file_name = safe_filename(file_info.get("fileName"))
        if old_url in migrated_ids:
            file_id = migrated_ids[old_url]
            path = resolve_uploaded_path(old_url, file_name, upload_dir)
            return file_id, file_store.make_url(file_id), path

        path = resolve_uploaded_path(old_url, file_name, upload_dir)
        if path is None or not path.is_file():
            # The same report may already have been migrated from another
            # upload id; reuse that GridFS copy instead of leaving a broken URL.
            file_id = _existing_gridfs_id(file_name)
            return (file_id, file_store.make_url(file_id), None) if file_id else None
        file_id = file_store.put(
            path.read_bytes(),
            path.name,
            metadata={
                "kind": "original",
                "legacyFileUrl": old_url,
                "fileName": safe_filename(file_info.get("fileName")),
            },
        )
        migrated_ids[old_url] = file_id
        local_paths.add(path)
        return file_id, file_store.make_url(file_id), path

    raw_docs = list(raw_collection.find({"documentFile.fileUrl": {"$regex": "^local://uploads/"}}))
    for raw in raw_docs:
        file_info = raw.get("documentFile") or {}
        stored = _store_local_file(file_info)
        if stored is None:
            print(f"{raw['_id']}: local file missing; skipped.")
            continue
        file_id, new_url, _ = stored
        raw_collection.update_one(
            {"_id": raw["_id"]},
            {
                "$set": {
                    "documentFile.fileUrl": new_url,
                    "documentFile.gridfsId": file_id,
                }
            },
        )
        raw_updates += 1

        linked = records_collection.find(
            {
                "$or": [
                    {"rawExtractionId": raw["_id"]},
                    {"documentFile.fileUrl": file_info.get("fileUrl")},
                ]
            }
        )
        for record in linked:
            records_collection.update_one(
                {"_id": record["_id"]},
                {
                    "$set": {
                        "documentFile.fileUrl": new_url,
                        "documentFile.gridfsId": file_id,
                    }
                },
            )
            record_updates += 1

    # Records whose raw extraction was already removed still need their own URL.
    orphan_records = list(
        records_collection.find({"documentFile.fileUrl": {"$regex": "^local://uploads/"}})
    )
    for record in orphan_records:
        stored = _store_local_file(record.get("documentFile") or {})
        if stored is None:
            print(f"{record['_id']}: local file missing; skipped.")
            continue
        file_id, new_url, _ = stored
        records_collection.update_one(
            {"_id": record["_id"]},
            {
                "$set": {
                    "documentFile.fileUrl": new_url,
                    "documentFile.gridfsId": file_id,
                }
            },
        )
        record_updates += 1

    print(
        f"Uploaded {len(migrated_ids)} unique file(s) to GridFS bucket "
        f"'{file_store.bucket_name}'; updated {raw_updates} raw extraction(s) "
        f"and {record_updates} document record(s)."
    )

    if not delete_local:
        print("Local files were kept. Re-run with --delete-local to remove migrated copies.")
        return

    # Include files migrated by an earlier run so this command is idempotent.
    prior_files = file_store.bucket.find(
        {"metadata.kind": "original", "metadata.legacyFileUrl": {"$exists": True}}
    )
    verification_ids = set(migrated_ids.values())
    for item in prior_files:
        verification_ids.add(item._id)
        legacy_url = (item.metadata or {}).get("legacyFileUrl")
        path = resolve_uploaded_path(
            legacy_url, safe_filename(item.filename), upload_dir
        )
        if path is not None and path.is_file():
            local_paths.add(path)

    missing = [file_id for file_id in verification_ids if file_store.read(file_id) is None]
    if missing:
        print(f"Verification failed for {len(missing)} file(s); local files were kept.")
        return

    for path in local_paths:
        path.unlink(missing_ok=True)
    for path in upload_dir.glob("*_ai_annotated.pdf"):
        path.unlink(missing_ok=True)
    for path in upload_dir.glob("*_ai_annotated.json"):
        path.unlink(missing_ok=True)
    print(f"Removed {len(local_paths)} migrated local file(s) and cached annotations.")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--delete-local",
        action="store_true",
        help="Delete migrated local files after verifying GridFS copies.",
    )
    args = parser.parse_args()
    _migrate(delete_local=args.delete_local)
