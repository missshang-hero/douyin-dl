from __future__ import annotations

import logging
import mimetypes
import os
import posixpath
import time
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path
from typing import Any, Dict, Iterable, List, Optional

from utils.logger import setup_logger
from utils.validators import sanitize_filename

logger = setup_logger("OssUploader", console_level=logging.INFO)


@dataclass
class UploadedFile:
    local_path: Path
    object_key: str
    url: str
    role: str


class OssUploader:
    """Aliyun OSS uploader for the download-then-upload lifecycle."""

    def __init__(self, config: Optional[Dict[str, Any]] = None):
        self.config = config or {}
        self.enabled = self._as_bool(self._cfg("enabled", "OSS_ENABLED", False))
        self.cleanup_local = self._as_bool(self._cfg("cleanup_local", "OSS_CLEANUP_LOCAL", False))
        self.prefix = str(self._cfg("prefix", "OSS_PREFIX", "raw") or "raw")
        self.channel = str(self._cfg("channel", "OSS_CHANNEL", "抖音") or "抖音")
        self.endpoint = str(self._cfg("endpoint", "OSS_ENDPOINT", "") or "")
        self.access_key_id = str(self._cfg("access_key_id", "OSS_ACCESS_KEY_ID", "") or "")
        self.access_key_secret = str(
            self._cfg("access_key_secret", "OSS_ACCESS_KEY_SECRET", "") or ""
        )
        self.bucket_name = str(self._cfg("bucket_name", "OSS_BUCKET_NAME", "") or "")
        self.url_prefix = str(self._cfg("url_prefix", "OSS_URL_PREFIX", "") or "")
        self.upload_timeout_seconds = int(
            self._cfg("upload_timeout_seconds", "OSS_UPLOAD_TIMEOUT_SECONDS", 60) or 60
        )
        self.upload_retries = max(1, int(self._cfg("upload_retries", "OSS_UPLOAD_RETRIES", 3) or 3))
        self.multipart_threshold_mb = max(
            1, int(self._cfg("multipart_threshold_mb", "OSS_MULTIPART_THRESHOLD_MB", 8) or 8)
        )
        self.multipart_part_size_mb = max(
            1, int(self._cfg("multipart_part_size_mb", "OSS_MULTIPART_PART_SIZE_MB", 8) or 8)
        )
        self.multipart_threads = max(
            1, int(self._cfg("multipart_threads", "OSS_MULTIPART_THREADS", 3) or 3)
        )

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
        if not self.enabled:
            return False
        return all(
            [
                self.endpoint,
                self.access_key_id,
                self.access_key_secret,
                self.bucket_name,
            ]
        )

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
        file_list = [Path(file) for file in files if Path(file).exists() and Path(file).is_file()]
        if not file_list:
            return []
        if not self.enabled:
            return []
        if not self.configured():
            raise RuntimeError("OSS is enabled but endpoint/key/bucket config is incomplete")

        import asyncio

        return await asyncio.to_thread(
            self._upload_files_sync,
            file_list,
            author_sec_uid=author_sec_uid,
            author_name=author_name,
            aweme_id=aweme_id,
            title=title,
            publish_date=publish_date,
        )

    def _upload_files_sync(
        self,
        files: List[Path],
        *,
        author_sec_uid: Optional[str],
        author_name: Optional[str],
        aweme_id: str,
        title: str,
        publish_date: str,
    ) -> List[UploadedFile]:
        import oss2

        auth = oss2.Auth(self.access_key_id, self.access_key_secret)
        bucket = oss2.Bucket(
            auth,
            self.endpoint,
            self.bucket_name,
            connect_timeout=self.upload_timeout_seconds,
        )

        uploaded: List[UploadedFile] = []
        for file_path in files:
            object_key = self._object_key(
                file_path,
                author_sec_uid=author_sec_uid,
                author_name=author_name,
                aweme_id=aweme_id,
                title=title,
                publish_date=publish_date,
            )
            headers = {}
            content_type, _ = mimetypes.guess_type(str(file_path))
            if content_type:
                headers["Content-Type"] = content_type
            logger.info(
                "OSS upload start file=%s size=%s key=%s",
                file_path.name,
                file_path.stat().st_size,
                object_key,
            )
            self._put_file_with_retry(
                oss2,
                bucket,
                object_key,
                file_path,
                headers=headers or None,
            )
            uploaded.append(
                UploadedFile(
                    local_path=file_path,
                    object_key=object_key,
                    url=self._build_url(object_key),
                    role=self._role_for_path(file_path),
                )
            )
            logger.info("OSS upload done file=%s key=%s", file_path.name, object_key)
        return uploaded

    def _put_file_with_retry(self, oss2, bucket, object_key: str, file_path: Path, headers):
        size_bytes = file_path.stat().st_size
        multipart_threshold = self.multipart_threshold_mb * 1024 * 1024
        part_size = self.multipart_part_size_mb * 1024 * 1024
        last_error: BaseException | None = None

        for attempt in range(1, self.upload_retries + 1):
            try:
                if size_bytes >= multipart_threshold:
                    return oss2.resumable_upload(
                        bucket,
                        object_key,
                        str(file_path),
                        headers=headers,
                        multipart_threshold=multipart_threshold,
                        part_size=part_size,
                        num_threads=self.multipart_threads,
                    )
                return bucket.put_object_from_file(object_key, str(file_path), headers=headers)
            except Exception as exc:
                last_error = exc
                logger.warning(
                    "OSS upload failed file=%s key=%s attempt=%s/%s error=%s",
                    file_path.name,
                    object_key,
                    attempt,
                    self.upload_retries,
                    exc,
                )
                if attempt >= self.upload_retries:
                    break
                time.sleep(min(2 ** (attempt - 1), 8))

        raise RuntimeError(f"OSS upload failed after {self.upload_retries} attempts: {last_error}")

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
        prefix = self.prefix.strip("/")
        parts = [prefix, channel_part, author_part, work_part, file_path.name]
        return posixpath.join(*(part.strip("/") for part in parts if part))

    def _build_url(self, object_key: str) -> str:
        if self.url_prefix:
            return self.url_prefix.rstrip("/") + "/" + object_key
        endpoint = self.endpoint
        if endpoint.startswith("http://") or endpoint.startswith("https://"):
            base = endpoint
        else:
            base = f"https://{endpoint}"
        scheme, rest = base.split("://", 1)
        return f"{scheme}://{self.bucket_name}.{rest.rstrip('/')}/{object_key}"

    @staticmethod
    def _role_for_path(file_path: Path) -> str:
        suffix = file_path.suffix.lower()
        name = file_path.name.lower()
        if suffix == ".mp4":
            return "video"
        if suffix == ".mp3":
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
