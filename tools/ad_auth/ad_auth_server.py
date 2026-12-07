#!/usr/bin/env python3
"""測試用 AD 驗證 API：與美律 AD 驗證 webhook 相同的介面契約。

平台（apps/accounts/ad.py）只認得這個契約，所以測試環境用本服務，
正式環境把 AD_AUTH_URL 換成美律的位址即可，平台程式不用改。

介面契約
    POST <AD_AUTH_PATH>
    Header  Authorization: Basic base64(<API 帳號>:<API 密碼>)
    Body    {"username": base64(AD 帳號), "password": base64(密碼)}
    回應    200 {"success": true}                        帳密正確
            200 {"success": false, "message": "..."}     帳密錯誤、帳號停用或不存在
            401 {"message": "..."}                       API 帳號密碼錯誤（不含 success 欄位）
            400 {"success": false, "message": "..."}     請求格式錯誤

只使用 Python 標準函式庫。用法：
    python ad_auth_server.py serve                 啟動服務
    python ad_auth_server.py user add <帳號>       新增測試帳號（輸入密碼時不顯示）
    python ad_auth_server.py user passwd <帳號>    重設密碼
    python ad_auth_server.py user disable|enable|delete <帳號>
    python ad_auth_server.py user list
    python ad_auth_server.py check <帳號>          從本機呼叫 API，確認服務與帳密
"""

from __future__ import annotations

import argparse
import base64
import binascii
import getpass
import hashlib
import hmac
import json
import logging
import os
import re
import secrets
import ssl
import sys
import threading
import time
import urllib.error
import urllib.request
from datetime import datetime
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

# 與美律 webhook 相同的路徑，切換時只需改主機與連接埠
DEFAULT_PATH = "/webhook/8822ffd2-f822-441a-bd4c-da30bd70f143"
USERNAME_RE = re.compile(r"^[a-z0-9._-]{1,64}$")
PBKDF2_ROUNDS = 390_000
MAX_BODY = 8 * 1024
WRONG_CREDENTIALS = "帳號或密碼錯誤"

log = logging.getLogger("ad-auth")


# ── 設定 ────────────────────────────────────────────────────

def env(name: str, default: str = "") -> str:
    return os.getenv(name, default).strip()


def settings() -> dict:
    return {
        "host": env("AD_MOCK_HOST", "0.0.0.0"),
        "port": int(env("AD_MOCK_PORT", "15678")),
        "path": env("AD_MOCK_PATH", DEFAULT_PATH),
        "api_user": env("AD_MOCK_API_USER", "merry"),
        "api_password": env("AD_MOCK_API_PASSWORD"),
        "users_file": Path(env("AD_MOCK_USERS_FILE", str(Path(__file__).with_name("data") / "users.json"))),
        "tls_cert": env("AD_MOCK_TLS_CERT"),
        "tls_key": env("AD_MOCK_TLS_KEY"),
    }


def load_env_file() -> None:
    """讀取同資料夾的 .env（已存在的環境變數優先）。"""
    path = Path(__file__).with_name(".env")
    if not path.exists():
        return
    for line in path.read_text(encoding="utf-8").splitlines():
        line = line.strip()
        if line and not line.startswith("#") and "=" in line:
            key, value = line.split("=", 1)
            os.environ.setdefault(key.strip(), value.strip())


# ── 帳號資料 ─────────────────────────────────────────────────

class UserStore:
    """測試帳號存於 JSON 檔；密碼只存 PBKDF2-SHA256 雜湊。"""

    def __init__(self, path: Path):
        self.path = path
        self.lock = threading.Lock()

    def _read(self) -> dict:
        if not self.path.exists():
            return {}
        return json.loads(self.path.read_text(encoding="utf-8"))

    def _write(self, users: dict) -> None:
        self.path.parent.mkdir(parents=True, exist_ok=True)
        temp = self.path.with_suffix(".tmp")
        temp.write_text(json.dumps(users, ensure_ascii=False, indent=2), encoding="utf-8")
        os.replace(temp, self.path)
        try:
            os.chmod(self.path, 0o600)
        except OSError:
            pass

    @staticmethod
    def _hash(password: str, salt: bytes) -> str:
        digest = hashlib.pbkdf2_hmac("sha256", password.encode("utf-8"), salt, PBKDF2_ROUNDS)
        return f"pbkdf2_sha256${PBKDF2_ROUNDS}${salt.hex()}${digest.hex()}"

    @staticmethod
    def _verify(password: str, stored: str) -> bool:
        try:
            _, rounds, salt, digest = stored.split("$")
            check = hashlib.pbkdf2_hmac("sha256", password.encode("utf-8"), bytes.fromhex(salt), int(rounds))
            return hmac.compare_digest(check.hex(), digest)
        except (ValueError, TypeError):
            return False

    def set_password(self, username: str, password: str, display_name: str = "") -> bool:
        with self.lock:
            users = self._read()
            created = username not in users
            entry = users.get(username, {"enabled": True, "created_at": now()})
            entry["password"] = self._hash(password, secrets.token_bytes(16))
            entry["updated_at"] = now()
            if display_name:
                entry["display_name"] = display_name
            users[username] = entry
            self._write(users)
            return created

    def set_enabled(self, username: str, enabled: bool) -> bool:
        with self.lock:
            users = self._read()
            if username not in users:
                return False
            users[username]["enabled"] = enabled
            users[username]["updated_at"] = now()
            self._write(users)
            return True

    def delete(self, username: str) -> bool:
        with self.lock:
            users = self._read()
            if users.pop(username, None) is None:
                return False
            self._write(users)
            return True

    def list(self) -> dict:
        return self._read()

    def authenticate(self, username: str, password: str) -> tuple[bool, str]:
        entry = self._read().get(username)
        if entry is None:
            # 仍計算一次雜湊，避免從回應時間猜出帳號是否存在
            self._verify(password, self._hash("dummy", b"0" * 16))
            return False, WRONG_CREDENTIALS
        if not self._verify(password, entry.get("password", "")):
            return False, WRONG_CREDENTIALS
        if not entry.get("enabled", True):
            return False, "帳號已停用"
        return True, ""


def now() -> str:
    return datetime.now().isoformat(timespec="seconds")


def normalize(raw: str) -> str:
    """與平台相同的帳號正規化：MERRY\\joseph、joseph@merry.com.tw 都視為 joseph。"""
    name = (raw or "").strip()
    if "\\" in name:
        name = name.rsplit("\\", 1)[1]
    if "@" in name:
        name = name.split("@", 1)[0]
    name = name.lower()
    return name if USERNAME_RE.fullmatch(name) else ""


# ── HTTP 服務 ───────────────────────────────────────────────

class Handler(BaseHTTPRequestHandler):
    server_version = "QiADAuthMock/1.0"
    config: dict = {}
    store: UserStore

    def log_message(self, fmt, *args):  # 改用 logging，且不記錄請求內容
        log.debug("%s %s", self.address_string(), fmt % args)

    def _reply(self, status: int, payload: dict) -> None:
        body = json.dumps(payload, ensure_ascii=False).encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        self.wfile.write(body)

    def do_GET(self):
        if self.path.rstrip("/") == "/health":
            self._reply(200, {"status": "ok", "service": "qi-ad-auth-mock"})
        else:
            self._reply(404, {"message": "not found"})

    def do_POST(self):
        started = time.perf_counter()
        if self.path.split("?", 1)[0] != self.config["path"]:
            self._reply(404, {"message": "not found"})
            return
        if not self._api_authorized():
            log.warning("API 認證失敗 from %s", self.client_address[0])
            self._reply(401, {"message": "Authorization failed"})
            return
        length = int(self.headers.get("Content-Length") or 0)
        if length <= 0 or length > MAX_BODY:
            self._reply(400, {"success": False, "message": "請求內容長度不正確"})
            return
        try:
            data = json.loads(self.rfile.read(length).decode("utf-8"))
            username = normalize(base64.b64decode(data["username"], validate=True).decode("utf-8"))
            password = base64.b64decode(data["password"], validate=True).decode("utf-8")
        except (ValueError, KeyError, TypeError, binascii.Error, UnicodeDecodeError):
            self._reply(400, {"success": False, "message": "請求格式錯誤"})
            return
        if not username or not password:
            self._reply(200, {"success": False, "message": WRONG_CREDENTIALS})
            return
        success, message = self.store.authenticate(username, password)
        log.info("登入驗證 %s：%s（%.0f ms）", username, "成功" if success else f"失敗：{message}",
                 (time.perf_counter() - started) * 1000)
        self._reply(200, {"success": True} if success else {"success": False, "message": message})

    def _api_authorized(self) -> bool:
        header = self.headers.get("Authorization", "")
        if not header.startswith("Basic "):
            return False
        try:
            user, _, password = base64.b64decode(header[6:], validate=True).decode("utf-8").partition(":")
        except (ValueError, binascii.Error, UnicodeDecodeError):
            return False
        expected = f"{self.config['api_user']}:{self.config['api_password']}"
        return hmac.compare_digest(f"{user}:{password}".encode(), expected.encode())


def serve(config: dict) -> None:
    if not config["api_password"]:
        sys.exit("[錯誤] 請先在 .env 設定 AD_MOCK_API_PASSWORD（平台的 AD_AUTH_API_PASSWORD 要填相同的值）。")
    Handler.config = config
    Handler.store = UserStore(config["users_file"])
    server = ThreadingHTTPServer((config["host"], config["port"]), Handler)
    scheme = "http"
    if config["tls_cert"]:
        context = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
        context.minimum_version = ssl.TLSVersion.TLSv1_2
        context.load_cert_chain(config["tls_cert"], config["tls_key"] or None)
        server.socket = context.wrap_socket(server.socket, server_side=True)
        scheme = "https"
    count = len(Handler.store.list())
    log.info("測試用 AD 驗證 API 啟動：%s://%s:%s%s（測試帳號 %d 個）",
             scheme, config["host"], config["port"], config["path"], count)
    if count == 0:
        log.warning("尚無測試帳號，請執行：python ad_auth_server.py user add <帳號>")
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        log.info("已停止")


# ── 命令列 ──────────────────────────────────────────────────

def read_password(confirm: bool = True) -> str:
    password = os.getenv("AD_MOCK_NEW_PASSWORD") or getpass.getpass("密碼：")
    if not os.getenv("AD_MOCK_NEW_PASSWORD") and confirm and getpass.getpass("再輸入一次：") != password:
        sys.exit("[錯誤] 兩次輸入的密碼不同。")
    if len(password) < 8:
        sys.exit("[錯誤] 密碼至少 8 個字元。")
    return password


def _list_users(store: UserStore) -> None:
    users = store.list()
    if not users:
        print("尚無測試帳號。")
    for name, entry in sorted(users.items()):
        state = "啟用" if entry.get("enabled", True) else "停用"
        print(f"{name:<24} {state}  {entry.get('display_name', '')}  更新：{entry.get('updated_at', '')}")


def _set_password(store: UserStore, username: str, args) -> None:
    if args.action == "passwd" and username not in store.list():
        sys.exit(f"[錯誤] 找不到帳號 {username}")
    created = store.set_password(username, read_password(), args.name or "")
    print(f"已{'新增' if created else '更新'}測試帳號 {username}")


def _set_enabled(store: UserStore, username: str, args) -> None:
    enable = args.action == "enable"
    if not store.set_enabled(username, enable):
        sys.exit(f"[錯誤] 找不到帳號 {username}")
    print(f"已{'啟用' if enable else '停用'} {username}")


def _delete_user(store: UserStore, username: str, _args) -> None:
    print(f"已刪除 {username}" if store.delete(username) else f"找不到帳號 {username}")


USER_ACTIONS = {"add": _set_password, "passwd": _set_password,
                "disable": _set_enabled, "enable": _set_enabled, "delete": _delete_user}


def user_command(config: dict, args) -> None:
    store = UserStore(config["users_file"])
    if args.action == "list":
        _list_users(store)
        return
    username = normalize(args.username or "")
    if not username:
        sys.exit("[錯誤] 帳號只能使用英數字與 . _ -，最多 64 字元。")
    USER_ACTIONS[args.action](store, username, args)


def check_command(config: dict, args) -> None:
    """模擬平台呼叫：用與 apps/accounts/ad.py 相同的格式送出驗證請求。"""
    url = args.url or f"http://127.0.0.1:{config['port']}{config['path']}"
    api_password = config["api_password"] or getpass.getpass("API 密碼：")
    b64 = lambda text: base64.b64encode(text.encode("utf-8")).decode("ascii")
    body = json.dumps({"username": b64(args.username), "password": b64(getpass.getpass("AD 密碼："))}).encode()
    request = urllib.request.Request(url, data=body, method="POST", headers={
        "Authorization": f"Basic {b64(config['api_user'] + ':' + api_password)}",
        "Content-Type": "application/json", "Accept": "application/json"})
    # 一律驗證憑證與主機名稱；測試環境的自簽憑證以 --cafile 指定信任的 CA／憑證檔
    context = ssl.create_default_context(cafile=args.cafile) if args.cafile else None
    try:
        with urllib.request.urlopen(request, timeout=10, context=context) as response:
            print(f"HTTP {response.status}：{response.read().decode('utf-8')}")
    except urllib.error.HTTPError as error:
        print(f"HTTP {error.code}：{error.read().decode('utf-8', 'replace')}")
    except urllib.error.URLError as error:
        sys.exit(f"[錯誤] 無法連線 {url}：{error.reason}")


def main() -> None:
    load_env_file()
    logging.basicConfig(level=os.getenv("AD_MOCK_LOG_LEVEL", "INFO"),
                        format="%(asctime)s %(levelname)s %(message)s", datefmt="%Y-%m-%d %H:%M:%S")
    parser = argparse.ArgumentParser(description="測試用 AD 驗證 API（與美律 AD webhook 相同介面）")
    sub = parser.add_subparsers(dest="command", required=True)
    sub.add_parser("serve", help="啟動服務")
    user = sub.add_parser("user", help="管理測試帳號")
    user.add_argument("action", choices=["add", "passwd", "disable", "enable", "delete", "list"])
    user.add_argument("username", nargs="?")
    user.add_argument("--name", help="顯示名稱（選填）")
    check = sub.add_parser("check", help="呼叫 API 確認服務與帳密")
    check.add_argument("username")
    check.add_argument("--url", help="API 完整網址（預設為本機服務）")
    check.add_argument("--cafile", help="HTTPS 使用自簽或內部 CA 憑證時，指定信任的 CA／憑證檔（仍會驗證主機名稱）")
    args = parser.parse_args()
    config = settings()
    if args.command == "serve":
        serve(config)
    elif args.command == "user":
        user_command(config, args)
    else:
        check_command(config, args)


if __name__ == "__main__":
    main()
