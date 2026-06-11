from __future__ import annotations

import json
import os
from datetime import datetime
from typing import Any, Dict, List, Optional

import aiomysql


class Database:
    """Async MySQL storage backed by the same database used by bzsj-manager."""

    def __init__(
        self,
        db_path: str | None = None,
        *,
        config: Optional[Dict[str, Any]] = None,
    ):
        self.config = config or {}
        self._pool: Optional[aiomysql.Pool] = None
        self._initialized = False

    async def initialize(self):
        if self._initialized:
            return
        self._pool = await aiomysql.create_pool(
            host=self._cfg("host", "DB_HOST", "127.0.0.1"),
            port=int(self._cfg("port", "DB_PORT", 3306)),
            user=self._cfg("user", "DB_USER", "root"),
            password=self._cfg("password", "DB_PASSWORD", ""),
            db=self._cfg("database", "DB_NAME", ""),
            charset=self._cfg("charset", "DB_CHARSET", "utf8mb4"),
            autocommit=True,
            minsize=1,
            maxsize=int(self._cfg("pool_size", "DB_POOL_SIZE", 5)),
        )
        await self._create_tables()
        self._initialized = True

    def _cfg(self, key: str, env_key: str, default: Any) -> Any:
        if os.getenv(env_key) is not None:
            return os.getenv(env_key)
        value = self.config.get(key)
        return default if value is None or value == "" else value

    async def _create_tables(self):
        await self._execute(
            """
            CREATE TABLE IF NOT EXISTS ai_video_author (
                id BIGINT PRIMARY KEY AUTO_INCREMENT,
                platform VARCHAR(32) NOT NULL DEFAULT 'douyin',
                platform_author_id VARCHAR(128) DEFAULT '',
                platform_author_sec_id VARCHAR(191) NOT NULL,
                nickname VARCHAR(191),
                avatar_url TEXT,
                asset_count INT DEFAULT 0,
                raw_json JSON NULL,
                created_at DATETIME NOT NULL DEFAULT CURRENT_TIMESTAMP,
                updated_at DATETIME NOT NULL DEFAULT CURRENT_TIMESTAMP ON UPDATE CURRENT_TIMESTAMP,
                UNIQUE KEY uk_ai_video_author_platform (platform, platform_author_sec_id),
                KEY idx_ai_video_author_id (platform_author_id),
                KEY idx_ai_video_author_nickname (nickname)
            ) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4
            """
        )
        await self._execute(
            """
            CREATE TABLE IF NOT EXISTS ai_video_asset_source (
              id BIGINT UNSIGNED NOT NULL AUTO_INCREMENT,
              source_id VARCHAR(64) NOT NULL,
              title VARCHAR(255) NOT NULL,
              media_type ENUM('video','image') NOT NULL DEFAULT 'video',
              assets_bucket VARCHAR(128) NOT NULL,
              source_object_key VARCHAR(1024) NOT NULL,
              tmp_bucket VARCHAR(128) DEFAULT '',
              tmp_object_key VARCHAR(1024) DEFAULT '',
              preview_bucket VARCHAR(128) DEFAULT '',
              contact_sheet_object_key VARCHAR(1024) DEFAULT '',
              content_type VARCHAR(128) DEFAULT '',
              file_size BIGINT DEFAULT 0,
              sha256 VARCHAR(64) DEFAULT '',
              width INT DEFAULT NULL,
              height INT DEFAULT NULL,
              fps DECIMAL(8,3) DEFAULT NULL,
              duration_seconds DECIMAL(10,3) DEFAULT NULL,
              bitrate_kbps INT DEFAULT NULL,
              has_audio TINYINT(1) NOT NULL DEFAULT 0,
              audio_mean_volume_db VARCHAR(32) DEFAULT '',
              audio_max_volume_db VARCHAR(32) DEFAULT '',
              has_watermark TINYINT(1) NOT NULL DEFAULT 0,
              has_original_subtitle TINYINT(1) NOT NULL DEFAULT 0,
              authorization_status ENUM('download_ok','purchased','self_owned','needs_user_license_followup','needs_review','reference_only','blocked') NOT NULL DEFAULT 'download_ok',
              industry_tags VARCHAR(512) DEFAULT '',
              entity_tags VARCHAR(512) DEFAULT '',
              scene_tags VARCHAR(512) DEFAULT '',
              semantic_caption TEXT,
              review_status VARCHAR(64) NOT NULL DEFAULT 'ai_labeled_need_human_review',
              platform VARCHAR(32) NOT NULL DEFAULT 'douyin',
              platform_asset_id VARCHAR(128) NOT NULL,
              platform_author_id VARCHAR(128) DEFAULT '',
              platform_author_sec_id VARCHAR(191) DEFAULT '',
              publish_time DATETIME NULL,
              created_at DATETIME NOT NULL DEFAULT CURRENT_TIMESTAMP,
              updated_at DATETIME NOT NULL DEFAULT CURRENT_TIMESTAMP ON UPDATE CURRENT_TIMESTAMP,
              PRIMARY KEY (id),
              UNIQUE KEY uk_source_id (source_id),
              UNIQUE KEY uk_platform_asset (platform, platform_asset_id),
              KEY idx_source_auth (authorization_status),
              KEY idx_source_tags (industry_tags(80), scene_tags(80)),
              KEY idx_ai_video_source_author (platform, platform_author_sec_id),
              KEY idx_ai_video_source_publish_time (publish_time)
            ) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci
            """
        )
        await self._execute(
            """
            CREATE TABLE IF NOT EXISTS ai_video_download_history (
                id BIGINT PRIMARY KEY AUTO_INCREMENT,
                platform VARCHAR(32) NOT NULL DEFAULT 'douyin',
                url TEXT NOT NULL,
                url_type VARCHAR(32) NOT NULL,
                total_count INT DEFAULT 0,
                success_count INT DEFAULT 0,
                failed_count INT DEFAULT 0,
                config_json JSON NULL,
                created_at DATETIME NOT NULL DEFAULT CURRENT_TIMESTAMP
            ) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4
            """
        )
        await self._execute(
            """
            CREATE TABLE IF NOT EXISTS ai_video_crawl_account (
                id BIGINT PRIMARY KEY AUTO_INCREMENT,
                platform VARCHAR(32) NOT NULL DEFAULT 'douyin',
                source_type VARCHAR(32) NOT NULL DEFAULT 'user',
                account_name VARCHAR(191) DEFAULT '',
                account_url TEXT,
                platform_account_id VARCHAR(128) DEFAULT '',
                platform_account_sec_id VARCHAR(191) DEFAULT '',
                source_ref_id BIGINT NULL,
                enabled TINYINT(1) NOT NULL DEFAULT 0,
                save_path VARCHAR(1024) NOT NULL DEFAULT '',
                crawl_limit INT NOT NULL DEFAULT 0,
                include_pinned TINYINT(1) NOT NULL DEFAULT 1,
                use_dynamic_api TINYINT(1) NOT NULL DEFAULT 0,
                latest_cursor VARCHAR(191) DEFAULT '',
                last_crawled_at DATETIME NULL,
                last_job_id VARCHAR(64) DEFAULT '',
                last_status VARCHAR(32) NOT NULL DEFAULT 'idle',
                last_error TEXT,
                schedule_interval_seconds INT DEFAULT NULL,
                config_json JSON NULL,
                created_at DATETIME NOT NULL DEFAULT CURRENT_TIMESTAMP,
                updated_at DATETIME NOT NULL DEFAULT CURRENT_TIMESTAMP ON UPDATE CURRENT_TIMESTAMP,
                UNIQUE KEY uk_ai_video_crawl_account_platform (platform, source_type, platform_account_id),
                KEY idx_ai_video_crawl_account_platform (platform, enabled),
                KEY idx_ai_video_crawl_account_status (last_status),
                KEY idx_ai_video_crawl_account_ref (source_ref_id)
            ) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4
            """
        )
        await self._execute(
            """
            CREATE TABLE IF NOT EXISTS ai_video_crawl_run (
                id BIGINT PRIMARY KEY AUTO_INCREMENT,
                crawl_account_id BIGINT NOT NULL,
                platform VARCHAR(32) NOT NULL DEFAULT 'douyin',
                source_type VARCHAR(32) NOT NULL DEFAULT 'user',
                source_ref_id BIGINT NULL,
                job_id VARCHAR(64) DEFAULT '',
                started_at DATETIME NOT NULL DEFAULT CURRENT_TIMESTAMP,
                finished_at DATETIME NULL,
                total_count INT DEFAULT 0,
                success_count INT DEFAULT 0,
                failed_count INT DEFAULT 0,
                skipped_count INT DEFAULT 0,
                status VARCHAR(32) NOT NULL DEFAULT 'running',
                error TEXT,
                created_at DATETIME NOT NULL DEFAULT CURRENT_TIMESTAMP,
                KEY idx_ai_video_crawl_run_account (crawl_account_id, started_at),
                KEY idx_ai_video_crawl_run_job (job_id),
                KEY idx_ai_video_crawl_run_status (status)
            ) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4
            """
        )
        await self._migrate_tables()

    async def _migrate_tables(self) -> None:
        await self._add_column_if_missing(
            "ai_video_asset_source", "platform", "platform VARCHAR(32) NOT NULL DEFAULT 'douyin'"
        )
        await self._add_column_if_missing(
            "ai_video_asset_source", "platform_asset_id", "platform_asset_id VARCHAR(128) NOT NULL DEFAULT ''"
        )
        await self._add_column_if_missing(
            "ai_video_asset_source", "platform_author_id", "platform_author_id VARCHAR(128) DEFAULT ''"
        )
        await self._add_column_if_missing(
            "ai_video_asset_source", "platform_author_sec_id", "platform_author_sec_id VARCHAR(191) DEFAULT ''"
        )
        await self._add_column_if_missing(
            "ai_video_asset_source", "publish_time", "publish_time DATETIME NULL"
        )
        await self._add_column_if_missing(
            "ai_video_download_history", "platform", "platform VARCHAR(32) NOT NULL DEFAULT 'douyin'"
        )
        await self._add_column_if_missing(
            "ai_video_download_history", "failed_count", "failed_count INT DEFAULT 0"
        )
        await self._execute(
            """
            UPDATE ai_video_asset_source
            SET platform_asset_id = source_id
            WHERE platform_asset_id IS NULL OR platform_asset_id = ''
            """
        )
        await self._add_unique_index_if_missing(
            "ai_video_asset_source",
            "uk_platform_asset",
            "UNIQUE KEY uk_platform_asset (platform, platform_asset_id)",
        )

    async def _add_column_if_missing(self, table: str, column: str, definition: str) -> None:
        result = await self._fetchone(
            """
            SELECT COUNT(*)
            FROM information_schema.COLUMNS
            WHERE TABLE_SCHEMA = DATABASE()
              AND TABLE_NAME = %s
              AND COLUMN_NAME = %s
            """,
            (table, column),
        )
        if result and int(result[0] or 0) > 0:
            return
        await self._execute(f"ALTER TABLE {table} ADD COLUMN {definition}")

    async def _add_unique_index_if_missing(self, table: str, index: str, definition: str) -> None:
        result = await self._fetchone(
            """
            SELECT COUNT(*)
            FROM information_schema.STATISTICS
            WHERE TABLE_SCHEMA = DATABASE()
              AND TABLE_NAME = %s
              AND INDEX_NAME = %s
            """,
            (table, index),
        )
        if result and int(result[0] or 0) > 0:
            return
        await self._execute(f"ALTER TABLE {table} ADD {definition}")

    async def _execute(self, sql: str, params: tuple = ()) -> None:
        if self._pool is None:
            raise RuntimeError("Database is not initialized")
        async with self._pool.acquire() as conn:
            async with conn.cursor() as cursor:
                await cursor.execute(sql, params)

    async def _fetchone(self, sql: str, params: tuple = ()) -> Optional[tuple]:
        if self._pool is None:
            raise RuntimeError("Database is not initialized")
        async with self._pool.acquire() as conn:
            async with conn.cursor() as cursor:
                await cursor.execute(sql, params)
                return await cursor.fetchone()

    async def _fetchall_dict(self, sql: str, params: tuple = ()) -> List[Dict[str, Any]]:
        if self._pool is None:
            raise RuntimeError("Database is not initialized")
        async with self._pool.acquire() as conn:
            async with conn.cursor(aiomysql.DictCursor) as cursor:
                await cursor.execute(sql, params)
                rows = await cursor.fetchall()
                return [self._normalize_json_columns(dict(row)) for row in rows]

    async def _fetchone_dict(self, sql: str, params: tuple = ()) -> Optional[Dict[str, Any]]:
        rows = await self._fetchall_dict(sql, params)
        return rows[0] if rows else None

    @staticmethod
    def _normalize_json_columns(row: Dict[str, Any]) -> Dict[str, Any]:
        value = row.get("config_json")
        if isinstance(value, str) and value:
            try:
                row["config_json"] = json.loads(value)
            except json.JSONDecodeError:
                row["config_json"] = None
        return row

    async def is_downloaded(self, aweme_id: str) -> bool:
        result = await self._fetchone(
            """
            SELECT id
            FROM ai_video_asset_source
            WHERE platform = %s AND platform_asset_id = %s
            LIMIT 1
            """,
            ("douyin", aweme_id),
        )
        return result is not None

    async def add_aweme(
        self,
        aweme_data: Dict[str, Any],
        *,
        author_sec_uid: Optional[str] = None,
    ):
        await self.add_aweme_batch([{**aweme_data, "author_sec_uid": author_sec_uid or aweme_data.get("author_sec_uid")}])

    async def add_aweme_batch(self, items: List[Dict[str, Any]]) -> None:
        if not items:
            return
        if self._pool is None:
            raise RuntimeError("Database is not initialized")
        rows = [self._source_row_from_aweme(item) for item in items]
        author_rows = [
            row for row in (self._author_row_from_aweme(item) for item in items) if row
        ]
        await self._insert_asset_sources(rows, author_rows)

    async def add_asset_source(self, item: Dict[str, Any]) -> None:
        await self.add_asset_source_batch([item])

    async def add_asset_source_batch(self, items: List[Dict[str, Any]]) -> None:
        if not items:
            return
        if self._pool is None:
            raise RuntimeError("Database is not initialized")
        rows = [self._source_row_from_asset(item) for item in items]
        author_rows = [
            row for row in (self._author_row_from_asset(item) for item in items) if row
        ]
        await self._insert_asset_sources(rows, author_rows)

    async def _insert_asset_sources(self, rows: List[tuple], author_rows: List[tuple]) -> None:
        if not rows:
            return
        async with self._pool.acquire() as conn:
            async with conn.cursor() as cursor:
                if author_rows:
                    await cursor.executemany(
                        """
                        INSERT INTO ai_video_author
                        (platform, platform_author_sec_id, platform_author_id, nickname, avatar_url, asset_count, raw_json)
                        VALUES (%s, %s, %s, %s, %s, %s, %s)
                        ON DUPLICATE KEY UPDATE
                            platform_author_id = VALUES(platform_author_id),
                            nickname = VALUES(nickname),
                            avatar_url = VALUES(avatar_url),
                            asset_count = GREATEST(asset_count, VALUES(asset_count)),
                            raw_json = VALUES(raw_json)
                        """,
                        author_rows,
                    )
                await cursor.executemany(
                    """
                    INSERT INTO ai_video_asset_source (
                        source_id, title, media_type, assets_bucket, source_object_key,
                        content_type, file_size, sha256, authorization_status,
                        platform, platform_asset_id, platform_author_id,
                        platform_author_sec_id, publish_time, semantic_caption,
                        review_status
                    ) VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s)
                    ON DUPLICATE KEY UPDATE
                        title = VALUES(title),
                        media_type = VALUES(media_type),
                        assets_bucket = VALUES(assets_bucket),
                        source_object_key = VALUES(source_object_key),
                        content_type = VALUES(content_type),
                        file_size = VALUES(file_size),
                        sha256 = VALUES(sha256),
                        authorization_status = VALUES(authorization_status),
                        platform_author_id = VALUES(platform_author_id),
                        platform_author_sec_id = VALUES(platform_author_sec_id),
                        publish_time = VALUES(publish_time),
                        semantic_caption = VALUES(semantic_caption),
                        review_status = VALUES(review_status)
                    """,
                    rows,
                )

    def _source_row_from_asset(self, item: Dict[str, Any]) -> tuple:
        platform = str(item.get("platform") or "douyin")
        platform_asset_id = str(
            item.get("platform_asset_id")
            or item.get("asset_id")
            or item.get("aweme_id")
            or ""
        )
        source_id = str(item.get("source_id") or f"{platform}_{platform_asset_id}")
        media_type = str(item.get("media_type") or "video").lower()
        if media_type not in {"video", "image"}:
            media_type = "video"
        oss_assets = item.get("oss_assets") or {}
        primary_asset = self._primary_oss_asset(oss_assets, media_type)
        title = str(item.get("title") or platform_asset_id or "untitled")
        return (
            source_id[:64],
            title[:255],
            media_type,
            item.get("assets_bucket") or self._assets_bucket(),
            primary_asset.get("object_key") or item.get("source_object_key") or "",
            primary_asset.get("content_type") or item.get("content_type") or "",
            int(primary_asset.get("file_size") or item.get("file_size") or 0),
            primary_asset.get("sha256") or item.get("sha256") or "",
            item.get("authorization_status") or "download_ok",
            platform,
            platform_asset_id,
            item.get("platform_author_id") or item.get("author_id") or "",
            item.get("platform_author_sec_id") or item.get("author_sec_uid") or "",
            self._parse_publish_time(item.get("publish_time") or item.get("create_time")),
            item.get("semantic_caption") or title,
            item.get("review_status") or "ai_labeled_need_human_review",
        )

    def _source_row_from_aweme(self, item: Dict[str, Any]) -> tuple:
        metadata = item.get("metadata") or "{}"
        meta_obj = self._metadata_object(metadata)
        oss_assets = item.get("oss_assets") or {}
        primary_asset = self._primary_oss_asset(oss_assets, str(item.get("aweme_type") or "video"))
        create_time = item.get("create_time")
        publish_time = None
        if create_time:
            publish_time = datetime.fromtimestamp(int(create_time))
        title = str(item.get("title") or item.get("aweme_id") or "untitled")
        media_type = "image" if str(item.get("aweme_type") or "").lower() == "gallery" else "video"
        return (
            f"douyin_{item.get('aweme_id') or ''}",
            title[:255],
            media_type,
            self._assets_bucket(),
            primary_asset.get("object_key") or "",
            primary_asset.get("content_type") or "",
            int(primary_asset.get("file_size") or 0),
            primary_asset.get("sha256") or "",
            "download_ok",
            "douyin",
            str(item.get("aweme_id") or ""),
            item.get("author_id") or "",
            item.get("author_sec_uid") or "",
            publish_time,
            title,
            "ai_labeled_need_human_review",
        )

    def _author_row_from_aweme(self, item: Dict[str, Any]) -> Optional[tuple]:
        meta_obj = self._metadata_object(item.get("metadata") or {})
        author = meta_obj.get("author")
        if not isinstance(author, dict):
            author = {}
        sec_uid = item.get("author_sec_uid") or author.get("sec_uid")
        if not sec_uid:
            return None

        avatar_url = None
        avatar = author.get("avatar_thumb") or author.get("avatar_medium") or author.get("avatar_larger")
        if isinstance(avatar, dict):
            urls = avatar.get("url_list")
            if isinstance(urls, list) and urls:
                avatar_url = urls[0]

        return (
            "douyin",
            sec_uid,
            item.get("author_id") or author.get("uid"),
            item.get("author_name") or author.get("nickname"),
            avatar_url,
            int(author.get("aweme_count") or 0),
            json.dumps(author, ensure_ascii=False),
        )

    def _author_row_from_asset(self, item: Dict[str, Any]) -> Optional[tuple]:
        platform = str(item.get("platform") or "douyin")
        metadata = self._metadata_object(item.get("metadata") or {})
        author = metadata.get("author")
        if not isinstance(author, dict):
            author = item.get("author") if isinstance(item.get("author"), dict) else {}
        sec_id = (
            item.get("platform_author_sec_id")
            or item.get("author_sec_uid")
            or item.get("platform_author_id")
            or item.get("author_id")
        )
        if not sec_id:
            return None
        avatar_url = item.get("author_avatar_url") or author.get("avatar_url") or author.get("face")
        return (
            platform,
            str(sec_id),
            item.get("platform_author_id") or item.get("author_id") or "",
            item.get("author_name") or item.get("nickname") or author.get("name") or author.get("nickname"),
            avatar_url,
            int(item.get("asset_count") or author.get("asset_count") or author.get("aweme_count") or 0),
            json.dumps(author, ensure_ascii=False),
        )

    @staticmethod
    def _parse_publish_time(value: Any) -> Optional[datetime]:
        if value is None or value == "":
            return None
        if isinstance(value, datetime):
            return value
        if isinstance(value, (int, float)):
            return datetime.fromtimestamp(int(value))
        text = str(value).strip()
        if not text:
            return None
        if text.isdigit():
            return datetime.fromtimestamp(int(text))
        normalized = text.replace("Z", "+00:00")
        try:
            return datetime.fromisoformat(normalized).replace(tzinfo=None)
        except ValueError:
            pass
        for fmt in ("%Y-%m-%d %H:%M:%S", "%Y-%m-%d"):
            try:
                return datetime.strptime(text, fmt)
            except ValueError:
                continue
        return None

    @staticmethod
    def _metadata_object(metadata: Any) -> Dict[str, Any]:
        try:
            meta_obj = json.loads(metadata) if isinstance(metadata, str) else metadata
        except Exception:
            meta_obj = {}
        return meta_obj if isinstance(meta_obj, dict) else {}

    @staticmethod
    def _oss_url(oss_assets: Dict[str, Any], role: str) -> Optional[str]:
        entry = oss_assets.get(role)
        if isinstance(entry, dict):
            return entry.get("url")
        return None

    @staticmethod
    def _assets_bucket() -> str:
        return os.getenv("OSS_BUCKET_NAME") or "s-aigc-video-assets"

    @staticmethod
    def _primary_oss_asset(oss_assets: Dict[str, Any], aweme_type: str) -> Dict[str, Any]:
        role_order = ["image", "cover", "video"] if aweme_type == "gallery" else ["video", "image", "cover"]
        for role in role_order:
            entry = oss_assets.get(role)
            if isinstance(entry, dict):
                return entry
        files = oss_assets.get("files")
        if isinstance(files, list):
            for entry in files:
                if isinstance(entry, dict):
                    return entry
        return {}

    def _discover_files(self, local_dir: Optional[str], aweme_id: str) -> Dict[str, Optional[str]]:
        from pathlib import Path

        result: Dict[str, Optional[str]] = {
            "video": None,
            "cover": None,
            "music": None,
            "metadata": None,
        }
        if not local_dir:
            return result
        path = Path(local_dir)
        if not path.exists():
            return result
        for child in path.iterdir():
            suffix = child.suffix.lower()
            name = child.name.lower()
            if suffix == ".mp4":
                result["video"] = str(child)
            elif suffix in {".jpg", ".jpeg", ".png", ".webp"} and result["cover"] is None:
                result["cover"] = str(child)
            elif suffix == ".mp3":
                result["music"] = str(child)
            elif suffix == ".json" and (aweme_id in child.name or "data" in name):
                result["metadata"] = str(child)
        return result

    async def get_latest_aweme_time(self, author_id: str) -> Optional[int]:
        result = await self._fetchone(
            """
            SELECT UNIX_TIMESTAMP(MAX(publish_time))
            FROM ai_video_asset_source
            WHERE platform = %s AND platform_author_id = %s
            """,
            ("douyin", author_id),
        )
        return int(result[0]) if result and result[0] else None

    async def add_history(self, history_data: Dict[str, Any]):
        await self._execute(
            """
            INSERT INTO ai_video_download_history
            (platform, url, url_type, total_count, success_count, failed_count, config_json)
            VALUES (%s, %s, %s, %s, %s, %s, %s)
            """,
            (
                history_data.get("platform") or "douyin",
                history_data.get("url"),
                history_data.get("url_type"),
                history_data.get("total_count"),
                history_data.get("success_count"),
                history_data.get("failed_count") or 0,
                history_data.get("config"),
            ),
        )

    async def list_crawl_accounts(self, *, platform: Optional[str] = None) -> List[Dict[str, Any]]:
        sql = "SELECT * FROM ai_video_crawl_account"
        params: tuple = ()
        if platform:
            sql += " WHERE platform = %s"
            params = (platform,)
        sql += " ORDER BY updated_at DESC, id DESC"
        return await self._fetchall_dict(sql, params)

    async def get_crawl_account(self, account_id: int) -> Optional[Dict[str, Any]]:
        return await self._fetchone_dict(
            "SELECT * FROM ai_video_crawl_account WHERE id = %s",
            (account_id,),
        )

    async def create_crawl_account(self, data: Dict[str, Any]) -> Dict[str, Any]:
        config_json = data.get("config_json")
        if isinstance(config_json, (dict, list)):
            config_json = json.dumps(config_json, ensure_ascii=False)
        await self._execute(
            """
            INSERT INTO ai_video_crawl_account (
                platform, source_type, account_name, account_url,
                platform_account_id, platform_account_sec_id, source_ref_id,
                enabled, save_path, crawl_limit, include_pinned, use_dynamic_api,
                latest_cursor, last_status, schedule_interval_seconds, config_json
            ) VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s)
            ON DUPLICATE KEY UPDATE
                account_name = VALUES(account_name),
                account_url = VALUES(account_url),
                platform_account_sec_id = VALUES(platform_account_sec_id),
                source_ref_id = VALUES(source_ref_id),
                enabled = VALUES(enabled),
                save_path = VALUES(save_path),
                crawl_limit = VALUES(crawl_limit),
                include_pinned = VALUES(include_pinned),
                use_dynamic_api = VALUES(use_dynamic_api),
                latest_cursor = VALUES(latest_cursor),
                last_status = VALUES(last_status),
                schedule_interval_seconds = VALUES(schedule_interval_seconds),
                config_json = VALUES(config_json)
            """,
            (
                data.get("platform") or "douyin",
                data.get("source_type") or "user",
                data.get("account_name") or "",
                data.get("account_url") or "",
                data.get("platform_account_id") or "",
                data.get("platform_account_sec_id") or "",
                data.get("source_ref_id"),
                int(bool(data.get("enabled"))),
                data.get("save_path") or "",
                int(data.get("crawl_limit") or 0),
                int(data.get("include_pinned", True)),
                int(bool(data.get("use_dynamic_api"))),
                data.get("latest_cursor") or "",
                data.get("last_status") or "idle",
                data.get("schedule_interval_seconds"),
                config_json,
            ),
        )
        return await self._fetchone_dict(
            """
            SELECT * FROM ai_video_crawl_account
            WHERE platform = %s AND source_type = %s AND platform_account_id = %s
            """,
            (
                data.get("platform") or "douyin",
                data.get("source_type") or "user",
                data.get("platform_account_id") or "",
            ),
        ) or {}

    async def update_crawl_account(self, account_id: int, data: Dict[str, Any]) -> Optional[Dict[str, Any]]:
        allowed = {
            "source_type",
            "account_name",
            "account_url",
            "platform_account_id",
            "platform_account_sec_id",
            "source_ref_id",
            "enabled",
            "save_path",
            "crawl_limit",
            "include_pinned",
            "use_dynamic_api",
            "latest_cursor",
            "last_crawled_at",
            "last_job_id",
            "last_status",
            "last_error",
            "schedule_interval_seconds",
            "config_json",
        }
        assignments = []
        params: List[Any] = []
        for key in allowed:
            if key not in data:
                continue
            value = data[key]
            if key == "config_json" and isinstance(value, (dict, list)):
                value = json.dumps(value, ensure_ascii=False)
            if key in {"enabled", "include_pinned", "use_dynamic_api"}:
                value = int(bool(value))
            assignments.append(f"{key} = %s")
            params.append(value)
        if not assignments:
            return await self.get_crawl_account(account_id)
        params.append(account_id)
        await self._execute(
            f"UPDATE ai_video_crawl_account SET {', '.join(assignments)} WHERE id = %s",
            tuple(params),
        )
        return await self.get_crawl_account(account_id)

    async def delete_crawl_account(self, account_id: int) -> bool:
        if self._pool is None:
            raise RuntimeError("Database is not initialized")
        async with self._pool.acquire() as conn:
            async with conn.cursor() as cursor:
                await cursor.execute("DELETE FROM ai_video_crawl_account WHERE id = %s", (account_id,))
                return cursor.rowcount > 0

    async def create_crawl_run(self, account: Dict[str, Any], *, job_id: str = "") -> Dict[str, Any]:
        await self._execute(
            """
            INSERT INTO ai_video_crawl_run
            (crawl_account_id, platform, source_type, source_ref_id, job_id, status)
            VALUES (%s, %s, %s, %s, %s, %s)
            """,
            (
                account["id"],
                account.get("platform") or "douyin",
                account.get("source_type") or "user",
                account.get("source_ref_id"),
                job_id,
                "pending" if job_id else "running",
            ),
        )
        return await self._fetchone_dict(
            "SELECT * FROM ai_video_crawl_run WHERE crawl_account_id = %s ORDER BY id DESC LIMIT 1",
            (account["id"],),
        ) or {}

    async def update_crawl_run_job(self, run_id: int, job_id: str) -> None:
        await self._execute(
            "UPDATE ai_video_crawl_run SET job_id = %s, status = %s WHERE id = %s",
            (job_id, "pending", run_id),
        )

    async def finish_crawl_run(
        self,
        run_id: int,
        *,
        status: str,
        total: int = 0,
        success: int = 0,
        failed: int = 0,
        skipped: int = 0,
        error: Optional[str] = None,
    ) -> None:
        await self._execute(
            """
            UPDATE ai_video_crawl_run
            SET finished_at = CURRENT_TIMESTAMP,
                total_count = %s,
                success_count = %s,
                failed_count = %s,
                skipped_count = %s,
                status = %s,
                error = %s
            WHERE id = %s
            """,
            (total, success, failed, skipped, status, error, run_id),
        )

    async def list_crawl_runs(
        self,
        *,
        account_id: Optional[int] = None,
        limit: int = 50,
    ) -> List[Dict[str, Any]]:
        sql = "SELECT * FROM ai_video_crawl_run"
        params: List[Any] = []
        if account_id:
            sql += " WHERE crawl_account_id = %s"
            params.append(account_id)
        sql += " ORDER BY started_at DESC, id DESC LIMIT %s"
        params.append(max(1, min(int(limit or 50), 200)))
        return await self._fetchall_dict(sql, tuple(params))

    async def close(self):
        if self._pool is not None:
            self._pool.close()
            await self._pool.wait_closed()
            self._pool = None
            self._initialized = False
