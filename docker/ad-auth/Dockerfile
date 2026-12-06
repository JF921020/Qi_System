# 測試用 AD 驗證服務（與美律 AD 驗證 API 相同介面）。只用 Python 標準函式庫。
FROM python:3.12-slim-bookworm
ENV PYTHONUNBUFFERED=1 TZ=Asia/Taipei AD_MOCK_USERS_FILE=/data/users.json
RUN useradd --system --uid 10002 --no-create-home --shell /usr/sbin/nologin adauth \
 && mkdir /data && chown adauth /data
WORKDIR /app
COPY ad_auth_server.py .
USER adauth
VOLUME ["/data"]
EXPOSE 15678
HEALTHCHECK --interval=30s --timeout=3s CMD python -c "import urllib.request;urllib.request.urlopen('http://127.0.0.1:15678/health',timeout=2)"
CMD ["python", "ad_auth_server.py", "serve"]
