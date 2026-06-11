# douyin-dl

抖音本地下载工具，可选 FastAPI REST 服务。

## 功能

- 通过命令行或 FastAPI 接收抖音视频/主页 URL。
- 下载 MP4 视频、JPG 封面、MP3 音乐/原声、作者头像、JSON 元数据。
- 所有下载结果和记录都保存到项目下载目录。
- Windows 本地抓 Cookie，服务端通过 `/api/v1/cookies` 热更新 Cookie。

## 本地存储

默认下载目录：

```text
./Downloaded/
```

下载记录和本地资产索引：

```text
./Downloaded/.local_store/
```

## 本地运行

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

当前版本暂时不做接口鉴权。

## Docker

```bash
mkdir -p /data/douyin-dl/{Downloaded,config}
cp config.server.yml /data/douyin-dl/config/config.yml
cp .env.example .env
docker compose up -d --build
```
