# douyin-dl deploy notes

This project runs a FastAPI REST service for Douyin downloads and stores all
downloaded media and metadata in the project download folder.

## Local service

```powershell
uv venv .venv
uv pip install --python .\.venv\Scripts\python.exe -r requirements.txt
.\.venv\Scripts\python.exe run.py --serve --serve-host 127.0.0.1 --serve-port 8000 -c config.server.yml
```

## Docker

```bash
mkdir -p /data/douyin-dl/{Downloaded,config}
cp config.server.yml /data/douyin-dl/config/config.yml
cp .env.example .env
docker compose up -d --build
```

Or use the project deploy script:

```bash
cd /data/douyin-dl
cp .env.example .env
vi .env
chmod +x deploy.sh
./deploy.sh
```

The script pulls `main`, builds the Docker image, replaces the old container,
mounts `/data/douyin-dl/Downloaded` and `/data/douyin-dl/config`, then checks
`/api/v1/health`.

Download lifecycle:

1. Download MP4/JPG/MP3/JSON into `/app/Downloaded`.
2. Append download manifests under `/app/Downloaded/download_manifest.jsonl`.
3. Write local asset/history indexes under `/app/Downloaded/.local_store/`.
4. Keep the downloaded media files in place.

## API

- `GET /api/v1/health`
- `POST /api/v1/download`
- `GET /api/v1/jobs`
- `GET /api/v1/jobs/{job_id}`
- `POST /api/v1/cookies`

Authentication is intentionally disabled for the current version.
