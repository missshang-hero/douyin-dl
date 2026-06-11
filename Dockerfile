FROM python:3.12-slim

WORKDIR /app

ARG PIP_INDEX_URL=https://mirrors.aliyun.com/pypi/simple/
ARG DEBIAN_MIRROR=https://mirrors.aliyun.com/debian

RUN sed -i "s|http://deb.debian.org/debian|${DEBIAN_MIRROR}|g; s|http://security.debian.org/debian-security|${DEBIAN_MIRROR}-security|g" /etc/apt/sources.list.d/debian.sources && \
    apt-get update && \
    apt-get install -y --no-install-recommends gcc && \
    rm -rf /var/lib/apt/lists/*

COPY requirements.txt .
RUN python -m pip install --upgrade pip -i "${PIP_INDEX_URL}" && \
    pip install --no-cache-dir -i "${PIP_INDEX_URL}" -r requirements.txt

COPY . .

RUN mkdir -p /app/Downloaded /app/config

VOLUME ["/app/Downloaded", "/app/config"]

ENTRYPOINT ["python", "run.py", "--serve", \
            "--serve-host", "0.0.0.0", \
            "--serve-port", "8000"]
CMD ["-c", "/app/config/config.yml"]
