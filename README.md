# douyin-dl

Douyin REST downloader for the BZSJ stack.

## What it does

- Accepts Douyin video/user URLs through FastAPI.
- Downloads MP4 video, JPG cover, MP3 music/original audio, and JSON metadata.
- Uses Windows-side cookie capture, then hot-updates cookies through `/api/v1/cookies`.
- Writes download records to the same MySQL database used by `bzsj-manager`.
- Uses new `douyin_*` tables only; it does not write to existing business tables.

## Database

The service uses MySQL, not SQLite.

Tables:

- `douyin_author`
- `douyin_aweme`
- `douyin_download_history`

Schema file:

```text
sql/douyin_tables.sql
```

## Run Locally

```powershell
uv venv .venv
uv pip install --python .\.venv\Scripts\python.exe -r requirements.txt
.\.venv\Scripts\python.exe run.py --serve --serve-host 127.0.0.1 --serve-port 8000 -c config.server.yml
```

Configure MySQL through `config.server.yml` or environment variables:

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

Authentication is intentionally disabled for the current version.

## Docker

```bash
mkdir -p /data/douyin-dl/{Downloaded,config}
cp config.server.yml /data/douyin-dl/config/config.yml
cp .env.example .env
docker compose up -d --build
```
