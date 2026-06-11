# douyin-dl

面向 BZSJ 的抖音 REST 下载服务。

## 功能

- 通过 FastAPI 接收抖音视频/主页 URL。
- 下载 MP4 视频、JPG 封面、MP3 音乐/原声、JSON 元数据。
- Windows 本地抓 Cookie，服务端通过 `/api/v1/cookies` 热更新 Cookie。
- 使用 `bzsj-manager` 同一个 MySQL 数据库。
- 只新建并写入 `douyin_*` 表，不写入原有业务表。

## 数据库

使用 MySQL，不使用 SQLite。

表结构：

- `douyin_author`
- `douyin_aweme`
- `douyin_download_history`

建表文件：

```text
sql/douyin_tables.sql
```

## 本地运行

```powershell
uv venv .venv
uv pip install --python .\.venv\Scripts\python.exe -r requirements.txt
.\.venv\Scripts\python.exe run.py --serve --serve-host 127.0.0.1 --serve-port 8000 -c config.server.yml
```

MySQL 可通过 `config.server.yml` 或环境变量配置：

```text
DB_HOST
DB_PORT
DB_USER
DB_PASSWORD
DB_NAME
```

## API

- `GET /api/v1/health`
- `POST /api/v1/download`
- `GET /api/v1/jobs`
- `GET /api/v1/jobs/{job_id}`
- `POST /api/v1/cookies`

当前版本暂时不做接口鉴权。

## Docker

```bash
mkdir -p /data/douyin-dl/{Downloaded,config}
cp config.server.yml /data/douyin-dl/config/config.yml
cp .env.example .env
docker compose up -d --build
```
