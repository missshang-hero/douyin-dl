# douyin-dl

Douyin local downloader with an optional FastAPI REST service.

## What it does

- Accepts Douyin video/user URLs through the CLI or FastAPI.
- Downloads MP4 video, JPG cover, MP3 music/original audio, avatar images, and JSON metadata.
- Stores all downloaded files and metadata inside the project download folder.
- Uses Windows-side cookie capture, then hot-updates cookies through `/api/v1/cookies`.

## Local Storage

The default download folder is:

```text
./Downloaded/
```

Download records and local asset indexes are saved under:

```text
./Downloaded/.local_store/
```

## Run Locally

```powershell
uv venv .venv
uv pip install --python .\.venv\Scripts\python.exe -r requirements.txt
.\.venv\Scripts\python.exe run.py --serve --serve-host 127.0.0.1 --serve-port 8000 -c config.server.yml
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
