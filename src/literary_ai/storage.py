"""Shared storage rules for the local, threaded workspace."""
from __future__ import annotations

import hashlib
import os
import re
import tempfile
from pathlib import Path
from threading import RLock

# One application process per vault. Never hold this lock across model requests.
write_lock = RLock()


class WorkspaceError(Exception):
    def __init__(self, code: str, message: str, status: int = 400) -> None:
        super().__init__(message)
        self.code, self.status = code, status


def identifier(value: str) -> str:
    if not isinstance(value, str) or not re.fullmatch(r'[\w-][\w .-]{0,179}', value) or value.endswith(('.', ' ')):
        raise WorkspaceError('invalid_id', '标识无效，请重新选择。')
    return value


def within(base: Path, *parts: str) -> Path:
    path = base.joinpath(*parts)
    if not path.resolve().is_relative_to(base.resolve()):
        raise WorkspaceError('invalid_path', '文件不在指定的存储目录内。')
    return path


def revision(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def atomic_write(path: Path, text: str, *, create: bool = False) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.NamedTemporaryFile(dir=path.parent, delete=False) as handle:
        temp = Path(handle.name)
        try:
            handle.write(text.encode('utf-8'))
            handle.flush()
            os.fsync(handle.fileno())
            handle.close()
            if create:
                # Publish without replacing a file added by Obsidian during a preview.
                os.link(temp, path)
            else:
                os.replace(temp, path)
        finally:
            handle.close()
            temp.unlink(missing_ok=True)
