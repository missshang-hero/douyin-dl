#!/bin/bash
set -e

APP_NAME="douyin-dl"
IMAGE_NAME="douyin-dl"
CONTAINER_NAME="douyin-dl"
PORT="8000"
HOST_DATA_DIR="/data/douyin-dl"
PROJECT_DIR=$(cd "$(dirname "$0")" && pwd)

ENV=${1:-"prod"}
BRANCH=${DEPLOY_BRANCH:-"master"}

echo "=========================================="
echo "  Deploy $APP_NAME"
echo "  Branch: $BRANCH"
echo "  Env: $ENV"
echo "  Data dir: $HOST_DATA_DIR"
echo "=========================================="

echo ""
echo ">>> [0/5] Check config..."
cd "$PROJECT_DIR"

if [ ! -f ".env" ]; then
    echo "Missing .env at $PROJECT_DIR/.env"
    echo "Create it from .env.example and fill at least:"
    echo "  DB_PASSWORD=..."
    echo "  OSS_ACCESS_KEY_ID=..."
    echo "  OSS_ACCESS_KEY_SECRET=..."
    exit 1
fi

mkdir -p "$HOST_DATA_DIR/Downloaded" "$HOST_DATA_DIR/config"

if [ ! -f "$HOST_DATA_DIR/config/config.yml" ]; then
    cp "$PROJECT_DIR/config.server.yml" "$HOST_DATA_DIR/config/config.yml"
    echo "Initialized $HOST_DATA_DIR/config/config.yml"
fi

if [ -f "$PROJECT_DIR/.cookies.json" ] && [ ! -f "$HOST_DATA_DIR/config/.cookies.json" ]; then
    cp "$PROJECT_DIR/.cookies.json" "$HOST_DATA_DIR/config/.cookies.json"
    echo "Copied .cookies.json to $HOST_DATA_DIR/config/.cookies.json"
fi

echo "Config check done"

echo ""
echo ">>> [1/5] Pull code..."
git fetch --all
git checkout "$BRANCH"
git pull origin "$BRANCH"
echo "Code updated"
echo ""
echo "Latest commit:"
git log -1 --pretty=format:'  %h %s%n  Author: %an%n  Date: %ad' --date=iso
echo ""

echo ""
echo ">>> [2/5] Build Docker image..."
DOCKER_BUILDKIT=0 docker build -t "$IMAGE_NAME:latest" .
echo "Image built"

echo ""
echo ">>> [3/5] Stop old container..."
if docker ps -a --format '{{.Names}}' | grep -q "^${CONTAINER_NAME}$"; then
    docker stop "$CONTAINER_NAME" 2>/dev/null || true
    docker rm "$CONTAINER_NAME" 2>/dev/null || true
    echo "Old container removed"
else
    echo "No old container"
fi

echo ""
echo ">>> [4/5] Start new container..."
docker run -d \
    --name "$CONTAINER_NAME" \
    --network=host \
    --restart=always \
    --env-file "$PROJECT_DIR/.env" \
    -v "$HOST_DATA_DIR/Downloaded:/app/Downloaded" \
    -v "$HOST_DATA_DIR/config:/app/config" \
    "$IMAGE_NAME:latest"
echo "Container started"

echo ""
echo ">>> [5/5] Health check..."
sleep 3
if command -v curl >/dev/null 2>&1; then
    curl -fsS "http://127.0.0.1:${PORT}/api/v1/health" >/dev/null
    echo "Health check passed"
else
    echo "curl is not installed; skip health check"
fi

docker image prune -f 2>/dev/null || true

echo ""
echo "=========================================="
echo "  Deploy complete"
echo "  Docs: http://localhost:${PORT}/docs"
echo "  Health: http://localhost:${PORT}/api/v1/health"
echo "  Logs: docker logs -f $CONTAINER_NAME"
echo "  Cookie refresh:"
echo "    python tools/windows/push_cookies.py --api http://SERVER:${PORT} --cookie-file .cookies.json"
echo "=========================================="
