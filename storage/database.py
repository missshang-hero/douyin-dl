from __future__ import annotations

import asyncio
import json
from datetime import datetime
from pathlib import Path
from typing import Any, Dict, List, Optional

import aiofiles


class Database:
    """Project-folder JSON storage.

    The class keeps the old async method names so CLI, REST, and downloader
    code can continue to call ``Database`` without knowing whether records are
    stored remotely or locally. All records are written under
    ``Downloaded/.local_store`` by default.
    """

    def __init__(
        self,
        db_path: str | None = None,
        *,
        config: Optional[Dict[str, Any]] = None,
    ):
        self.config = config or {}
        root = db_path or self.config.get("path") or self.config.get("root") or "./Downloaded"
        self.root = Path(str(root))
        self.store_dir = self.root / ".local_store"
        self._lock = asyncio.Lock()
        self._initialized = False

    async def initialize(self):
        if self._initialized:
            return
        self.store_dir.mkdir(parents=True, exist_ok=True)
        self._initialized = True

    async def close(self):
        self._initialized = False

    async def is_downloaded(self, aweme_id: str) -> bool:
        if not aweme_id:
            return False
        asset = await self._find_by_key("assets.jsonl", "platform_asset_id", str(aweme_id))
        if asset:
            return True
        asset = await self._find_by_key("assets.jsonl", "aweme_id", str(aweme_id))
        return bool(asset)

    async def add_aweme(
        self,
        aweme_data: Dict[str, Any],
        *,
        author_sec_uid: Optional[str] = None,
    ):
        item = dict(aweme_data)
        item["author_sec_uid"] = author_sec_uid or item.get("author_sec_uid")
        await self.add_aweme_batch([item])

    async def add_aweme_batch(self, items: List[Dict[str, Any]]) -> None:
        if not items:
            return
        normalized = [self._asset_record(item) for item in items]
        await self._append_jsonl("assets.jsonl", normalized)

    async def add_asset_source(self, item: Dict[str, Any]) -> None:
        await self.add_asset_source_batch([item])

    async def add_asset_source_batch(self, items: List[Dict[str, Any]]) -> None:
        if not items:
            return
        normalized = [self._asset_record(item) for item in items]
        await self._append_jsonl("assets.jsonl", normalized)

    async def get_latest_aweme_time(self, author_id: str) -> Optional[int]:
        if not author_id:
            return None
        rows = await self._read_jsonl("assets.jsonl")
        latest = 0
        for row in rows:
            if str(row.get("author_id") or row.get("platform_author_id") or "") != str(author_id):
                continue
            timestamp = self._timestamp(row.get("create_time") or row.get("publish_time"))
            latest = max(latest, timestamp or 0)
        return latest or None

    async def add_history(self, history_data: Dict[str, Any]):
        await self._append_jsonl(
            "download_history.jsonl",
            [
                {
                    "recorded_at": self._now(),
                    "platform": history_data.get("platform") or "douyin",
                    "url": history_data.get("url"),
                    "url_type": history_data.get("url_type"),
                    "total_count": int(history_data.get("total_count") or 0),
                    "success_count": int(history_data.get("success_count") or 0),
                    "failed_count": int(history_data.get("failed_count") or 0),
                    "config": self._json_value(history_data.get("config")),
                }
            ],
        )

    async def upsert_transcript_job(self, data: Dict[str, Any]) -> None:
        await self._append_jsonl(
            "transcript_jobs.jsonl",
            [{**data, "updated_at": self._now()}],
        )

    async def list_crawl_accounts(self, *, platform: Optional[str] = None) -> List[Dict[str, Any]]:
        accounts = await self._read_json("crawl_accounts.json", [])
        if platform:
            accounts = [item for item in accounts if item.get("platform") == platform]
        return sorted(accounts, key=lambda item: (item.get("updated_at") or "", item.get("id") or 0), reverse=True)

    async def get_crawl_account(self, account_id: int) -> Optional[Dict[str, Any]]:
        accounts = await self._read_json("crawl_accounts.json", [])
        for account in accounts:
            if int(account.get("id") or 0) == int(account_id):
                return account
        return None

    async def create_crawl_account(self, data: Dict[str, Any]) -> Dict[str, Any]:
        async with self._lock:
            accounts = await self._read_json("crawl_accounts.json", [])
            now = self._now()
            platform = data.get("platform") or "douyin"
            source_type = data.get("source_type") or "user"
            platform_account_id = data.get("platform_account_id") or ""
            for account in accounts:
                same_key = (
                    account.get("platform") == platform
                    and account.get("source_type") == source_type
                    and account.get("platform_account_id") == platform_account_id
                )
                if same_key:
                    account.update(self._crawl_account_record(data, existing=account))
                    account["updated_at"] = now
                    await self._write_json("crawl_accounts.json", accounts)
                    return account

            next_id = max([int(item.get("id") or 0) for item in accounts] or [0]) + 1
            account = self._crawl_account_record(data)
            account.update({"id": next_id, "created_at": now, "updated_at": now})
            accounts.append(account)
            await self._write_json("crawl_accounts.json", accounts)
            return account

    async def update_crawl_account(self, account_id: int, data: Dict[str, Any]) -> Optional[Dict[str, Any]]:
        async with self._lock:
            accounts = await self._read_json("crawl_accounts.json", [])
            for account in accounts:
                if int(account.get("id") or 0) != int(account_id):
                    continue
                account.update(data)
                account["updated_at"] = self._now()
                await self._write_json("crawl_accounts.json", accounts)
                return account
        return None

    async def delete_crawl_account(self, account_id: int) -> bool:
        async with self._lock:
            accounts = await self._read_json("crawl_accounts.json", [])
            kept = [item for item in accounts if int(item.get("id") or 0) != int(account_id)]
            if len(kept) == len(accounts):
                return False
            await self._write_json("crawl_accounts.json", kept)
            return True

    async def create_crawl_run(self, account: Dict[str, Any], *, job_id: str = "") -> Dict[str, Any]:
        async with self._lock:
            runs = await self._read_json("crawl_runs.json", [])
            next_id = max([int(item.get("id") or 0) for item in runs] or [0]) + 1
            run = {
                "id": next_id,
                "crawl_account_id": account["id"],
                "platform": account.get("platform") or "douyin",
                "source_type": account.get("source_type") or "user",
                "source_ref_id": account.get("source_ref_id"),
                "job_id": job_id,
                "started_at": self._now(),
                "finished_at": None,
                "total_count": 0,
                "success_count": 0,
                "failed_count": 0,
                "skipped_count": 0,
                "status": "pending" if job_id else "running",
                "error": None,
            }
            runs.append(run)
            await self._write_json("crawl_runs.json", runs)
            return run

    async def update_crawl_run_job(self, run_id: int, job_id: str) -> None:
        async with self._lock:
            runs = await self._read_json("crawl_runs.json", [])
            for run in runs:
                if int(run.get("id") or 0) == int(run_id):
                    run["job_id"] = job_id
                    run["status"] = "pending"
                    break
            await self._write_json("crawl_runs.json", runs)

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
        async with self._lock:
            runs = await self._read_json("crawl_runs.json", [])
            for run in runs:
                if int(run.get("id") or 0) != int(run_id):
                    continue
                run.update(
                    {
                        "finished_at": self._now(),
                        "total_count": total,
                        "success_count": success,
                        "failed_count": failed,
                        "skipped_count": skipped,
                        "status": status,
                        "error": error,
                    }
                )
                break
            await self._write_json("crawl_runs.json", runs)

    async def list_crawl_runs(
        self,
        *,
        account_id: Optional[int] = None,
        limit: int = 50,
    ) -> List[Dict[str, Any]]:
        runs = await self._read_json("crawl_runs.json", [])
        if account_id:
            runs = [item for item in runs if int(item.get("crawl_account_id") or 0) == int(account_id)]
        runs = sorted(runs, key=lambda item: (item.get("started_at") or "", item.get("id") or 0), reverse=True)
        return runs[: max(1, min(int(limit or 50), 200))]

    async def _append_jsonl(self, name: str, rows: List[Dict[str, Any]]) -> None:
        await self.initialize()
        path = self.store_dir / name
        async with self._lock:
            async with aiofiles.open(path, "a", encoding="utf-8") as handle:
                for row in rows:
                    await handle.write(json.dumps(row, ensure_ascii=False, default=str))
                    await handle.write("\n")

    async def _read_jsonl(self, name: str) -> List[Dict[str, Any]]:
        await self.initialize()
        path = self.store_dir / name
        if not path.exists():
            return []
        rows: List[Dict[str, Any]] = []
        async with aiofiles.open(path, "r", encoding="utf-8") as handle:
            async for line in handle:
                line = line.strip()
                if not line:
                    continue
                try:
                    value = json.loads(line)
                except json.JSONDecodeError:
                    continue
                if isinstance(value, dict):
                    rows.append(value)
        return rows

    async def _find_by_key(self, name: str, key: str, value: str) -> Optional[Dict[str, Any]]:
        rows = await self._read_jsonl(name)
        for row in reversed(rows):
            if str(row.get(key) or "") == value:
                return row
        return None

    async def _read_json(self, name: str, default: Any) -> Any:
        await self.initialize()
        path = self.store_dir / name
        if not path.exists():
            return default
        try:
            async with aiofiles.open(path, "r", encoding="utf-8") as handle:
                return json.loads(await handle.read())
        except (OSError, json.JSONDecodeError):
            return default

    async def _write_json(self, name: str, value: Any) -> None:
        await self.initialize()
        path = self.store_dir / name
        async with aiofiles.open(path, "w", encoding="utf-8") as handle:
            await handle.write(json.dumps(value, ensure_ascii=False, indent=2, default=str))
            await handle.write("\n")

    @staticmethod
    def _now() -> str:
        return datetime.now().isoformat(timespec="seconds")

    @staticmethod
    def _json_value(value: Any) -> Any:
        if isinstance(value, str):
            try:
                return json.loads(value)
            except json.JSONDecodeError:
                return value
        return value

    @staticmethod
    def _timestamp(value: Any) -> Optional[int]:
        if value is None or value == "":
            return None
        if isinstance(value, (int, float)):
            return int(value)
        text = str(value)
        try:
            return int(text)
        except ValueError:
            pass
        try:
            return int(datetime.fromisoformat(text.replace("Z", "+00:00")).timestamp())
        except ValueError:
            return None

    def _asset_record(self, item: Dict[str, Any]) -> Dict[str, Any]:
        platform_asset_id = str(
            item.get("platform_asset_id")
            or item.get("asset_id")
            or item.get("aweme_id")
            or ""
        )
        return {
            "recorded_at": self._now(),
            "platform": item.get("platform") or "douyin",
            "source_id": item.get("source_id") or f"douyin_{platform_asset_id}",
            "platform_asset_id": platform_asset_id,
            "aweme_id": item.get("aweme_id") or platform_asset_id,
            "media_type": item.get("media_type") or item.get("aweme_type") or "video",
            "title": item.get("title") or platform_asset_id or "untitled",
            "author_id": item.get("author_id") or item.get("platform_author_id") or "",
            "author_name": item.get("author_name") or "",
            "author_sec_uid": item.get("author_sec_uid") or item.get("platform_author_sec_id") or "",
            "create_time": item.get("create_time"),
            "publish_time": item.get("publish_time"),
            "file_path": item.get("file_path") or "",
            "metadata": self._json_value(item.get("metadata") or item.get("metadata_json") or {}),
            "local_assets": item.get("local_assets") or {},
            "assets_bucket": "local",
        }

    def _crawl_account_record(
        self,
        data: Dict[str, Any],
        *,
        existing: Optional[Dict[str, Any]] = None,
    ) -> Dict[str, Any]:
        existing = existing or {}
        return {
            "platform": data.get("platform") or existing.get("platform") or "douyin",
            "source_type": data.get("source_type") or existing.get("source_type") or "user",
            "account_name": data.get("account_name") or existing.get("account_name") or "",
            "account_url": data.get("account_url") or existing.get("account_url") or "",
            "platform_account_id": data.get("platform_account_id") or existing.get("platform_account_id") or "",
            "platform_account_sec_id": data.get("platform_account_sec_id") or existing.get("platform_account_sec_id") or "",
            "source_ref_id": data.get("source_ref_id", existing.get("source_ref_id")),
            "enabled": bool(data.get("enabled", existing.get("enabled", False))),
            "save_path": data.get("save_path") or existing.get("save_path") or str(self.root),
            "crawl_limit": int(data.get("crawl_limit", existing.get("crawl_limit", 0)) or 0),
            "include_pinned": bool(data.get("include_pinned", existing.get("include_pinned", True))),
            "use_dynamic_api": bool(data.get("use_dynamic_api", existing.get("use_dynamic_api", False))),
            "latest_cursor": data.get("latest_cursor") or existing.get("latest_cursor") or "",
            "last_crawled_at": data.get("last_crawled_at", existing.get("last_crawled_at")),
            "last_job_id": data.get("last_job_id") or existing.get("last_job_id") or "",
            "last_status": data.get("last_status") or existing.get("last_status") or "idle",
            "last_error": data.get("last_error", existing.get("last_error")),
            "schedule_interval_seconds": data.get(
                "schedule_interval_seconds",
                existing.get("schedule_interval_seconds"),
            ),
            "config_json": data.get("config_json", existing.get("config_json")),
        }
