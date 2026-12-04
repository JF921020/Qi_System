# syntax=docker/dockerfile:1
# Qi_System：Django + Waitress，連線 SQL Server（ODBC Driver 18）
FROM python:3.12-slim-bookworm

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PIP_NO_CACHE_DIR=1 \
    PIP_DISABLE_PIP_VERSION_CHECK=1 \
    TZ=Asia/Taipei

# ODBC Driver 18 for SQL Server、unixODBC，以及 XGBoost 需要的 libgomp1
RUN apt-get update \
 && apt-get install -y --no-install-recommends curl gnupg ca-certificates \
 && curl -fsSL https://packages.microsoft.com/keys/microsoft.asc \
      | gpg --dearmor -o /usr/share/keyrings/microsoft-prod.gpg \
 && curl -fsSL https://packages.microsoft.com/config/debian/12/prod.list \
      -o /etc/apt/sources.list.d/mssql-release.list \
 && apt-get update \
 && ACCEPT_EULA=Y apt-get install -y --no-install-recommends msodbcsql18 unixodbc libgomp1 tzdata \
 && apt-get purge -y --auto-remove curl gnupg \
 && rm -rf /var/lib/apt/lists/*

WORKDIR /app

# 先裝套件，程式變更時可沿用這層快取
COPY requirements.txt .
RUN pip install -r requirements.txt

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
