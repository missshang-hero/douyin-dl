"""FastAPI REST 服务入口。

HTTP 层薄封装：
- 接收 URL，创建 job，返回 job_id
- 实际下载委托给 cli.main.download_url 的简化复用

fastapi/uvicorn 是**可选**依赖。若未安装，导入本模块会 ImportError。
"""

from __future__ import annotations

import os
import re
import logging
import hashlib
import mimetypes
from copy import deepcopy
from contextlib import asynccontextmanager
from datetime import datetime
from pathlib import Path
from typing import Any, Dict, List, Optional

from fastapi import FastAPI, Header, HTTPException
from fastapi.responses import RedirectResponse
from pydantic import BaseModel

from auth import CookieManager
from config import ConfigLoader
from control import QueueManager, RateLimiter, RetryHandler
from core import DouyinAPIClient, DownloaderFactory, URLParser
from server.jobs import JobManager
from storage import Database, FileManager, LocalAssetStorage
from utils.logger import set_console_log_level, setup_logger
from utils.validators import is_short_url, normalize_short_url

logger = setup_logger("REST", console_level=logging.INFO)


class DownloadRequest(BaseModel):
    url: str


class AwemeListRequest(BaseModel):
    url: str
    limit: int = 0
    include_pinned: bool = True


class CrawlAccountRequest(BaseModel):
    platform: str = "douyin"
    source_type: str = "user"
    account_name: Optional[str] = None
    account_url: str
    platform_account_id: Optional[str] = None
    platform_account_sec_id: Optional[str] = None
    enabled: bool = False
    save_path: Optional[str] = None
    crawl_limit: int = 0
    include_pinned: bool = True
    use_dynamic_api: bool = False
    latest_cursor: Optional[str] = None
    schedule_interval_seconds: Optional[int] = None
    config_json: Optional[Dict[str, Any]] = None


class CrawlAccountPatchRequest(BaseModel):
    source_type: Optional[str] = None
    account_name: Optional[str] = None
    account_url: Optional[str] = None
    platform_account_id: Optional[str] = None
    platform_account_sec_id: Optional[str] = None
    enabled: Optional[bool] = None
    save_path: Optional[str] = None
    crawl_limit: Optional[int] = None
    include_pinned: Optional[bool] = None
    use_dynamic_api: Optional[bool] = None
    latest_cursor: Optional[str] = None
    schedule_interval_seconds: Optional[int] = None
    config_json: Optional[Dict[str, Any]] = None


class AssetImportFile(BaseModel):
    local_path: str
    role: Optional[str] = None


class LocalAssetImportRequest(BaseModel):
    platform: str = "bilibili"
    platform_asset_id: str
    title: str
    media_type: str = "video"
    platform_author_id: Optional[str] = None
    platform_author_sec_id: Optional[str] = None
    author_name: Optional[str] = None
    author_avatar_url: Optional[str] = None
    publish_time: Optional[str] = None
    source_url: Optional[str] = None
    channel: Optional[str] = None
    cleanup_local: Optional[bool] = None
    metadata: Optional[Dict[str, Any]] = None
    files: List[AssetImportFile]


class JobResponse(BaseModel):
    job_id: str
    status: str
    url: str


class CookieUpdateRequest(BaseModel):
    cookies: Dict[str, str]


def _extract_first_url(text: str) -> str:
    match = re.search(r"https?://[^\s]+", text or "")
    if match:
        return match.group(0).rstrip("，。,.!！)")
    return (text or "").strip()


def _format_time(value: Any) -> Optional[str]:
    try:
        timestamp = int(value or 0)
    except (TypeError, ValueError):
        return None
    if timestamp <= 0:
        return None
    return datetime.fromtimestamp(timestamp).strftime("%Y-%m-%d %H:%M:%S")


def _text_from_aweme(item: Dict[str, Any]) -> str:
    text = item.get("desc") or item.get("title") or ""
    if text:
        return str(text).strip()
    share_info = item.get("share_info")
    if isinstance(share_info, dict):
        return str(share_info.get("share_title") or "").strip()
    return ""


def _stats_from_aweme(item: Dict[str, Any]) -> Dict[str, Any]:
    statistics = item.get("statistics")
    if not isinstance(statistics, dict):
        statistics = {}
    return {
        "digg_count": statistics.get("digg_count"),
        "comment_count": statistics.get("comment_count"),
        "collect_count": statistics.get("collect_count"),
        "share_count": statistics.get("share_count"),
        "play_count": statistics.get("play_count"),
    }


def _media_type_from_aweme(item: Dict[str, Any]) -> str:
    images = item.get("images")
    if isinstance(images, list) and images:
        return "gallery"
    return "video"


def _summary_from_aweme(item: Dict[str, Any]) -> Dict[str, Any]:
    aweme_id = str(item.get("aweme_id") or "")
    author = item.get("author")
    if not isinstance(author, dict):
        author = {}
    return {
        "aweme_id": aweme_id,
        "title": _text_from_aweme(item),
        "publish_time": _format_time(item.get("create_time")),
        "create_time": item.get("create_time"),
        "is_top": bool(item.get("is_top")),
        "media_type": _media_type_from_aweme(item),
        "share_url": f"https://www.douyin.com/video/{aweme_id}" if aweme_id else None,
        "author": {
            "uid": author.get("uid"),
            "sec_uid": author.get("sec_uid"),
            "nickname": author.get("nickname"),
        },
        "stats": _stats_from_aweme(item),
    }


class _ServerDeps:
    """跨请求复用的重量级依赖。

    REST 服务在进程生命周期内只需要一份 FileManager / RateLimiter / RetryHandler /
    QueueManager / CookieManager；每个请求重新构造既浪费又会触发文件系统 mkdir。
    DouyinAPIClient 由于持有 aiohttp.ClientSession，依旧按请求创建，避免跨请求泄漏
    连接状态或触发 "Session is closed" 错误。
    """

    def __init__(self, config: ConfigLoader):
        self.config = config
        # Resolve the cookie file path relative to the config file's directory
        # so the sidecar can find it regardless of its working directory (which
        # on macOS is often '/' when launched by Electron).
        if config.config_path:
            from pathlib import Path

            cookie_file = str(Path(config.config_path).resolve().parent / ".cookies.json")
        else:
            cookie_file = ".cookies.json"
        self.cookie_manager = CookieManager(cookie_file=cookie_file)
        # Load cookies from the config (env var / YAML cookie key) first, then
        # fall back to whatever is already on disk in the cookie file. This
        # ensures that cookies saved by a previous session are picked up on
        # restart even when the config doesn't embed them inline.
        initial_cookies = config.get_cookies()
        if initial_cookies:
            self.cookie_manager.set_cookies(initial_cookies)
        else:
            # Trigger a load from disk so get_cookies() returns the persisted
            # session without requiring a fresh login on every app restart.
            self.cookie_manager.get_cookies()
        self.file_manager = FileManager(config.get("path"))
        self.rate_limiter = RateLimiter(max_per_second=float(config.get("rate_limit", 2) or 2))
        self.retry_handler = RetryHandler(max_retries=int(config.get("retry_times", 3) or 3))
        self.queue_manager = QueueManager(max_workers=int(config.get("thread", 5) or 5))
        storage_cfg = config.get("storage") or config.get("oss") or {}
        self.storage_config = storage_cfg if isinstance(storage_cfg, dict) else {}
        self.storage_config.setdefault("root", config.get("path") or "./Downloaded/")
        self.local_storage = LocalAssetStorage(self.storage_config)
        self.database: Database | None = None

    async def initialize(self) -> None:
        database_cfg = self.config.get("database") or {}
        enabled = True
        if isinstance(database_cfg, bool):
            enabled = database_cfg
            database_cfg = {}
        elif isinstance(database_cfg, dict):
            enabled = bool(database_cfg.get("enabled", True))
        if enabled:
            db_config = database_cfg if isinstance(database_cfg, dict) else {}
            self.database = Database(config={**db_config, "path": self.config.get("path")})
            await self.database.initialize()

    async def close(self) -> None:
        if self.database is not None:
            await self.database.close()

    def update_cookies(self, cookies: Dict[str, str]) -> None:
        self.cookie_manager.set_cookies(cookies)


async def _execute_download(
    url: str,
    deps: "_ServerDeps",
    *,
    config_overrides: Optional[Dict[str, Any]] = None,
) -> Dict[str, int]:
    """简化版 download_url：只负责执行并返回成功/失败计数。

    有意不复用 cli.main.download_url —— 后者绑定了 progress_display 的 rich 状态。
    API client 仍按请求创建（aiohttp session 不跨请求复用）；其余重量级依赖从
    _ServerDeps 共享。
    """
    url = _extract_first_url(url)
    logger.info("download start url=%s", url)
    runtime_config = deps.config
    file_manager = deps.file_manager
    if config_overrides:
        runtime_config = ConfigLoader(deps.config.config_path)
        runtime_config.config = deepcopy(deps.config.config)
        for key, value in config_overrides.items():
            if isinstance(value, dict) and isinstance(runtime_config.config.get(key), dict):
                runtime_config.config[key] = {
                    **runtime_config.config.get(key, {}),
                    **value,
                }
            else:
                runtime_config.config[key] = value
        file_manager = FileManager(runtime_config.get("path"))

    async with DouyinAPIClient(deps.cookie_manager.get_cookies()) as api_client:
        if is_short_url(url):
            logger.info("resolving short url=%s", url)
            resolved = await api_client.resolve_short_url(normalize_short_url(url))
            if not resolved:
                raise RuntimeError(f"Failed to resolve short URL: {url}")
            url = resolved
            logger.info("short url resolved url=%s", url)

        parsed = URLParser.parse(url)
        if not parsed:
            raise RuntimeError(f"Unsupported URL: {url}")
        logger.info("url parsed type=%s payload=%s", parsed.get("type"), parsed)

        downloader = DownloaderFactory.create(
            parsed["type"],
            runtime_config,
            api_client,
            file_manager,
            deps.cookie_manager,
            deps.database,
            deps.rate_limiter,
            deps.retry_handler,
            deps.queue_manager,
            progress_reporter=None,
        )
        if downloader is None:
            raise RuntimeError(f"No downloader for url_type={parsed['type']}")

        logger.info(
            "download executor running type=%s downloader=%s",
            parsed.get("type"),
            type(downloader).__name__,
        )
        result = await downloader.download(parsed)
        logger.info(
            "download executor done total=%s success=%s failed=%s skipped=%s",
            result.total,
            result.success,
            result.failed,
            result.skipped,
        )
        if deps.database is not None:
            safe_config = {
                k: v
                for k, v in runtime_config.config.items()
                if k not in ("cookies", "cookie", "transcript")
            }
            if isinstance(safe_config.get("database"), dict):
                safe_config["database"] = dict(safe_config["database"])
                safe_config["database"]["password"] = "***"
            import json

            await deps.database.add_history(
                {
                    "url": url,
                    "url_type": parsed["type"],
                    "total_count": result.total,
                    "success_count": result.success,
                    "failed_count": result.failed,
                    "config": json.dumps(safe_config, ensure_ascii=False),
                }
            )
        return {
            "total": result.total,
            "success": result.success,
            "failed": result.failed,
            "skipped": result.skipped,
        }


def _crawl_account_payload(req: CrawlAccountRequest, deps: "_ServerDeps") -> Dict[str, Any]:
    account_url = _extract_first_url(req.account_url)
    if not account_url:
        raise HTTPException(status_code=400, detail="account_url is required")
    platform_account_id = (
        (req.platform_account_id or "").strip()
        or (req.platform_account_sec_id or "").strip()
        or hashlib.sha1(account_url.encode("utf-8")).hexdigest()
    )
    return {
        "platform": req.platform or "douyin",
        "source_type": req.source_type or "user",
        "account_name": req.account_name or "",
        "account_url": account_url,
        "platform_account_id": platform_account_id,
        "platform_account_sec_id": req.platform_account_sec_id or "",
        "enabled": req.enabled,
        "save_path": req.save_path or deps.config.get("path"),
        "crawl_limit": max(0, int(req.crawl_limit or 0)),
        "include_pinned": bool(req.include_pinned),
        "use_dynamic_api": bool(req.use_dynamic_api),
        "latest_cursor": req.latest_cursor or "",
        "schedule_interval_seconds": req.schedule_interval_seconds,
        "config_json": req.config_json,
    }


def _crawl_config_overrides(account: Dict[str, Any]) -> Dict[str, Any]:
    number_cfg = {"post": max(0, int(account.get("crawl_limit") or 0))}
    return {
        "path": account.get("save_path") or "./Downloaded/",
        "mode": ["post"],
        "download_pinned": bool(account.get("include_pinned")),
        "number": number_cfg,
    }


def _require_ingest_token(authorization: Optional[str]) -> None:
    expected = os.getenv("AI_VIDEO_INGEST_TOKEN") or os.getenv("ASSET_IMPORT_TOKEN")
    if not expected:
        return
    provided = (authorization or "").strip()
    if provided.lower().startswith("bearer "):
        provided = provided[7:].strip()
    if provided != expected:
        raise HTTPException(status_code=401, detail="invalid ingest token")


def _publish_date_label(value: Optional[str]) -> str:
    if not value:
        return datetime.now().strftime("%Y-%m-%d")
    text = str(value).strip()
    if not text:
        return datetime.now().strftime("%Y-%m-%d")
    try:
        return datetime.fromisoformat(text.replace("Z", "+00:00")).strftime("%Y-%m-%d")
    except ValueError:
        return text[:10]


def _path_key(path: Path) -> str:
    try:
        return str(path.resolve()).lower()
    except OSError:
        return str(path).lower()


def _sha256_file(file_path: Path) -> str:
    digest = hashlib.sha256()
    with file_path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def _build_import_local_assets(saved_files: List[Any], role_by_path: Dict[str, str]) -> Dict[str, Any]:
    assets: Dict[str, Any] = {"files": []}
    for item in saved_files or []:
        local_path = Path(item.local_path)
        role = role_by_path.get(_path_key(local_path)) or item.role
        content_type, _ = mimetypes.guess_type(str(local_path))
        entry = {
            "role": role,
            "object_key": item.object_key,
            "local_path": item.url,
            "file_name": local_path.name,
            "content_type": content_type or "",
            "file_size": local_path.stat().st_size if local_path.exists() else 0,
            "sha256": _sha256_file(local_path) if local_path.exists() else "",
        }
        assets["files"].append(entry)
        if role not in assets:
            assets[role] = entry
    return assets


def _cleanup_import_files(paths: List[Path]) -> None:
    for file_path in paths:
        try:
            file_path.unlink(missing_ok=True)
        except OSError as exc:
            logger.warning("Failed to remove imported local file %s: %s", file_path, exc)
    parents = sorted({path.parent for path in paths}, key=lambda item: len(str(item)), reverse=True)
    for parent in parents:
        try:
            if parent.exists() and not any(parent.iterdir()):
                parent.rmdir()
        except OSError:
            pass


async def _collect_user_awemes(
    raw_url: str,
    deps: "_ServerDeps",
    *,
    limit: int = 0,
    include_pinned: bool = True,
) -> Dict[str, Any]:
    url = _extract_first_url(raw_url)
    if not url:
        raise RuntimeError("url is required")

    async with DouyinAPIClient(deps.cookie_manager.get_cookies()) as api_client:
        resolved_url = url
        if is_short_url(resolved_url):
            resolved = await api_client.resolve_short_url(normalize_short_url(resolved_url))
            if not resolved:
                raise RuntimeError(f"Failed to resolve short URL: {url}")
            resolved_url = resolved

        parsed = URLParser.parse(resolved_url)
        if not parsed:
            raise RuntimeError(f"Unsupported URL: {resolved_url}")
        if parsed.get("type") != "user":
            raise RuntimeError(f"URL is not a user profile: {resolved_url}")

        list_config = ConfigLoader(deps.config.config_path)
        list_config.config = deepcopy(deps.config.config)
        list_config.config["mode"] = ["post"]
        list_config.config["download_pinned"] = include_pinned
        number_cfg = deepcopy(list_config.config.get("number") or {})
        if limit and limit > 0:
            number_cfg["post"] = int(limit)
        else:
            number_cfg["post"] = 0
        list_config.config["number"] = number_cfg

        downloader = DownloaderFactory.create(
            "user",
            list_config,
            api_client,
            deps.file_manager,
            deps.cookie_manager,
            deps.database,
            deps.rate_limiter,
            deps.retry_handler,
            deps.queue_manager,
            progress_reporter=None,
        )
        if downloader is None:
            raise RuntimeError("No downloader for user URL")

        sec_uid = parsed.get("sec_uid")
        user_info = await downloader._resolve_user_info(sec_uid, ["post"])
        if not user_info:
            raise RuntimeError("Failed to get user info, check Douyin cookies")

        strategy = downloader._get_mode_strategy("post")
        if strategy is None:
            raise RuntimeError("Post strategy is unavailable")

        items = await strategy.collect_items(sec_uid, user_info)
        items = downloader._filter_by_time(items)
        items = downloader._limit_count(items, "post")
        items = sorted(items, key=lambda item: int(item.get("create_time") or 0), reverse=True)

        return {
            "status": "ok",
            "input_url": raw_url,
            "resolved_url": resolved_url,
            "author": {
                "uid": user_info.get("uid"),
                "sec_uid": user_info.get("sec_uid") or sec_uid,
                "nickname": user_info.get("nickname"),
                "signature": user_info.get("signature"),
                "aweme_count": user_info.get("aweme_count"),
            },
            "total": len(items),
            "items": [_summary_from_aweme(item) for item in items],
        }


def build_app(config: ConfigLoader) -> FastAPI:
    set_console_log_level(logging.INFO)
    deps = _ServerDeps(config)

    async def executor(url: str, context: Optional[Dict[str, Any]] = None) -> Dict[str, int]:
        context = context or {}
        run_id = context.get("crawl_run_id")
        account_id = context.get("crawl_account_id")
        if deps.database is not None and account_id:
            await deps.database.update_crawl_account(
                int(account_id),
                {
                    "last_job_id": context.get("job_id") or "",
                    "last_status": "running",
                    "last_error": None,
                },
            )
        try:
            counts = await _execute_download(
                url,
                deps,
                config_overrides=context.get("config_overrides"),
            )
        except Exception as exc:
            error = f"{type(exc).__name__}: {exc}"
            if deps.database is not None:
                if run_id:
                    await deps.database.finish_crawl_run(int(run_id), status="failed", error=error)
                if account_id:
                    await deps.database.update_crawl_account(
                        int(account_id),
                        {
                            "last_crawled_at": datetime.now(),
                            "last_status": "failed",
                            "last_error": error,
                        },
                    )
            raise
        status = "success" if int(counts.get("failed", 0)) == 0 else "failed"
        if deps.database is not None:
            if run_id:
                await deps.database.finish_crawl_run(
                    int(run_id),
                    status=status,
                    total=int(counts.get("total", 0)),
                    success=int(counts.get("success", 0)),
                    failed=int(counts.get("failed", 0)),
                    skipped=int(counts.get("skipped", 0)),
                )
            if account_id:
                await deps.database.update_crawl_account(
                    int(account_id),
                    {
                        "last_crawled_at": datetime.now(),
                        "last_status": status,
                        "last_error": None,
                    },
                )
        return counts

    server_cfg = config.get("server") or {}
    if not isinstance(server_cfg, dict):
        server_cfg = {}
    manager = JobManager(
        executor=executor,
        max_concurrency=int(config.get("thread", 2) or 2),
        max_jobs=int(server_cfg.get("max_jobs") or JobManager.DEFAULT_MAX_JOBS),
        job_ttl_seconds=float(
            server_cfg.get("job_ttl_seconds") or JobManager.DEFAULT_JOB_TTL_SECONDS
        ),
    )

    @asynccontextmanager
    async def lifespan(app: FastAPI):
        await deps.initialize()
        try:
            yield
        finally:
            await manager.shutdown()
            await deps.close()

    app = FastAPI(
        title="Douyin Downloader API",
        version="1.0",
        description="REST API for dispatching Douyin download jobs.",
        root_path=(os.getenv("SERVER_ROOT_PATH") or str(server_cfg.get("root_path") or "")).rstrip("/"),
        lifespan=lifespan,
    )
    app.state.job_manager = manager
    app.state.deps = deps

    @app.get("/", include_in_schema=False)
    async def root() -> RedirectResponse:
        return RedirectResponse(url="/docs")

    @app.get("/api/v1/health")
    async def health() -> Dict[str, str]:
        return {"status": "ok"}

    @app.post("/api/v1/cookies")
    async def update_cookies(req: CookieUpdateRequest) -> Dict[str, str]:
        required = {"ttwid", "odin_tt", "passport_csrf_token"}
        missing = [key for key in required if not req.cookies.get(key)]
        if missing:
            raise HTTPException(status_code=400, detail=f"missing cookies: {', '.join(missing)}")
        deps.update_cookies(req.cookies)
        return {"status": "ok", "message": "cookies updated"}

    @app.post("/api/v1/download", response_model=JobResponse)
    async def create_job(req: DownloadRequest) -> JobResponse:
        if not req.url:
            raise HTTPException(status_code=400, detail="url is required")
        job = await manager.submit(req.url)
        return JobResponse(job_id=job.job_id, status=job.status, url=job.url)

    @app.post("/api/v1/awemes/list")
    async def list_awemes(req: AwemeListRequest) -> Dict[str, Any]:
        try:
            return await _collect_user_awemes(
                req.url,
                deps,
                limit=req.limit,
                include_pinned=req.include_pinned,
            )
        except Exception as exc:
            logger.exception("Failed to collect aweme list")
            raise HTTPException(status_code=400, detail=str(exc)) from exc

    def require_database() -> Database:
        if deps.database is None:
            raise HTTPException(status_code=503, detail="database is disabled")
        return deps.database

    @app.post("/api/v1/asset-sources/import-local")
    async def import_local_asset_source(
        req: LocalAssetImportRequest,
        authorization: Optional[str] = Header(default=None),
    ) -> Dict[str, Any]:
        _require_ingest_token(authorization)
        database = require_database()
        platform = (req.platform or "").strip().lower()
        platform_asset_id = (req.platform_asset_id or "").strip()
        title = (req.title or platform_asset_id or "untitled").strip()
        if not platform:
            raise HTTPException(status_code=400, detail="platform is required")
        if not platform_asset_id:
            raise HTTPException(status_code=400, detail="platform_asset_id is required")

        paths: List[Path] = []
        role_by_path: Dict[str, str] = {}
        for file in req.files or []:
            path = Path(file.local_path)
            if not path.is_absolute():
                raise HTTPException(status_code=400, detail=f"local_path must be absolute: {file.local_path}")
            if not path.exists() or not path.is_file():
                raise HTTPException(status_code=400, detail=f"local file not found: {file.local_path}")
            paths.append(path)
            if file.role:
                role_by_path[_path_key(path)] = file.role.strip()
        if not paths:
            raise HTTPException(status_code=400, detail="files is required")

        storage_config = deepcopy(deps.storage_config)
        if req.channel:
            storage_config["channel"] = req.channel
        elif platform == "bilibili":
            storage_config["channel"] = "bilibili"
        local_storage = LocalAssetStorage(storage_config)
        if req.channel:
            local_storage.channel = req.channel
        elif platform == "bilibili":
            local_storage.channel = "bilibili"
        if not local_storage.configured():
            raise HTTPException(status_code=503, detail="local storage is disabled")

        saved_files = await local_storage.copy_files_to_store(
            paths,
            author_sec_uid=req.platform_author_sec_id or req.platform_author_id,
            author_name=req.author_name,
            asset_id=platform_asset_id,
            title=title,
            publish_date=_publish_date_label(req.publish_time),
        )
        if not saved_files:
            raise HTTPException(status_code=502, detail="no files saved")

        local_assets = _build_import_local_assets(saved_files, role_by_path)
        metadata = dict(req.metadata or {})
        if req.source_url:
            metadata["source_url"] = req.source_url
        await database.add_asset_source(
            {
                "platform": platform,
                "platform_asset_id": platform_asset_id,
                "title": title,
                "media_type": req.media_type,
                "platform_author_id": req.platform_author_id or "",
                "platform_author_sec_id": req.platform_author_sec_id or req.platform_author_id or "",
                "author_name": req.author_name or "",
                "author_avatar_url": req.author_avatar_url or "",
                "publish_time": req.publish_time,
                "metadata": metadata,
                "local_assets": local_assets,
                "assets_bucket": "local",
            }
        )

        cleanup_local = False if req.cleanup_local is None else bool(req.cleanup_local)
        if cleanup_local:
            _cleanup_import_files(paths)

        return {
            "status": "ok",
            "source_id": f"{platform}_{platform_asset_id}",
            "platform": platform,
            "platform_asset_id": platform_asset_id,
            "saved_files": len(saved_files),
            "local_assets": local_assets,
        }

    @app.get("/api/v1/crawl-accounts")
    async def list_crawl_accounts(platform: Optional[str] = None) -> Dict[str, Any]:
        database = require_database()
        return {"accounts": await database.list_crawl_accounts(platform=platform)}

    @app.post("/api/v1/crawl-accounts")
    async def create_crawl_account(req: CrawlAccountRequest) -> Dict[str, Any]:
        if req.platform != "douyin":
            raise HTTPException(status_code=400, detail="douyin-dl only accepts platform=douyin")
        database = require_database()
        account = await database.create_crawl_account(_crawl_account_payload(req, deps))
        return {"account": account}

    @app.put("/api/v1/crawl-accounts/{account_id}")
    async def update_crawl_account(account_id: int, req: CrawlAccountPatchRequest) -> Dict[str, Any]:
        database = require_database()
        existing = await database.get_crawl_account(account_id)
        if existing is None:
            raise HTTPException(status_code=404, detail="crawl account not found")
        payload = req.model_dump(exclude_unset=True)
        if payload.get("account_url"):
            payload["account_url"] = _extract_first_url(payload["account_url"])
            if not payload.get("platform_account_id"):
                payload["platform_account_id"] = hashlib.sha1(
                    payload["account_url"].encode("utf-8")
                ).hexdigest()
        account = await database.update_crawl_account(account_id, payload)
        return {"account": account}

    @app.delete("/api/v1/crawl-accounts/{account_id}")
    async def delete_crawl_account(account_id: int) -> Dict[str, bool]:
        database = require_database()
        deleted = await database.delete_crawl_account(account_id)
        if not deleted:
            raise HTTPException(status_code=404, detail="crawl account not found")
        return {"deleted": True}

    @app.post("/api/v1/crawl-accounts/{account_id}/run", response_model=JobResponse)
    async def run_crawl_account(account_id: int) -> JobResponse:
        database = require_database()
        account = await database.get_crawl_account(account_id)
        if account is None:
            raise HTTPException(status_code=404, detail="crawl account not found")
        if account.get("platform") != "douyin":
            raise HTTPException(status_code=400, detail="douyin-dl only runs platform=douyin")
        url = _extract_first_url(str(account.get("account_url") or ""))
        if not url:
            raise HTTPException(status_code=400, detail="account_url is required")
        run = await database.create_crawl_run(account)
        context: Dict[str, Any] = {
            "crawl_account_id": account_id,
            "crawl_run_id": run.get("id"),
            "config_overrides": _crawl_config_overrides(account),
        }
        job = await manager.submit(url, context)
        context["job_id"] = job.job_id
        if run.get("id"):
            await database.update_crawl_run_job(int(run["id"]), job.job_id)
        await database.update_crawl_account(
            account_id,
            {"last_job_id": job.job_id, "last_status": job.status, "last_error": None},
        )
        return JobResponse(job_id=job.job_id, status=job.status, url=job.url)

    @app.get("/api/v1/crawl-runs")
    async def list_crawl_runs(account_id: Optional[int] = None, limit: int = 50) -> Dict[str, Any]:
        database = require_database()
        return {"runs": await database.list_crawl_runs(account_id=account_id, limit=limit)}

    @app.get("/api/v1/jobs/{job_id}")
    async def get_job(job_id: str) -> Dict[str, Any]:
        job = await manager.get(job_id)
        if job is None:
            raise HTTPException(status_code=404, detail="job not found")
        return job.to_dict()

    @app.get("/api/v1/jobs")
    async def list_jobs() -> Dict[str, List[Dict[str, Any]]]:
        jobs = await manager.list_jobs()
        return {"jobs": [j.to_dict() for j in jobs]}

    return app


async def run_server(config: ConfigLoader, *, host: str, port: int) -> None:
    import uvicorn

    app = build_app(config)
    uv_config = uvicorn.Config(app, host=host, port=port, log_level="info")
    server = uvicorn.Server(uv_config)
    await server.serve()
