from pathlib import Path

from fastapi import UploadFile


class UnsupportedFileTypeError(ValueError):
    """Raised when the uploaded file extension is not supported."""


class FileTooLargeError(ValueError):
    """Raised when the uploaded file exceeds the configured size limit."""


class EmptyFileError(ValueError):
    """Raised when the uploaded file contains no bytes."""


def safe_filename(filename: str | None) -> str:
    """Strip any directory components from a client-supplied filename."""
    if not filename:
        return "unnamed"
    return Path(filename.replace("\\", "/")).name or "unnamed"


def validate_extension(filename: str, allowed: set[str]) -> str:
    """Validate the extension and return it in lowercase (e.g. ``.pdf``)."""
    suffix = Path(safe_filename(filename)).suffix.lower()
    if not suffix:
        raise UnsupportedFileTypeError(
            "File has no extension. Supported formats: " + ", ".join(sorted(allowed))
        )
    if suffix not in allowed:
        raise UnsupportedFileTypeError(
            f"Unsupported file type '{suffix}'. Supported formats: "
            + ", ".join(sorted(allowed))
            + (" (old .doc files must be saved as .docx)" if ".docx" in allowed else "")
        )
    return suffix


def resolve_uploaded_path(
    file_url: str | None, fallback_name: str | None, upload_dir: Path
) -> Path | None:
    """Resolve a stored ``local://uploads/...`` URL to a file inside upload_dir.

    Returns None for other URL schemes or paths that try to escape upload_dir.
    """
    raw = str(file_url or "").strip()
    if raw.startswith("local://uploads/"):
        raw = raw[len("local://uploads/") :]
    elif raw and "://" in raw:
        return None
    name = safe_filename(raw or fallback_name)
    if not name or name in {".", ".."}:
        return None

    root = upload_dir.resolve()
    path = (upload_dir / name).resolve()
    try:
        path.relative_to(root)
    except ValueError:
        return None
    return path if path.is_file() else None


def validate_size(size_bytes: int, max_bytes: int) -> None:
    if size_bytes == 0:
        raise EmptyFileError("The uploaded file is empty.")
    if size_bytes > max_bytes:
        raise FileTooLargeError(
            f"File size ({size_bytes / 1024 / 1024:.1f} MB) exceeds the "
            f"limit of {max_bytes / 1024 / 1024:.1f} MB."
        )


async def read_upload_to_temp(file: UploadFile, suffix: str, destination: Path) -> int:
    """Stream an UploadFile to a temporary path and return the number of bytes written."""
    written = 0
    with destination.open("wb") as out:
        while True:
            chunk = await file.read(1024 * 1024)
            if not chunk:
                break
            out.write(chunk)
            written += len(chunk)
    await file.seek(0)
    return written
