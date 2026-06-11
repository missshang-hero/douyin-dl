# douyin-dl deploy notes

This project runs a FastAPI REST service for Douyin downloads, writes records to
the production MySQL database used by `bzsj-manager`, and stores downloaded media
in Aliyun OSS. It uses new `douyin_*` tables only.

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
export DB_PASSWORD='your mysql password'
export OSS_ENDPOINT='oss-cn-hangzhou.aliyuncs.com'
export OSS_ACCESS_KEY_ID='your access key id'
export OSS_ACCESS_KEY_SECRET='your access key secret'
export OSS_BUCKET_NAME='s-aigc-video-assets'
export OSS_URL_PREFIX='https://s-aigc-video-assets.oss-cn-hangzhou.aliyuncs.com'
export OSS_PREFIX=''
export OSS_CHANNEL='抖音'
docker compose up -d --build
```

Or use the project deploy script, matching the `bzsj-manager` deployment style:

```bash
cd /data/douyin-dl
cp .env.example .env
vi .env
chmod +x deploy.sh
./deploy.sh
```

The script pulls `master`, builds the Docker image, replaces the old container,
mounts `/data/douyin-dl/Downloaded` and `/data/douyin-dl/config`, then checks
`/api/v1/health`.

The runtime database target is `baozhangshijie` on the same RDS host used by
`bzsj-manager`. Keep the password in `.env` or environment variables instead of
committing it.

Download lifecycle:

1. Download MP4/JPG/MP3/JSON into `/app/Downloaded`.
2. Upload those files to `s-aigc-video-assets` under `{channel}/{account}/{date-title}/detail/`.
3. Write OSS URLs and metadata into `douyin_aweme`.
4. Remove the local per-aweme files when `OSS_CLEANUP_LOCAL=true`.

When local cleanup is enabled, duplicate detection uses MySQL records instead of
expecting the local files to still exist.

## API

- `GET /api/v1/health`
- `POST /api/v1/download`
- `GET /api/v1/jobs`
- `GET /api/v1/jobs/{job_id}`
- `POST /api/v1/cookies`

Authentication is intentionally disabled for the current version.
