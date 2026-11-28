"""GridFS persistence for original uploads and generated annotated PDFs.

New uploads are written to this store instead of the local ``UPLOAD_DIR``.
``documentFile.fileUrl`` uses the ``gridfs://<bucket>/<fileId>`` scheme, and the
same ObjectId is also kept in ``documentFile.gridfsId`` for quick lookup.
"""

import re
from io import BytesIO
from typing import Any

from bson import ObjectId
from bson.errors import InvalidId
from gridfs import GridFSBucket, NoFile
from pymongo import DESCENDING
from pymongo.database import Database

from app.core.config import settings
from app.db.mongo import get_database

GRIDFS_URL_RE = re.compile(r"^gridfs://(?:[^/]+/)?([0-9a-fA-F]{24})$")


class DocumentFileStore:
    """Small GridFS wrapper with document-specific URL handling."""

    def __init__(
        self,
        database: Database | None = None,
        bucket_name: str | None = None,
    ) -> None:
        self.bucket_name = bucket_name or settings.GRIDFS_BUCKET_NAME
        self.bucket = GridFSBucket(
            database or get_database(), bucket_name=self.bucket_name
        )

    def put(
        self,
        data: bytes,
        filename: str,
        *,
        kind: str = "original",
        metadata: dict[str, Any] | None = None,
    ) -> ObjectId:
        """Store bytes and return the GridFS file id."""
        meta = dict(metadata or {})
        meta["kind"] = kind
        return self.bucket.upload_from_stream(
            filename, BytesIO(data), metadata=meta
        )

    def make_url(self, file_id: ObjectId | str) -> str:
        return f"gridfs://{self.bucket_name}/{ObjectId(str(file_id))}"

    @staticmethod
    def parse_url(file_url: str | None) -> ObjectId | None:
        match = GRIDFS_URL_RE.match(str(file_url or "").strip())
        return ObjectId(match.group(1)) if match else None

    def file_id(self, file_info: dict[str, Any] | None) -> ObjectId | None:
        """Resolve a documentFile object to its GridFS id, if present."""
        info = file_info or {}
        value = info.get("gridfsId")
        if value:
            try:
                return ObjectId(str(value))
            except (InvalidId, TypeError, ValueError):
                pass
        return self.parse_url(info.get("fileUrl"))

    def read(self, file_id: ObjectId | str | None) -> tuple[bytes, dict[str, Any]] | None:
        """Return file bytes and metadata, or None when the file is missing."""
        if file_id is None:
            return None
        try:
            oid = ObjectId(str(file_id))
            handle = self.bucket.open_download_stream(oid)
            return handle.read(), dict(handle.metadata or {})
        except (NoFile, InvalidId, TypeError, ValueError):
            return None

    def find_one(self, query: dict[str, Any]) -> ObjectId | None:
        cursor = self.bucket.find(query).sort("uploadDate", DESCENDING).limit(1)
        try:
            return next(cursor)._id
        except StopIteration:
            return None

    def delete(self, file_id: ObjectId | str | None) -> bool:
        if file_id is None:
            return False
        try:
            self.bucket.delete(ObjectId(str(file_id)))
            return True
        except (NoFile, InvalidId, TypeError, ValueError):
            return False

    def delete_many(self, query: dict[str, Any]) -> int:
        ids = [item._id for item in self.bucket.find(query)]
        return sum(1 for file_id in ids if self.delete(file_id))
