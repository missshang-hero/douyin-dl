from __future__ import annotations

import hashlib
import json
import mimetypes
import os
import shutil
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path
from typing import Any, Dict, Iterable, List, Optional

import aiofiles

from utils.logger import setup_logger
from utils.validators import sanitize_filename

logger = setup_logger("LocalAssetStorage")


@dataclass
class UploadedFile:
    """Backward-compatible record for files saved in local project storage."""

    local_path: Path
    object_key: str
    url: str
    role: str


class OssUploader:
    """Local asset storage compatibility layer.

    The public class name is kept so existing downloader code can keep using
    the same import, but no network transfer is performed. Files are already
    downloaded under the configured project folder; this class records local
    metadata and, for import-local calls, copies external files into the local
    asset store.
    """

    def __init__(self, config: Optional[Dict[str, Any]] = None):
        self.config = config or {}
        self.enabled = self._as_bool(self._cfg("enabled", "LOCAL_STORAGE_ENABLED", True))
        self.cleanup_local = False
        self.prefix = str(self._cfg("prefix", "LOCAL_STORAGE_PREFIX", "assets") or "assets")
        self.channel = str(self._cfg("channel", "LOCAL_STORAGE_CHANNEL", "douyin") or "douyin")
        self.bucket_name = "local"
        self.url_prefix = ""
        self.root = Path(str(self._cfg("root", "LOCAL_STORAGE_ROOT", "./Downloaded") or "./Downloaded"))

    def _cfg(self, key: str, env_key: str, default: Any) -> Any:
        if os.getenv(env_key) is not None:
            return os.getenv(env_key)
        value = self.config.get(key)
        return default if value is None or value == "" else value

    @staticmethod
    def _as_bool(value: Any) -> bool:
        if isinstance(value, str):
            return value.strip().lower() in {"1", "true", "yes", "on"}
        return bool(value)

    def configured(self) -> bool:
        return self.enabled

    async def upload_files(
        self,
        files: Iterable[Path],
        *,
        author_sec_uid: Optional[str],
        author_name: Optional[str],
        aweme_id: str,
        title: str,
        publish_date: str,
    ) -> List[UploadedFile]:
        """Record already-downloaded project files in the local asset index."""
        file_list = [Path(file) for file in files if Path(file).exists() and Path(file).is_file()]
        if not file_list or not self.enabled:
            return []

        records = [
            UploadedFile(
                local_path=file_path,
                object_key=self._object_key(
                    file_path,
                    author_sec_uid=author_sec_uid,
                    author_name=author_name,
                    aweme_id=aweme_id,
                    title=title,
                    publish_date=publish_date,
                ),
                url=str(file_path.resolve()),
                role=self._role_for_path(file_path),
            )
            for file_path in file_list
        ]
        await self._append_index(records, aweme_id=aweme_id, title=title)
        return records

    async def copy_files_to_store(
        self,
        files: Iterable[Path],
        *,
        author_sec_uid: Optional[str],
        author_name: Optional[str],
        asset_id: str,
        title: str,
        publish_date: str,
    ) -> List[UploadedFile]:
        file_list = [Path(file) for file in files if Path(file).exists() and Path(file).is_file()]
        if not file_list or not self.enabled:
            return []

        records: List[UploadedFile] = []
        for source in file_list:
            target_key = self._object_key(
                source,
                author_sec_uid=author_sec_uid,
                author_name=author_name,
                aweme_id=asset_id,
                title=title,
                publish_date=publish_date,
            )
            target = self.root / target_key
            target.parent.mkdir(parents=True, exist_ok=True)
            if source.resolve() != target.resolve():
                await self._copy_file(source, target)
            records.append(
                UploadedFile(
                    local_path=target,
                    object_key=target_key,
                    url=str(target.resolve()),
                    role=self._role_for_path(target),
                )
            )

        await self._append_index(records, aweme_id=asset_id, title=title)
        return records

    async def _copy_file(self, source: Path, target: Path) -> None:
        import asyncio

        await asyncio.to_thread(shutil.copy2, source, target)

    def _object_key(
        self,
        file_path: Path,
        *,
        author_sec_uid: Optional[str],
        author_name: Optional[str],
        aweme_id: str,
        title: str,
        publish_date: str,
    ) -> str:
        date_part = publish_date or datetime.now().strftime("%Y-%m-%d")
        channel_part = sanitize_filename(self.channel, max_length=40)
        author_part = sanitize_filename(author_name or author_sec_uid or "unknown", max_length=80)
        title_part = sanitize_filename(title or aweme_id or "untitled", max_length=120)
        work_part = sanitize_filename(f"{date_part}-{title_part}", max_length=150)
        parts = [self.prefix.strip("/"), channel_part, author_part, work_part, file_path.name]
        return "/".join(part.strip("/") for part in parts if part)

    async def _append_index(self, records: List[UploadedFile], *, aweme_id: str, title: str) -> None:
        index_path = self.root / ".local_store" / "assets.jsonl"
        index_path.parent.mkdir(parents=True, exist_ok=True)
        now = datetime.now().isoformat(timespec="seconds")
        async with aiofiles.open(index_path, "a", encoding="utf-8") as handle:
            for record in records:
                content_type, _ = mimetypes.guess_type(str(record.local_path))
                payload = {
                    "recorded_at": now,
                    "aweme_id": aweme_id,
                    "title": title,
                    "role": record.role,
                    "object_key": record.object_key,
                    "local_path": str(record.local_path.resolve()),
                    "content_type": content_type or "",
                    "file_size": record.local_path.stat().st_size if record.local_path.exists() else 0,
                    "sha256": self._sha256_file(record.local_path),
                }
                await handle.write(json.dumps(payload, ensure_ascii=False))
                await handle.write("\n")

    @staticmethod
    def _sha256_file(file_path: Path) -> str:
        if not file_path.exists() or not file_path.is_file():
            return ""
        digest = hashlib.sha256()
        with file_path.open("rb") as handle:
            for chunk in iter(lambda: handle.read(1024 * 1024), b""):
                digest.update(chunk)
        return digest.hexdigest()

    @staticmethod
    def _role_for_path(file_path: Path) -> str:
        suffix = file_path.suffix.lower()
        name = file_path.name.lower()
        if suffix == ".mp4":
            return "video"
        if suffix in {".mp3", ".m4a", ".wav", ".aac", ".opus", ".flac", ".ogg"}:
            return "music"
        if suffix == ".json":
            return "metadata"
        if "avatar" in name:
            return "avatar"
        if "cover" in name:
            return "cover"
        if suffix in {".jpg", ".jpeg", ".png", ".webp", ".gif"}:
            return "image"
        return "file"


LocalAssetStorage = OssUploader
