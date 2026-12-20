"""Object storage abstraction. Files are content-addressed and write-once: an existing object is never overwritten,
so uploaded originals can't be altered. Swap LocalStorage for an S3-compatible backend in production."""
import hashlib
import os
import secrets
from dataclasses import dataclass
from pathlib import Path
from typing import Protocol

from app.core.config import settings
from app.core.errors import NotFound

EXT = {"image/jpeg": ".jpg", "image/png": ".png", "image/webp": ".webp", "image/heic": ".heic",
       "application/pdf": ".pdf", "text/csv": ".csv", "audio/webm": ".webm", "audio/mpeg": ".mp3", "audio/wav": ".wav",
       "audio/ogg": ".ogg"}


@dataclass
class StoredObject:
    key: str
    sha256: str
    size: int


class Storage(Protocol):
    def save(self, data: bytes, content_type: str) -> StoredObject: ...

    def path(self, key: str) -> str: ...


class LocalStorage:
    def __init__(self, root: str):
        self.root = Path(root).resolve()
        self.root.mkdir(parents=True, exist_ok=True)

    def save(self, data: bytes, content_type: str) -> StoredObject:
        digest = hashlib.sha256(data).hexdigest()
        key = f"{digest[:2]}/{digest}-{secrets.token_hex(4)}{EXT.get(content_type, '.bin')}"
        target = self.root / key
        target.parent.mkdir(parents=True, exist_ok=True)
        fd = os.open(target, os.O_WRONLY | os.O_CREAT | os.O_EXCL | getattr(os, "O_BINARY", 0), 0o440)
        with os.fdopen(fd, "wb") as f:
            f.write(data)
        return StoredObject(key=key, sha256=digest, size=len(data))

    def path(self, key: str) -> str:
        p = (self.root / key).resolve()
        if self.root not in p.parents or not p.is_file():
            raise NotFound("File not found")
        return str(p)


_storage: Storage | None = None


def get_storage() -> Storage:
    global _storage
    if _storage is None:
        _storage = LocalStorage(settings.STORAGE_LOCAL_PATH)
    return _storage
