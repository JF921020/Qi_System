# syntax=docker/dockerfile:1
# Qi_System：Django + Waitress，連線 MariaDB（mysqlclient）
FROM python:3.12-slim-bookworm

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PIP_NO_CACHE_DIR=1 \
    PIP_DISABLE_PIP_VERSION_CHECK=1 \
    TZ=Asia/Taipei

# mysqlclient 執行時需要 libmariadb3，XGBoost 需要 libgomp1
RUN apt-get update \
 && apt-get install -y --no-install-recommends libmariadb3 libgomp1 tzdata \
 && rm -rf /var/lib/apt/lists/*

WORKDIR /app

# 先裝套件，程式變更時可沿用這層快取
COPY requirements.txt .
# mysqlclient 從原始碼編譯：暫時安裝編譯工具，裝完即移除
RUN apt-get update \
 && apt-get install -y --no-install-recommends gcc pkg-config libmariadb-dev \
 && pip install -r requirements.txt \
 && apt-get purge -y --auto-remove gcc pkg-config libmariadb-dev \
 && rm -rf /var/lib/apt/lists/*

COPY . .

# 建置時收集靜態檔（只為通過 settings 檢查而給暫時金鑰，不會帶進執行環境）
RUN sed -i 's/\r$//' docker/entrypoint.sh \
 && chmod +x docker/entrypoint.sh \
 && DJANGO_SECRET_KEY=collectstatic-only python manage.py collectstatic --noinput \
 && useradd --system --uid 10001 --no-create-home --shell /usr/sbin/nologin qi \
 && mkdir -p /app/logs \
 && chown -R qi:qi /app/staticfiles /app/logs

USER qi
EXPOSE 8000

HEALTHCHECK --interval=30s --timeout=5s --start-period=20s --retries=3 \
  CMD python -c "import socket; socket.create_connection(('127.0.0.1', 8000), 3).close()"

ENTRYPOINT ["/app/docker/entrypoint.sh"]
CMD ["waitress"]
