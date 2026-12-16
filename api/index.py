"""Vercel용 가상 대결 API. Supabase는 HTTPS로 호출합니다."""

import hashlib
import hmac
import json
import os
import secrets
from http.cookies import CookieError, SimpleCookie
from urllib.error import HTTPError, URLError
from urllib.parse import parse_qs, urlsplit
from urllib.request import Request, urlopen

from server import ApiError, Handler, clean, format_virtual_phone, password_hash


SESSION_AGE = 43200
ROUTES = {"state", "signup", "login", "logout", "queue", "cancel", "result"}


def supabase(path, method="GET", data=None):
    base = os.environ.get("SUPABASE_URL", "").rstrip("/")
    key = os.environ.get("SUPABASE_SECRET_KEY") or os.environ.get("SUPABASE_SERVICE_ROLE_KEY")
    if not base.startswith("https://") or not key:
        raise ApiError("서버의 데이터베이스 연결을 확인해 주세요.", 503)
    headers = {"apikey": key, "Content-Type": "application/json", "Prefer": "return=representation"}
    if not key.startswith("sb_secret_"):
        headers["Authorization"] = "Bearer " + key
    payload = json.dumps(data).encode() if data is not None else None
    request = Request(base + "/rest/v1/" + path, data=payload, headers=headers, method=method)
    try:
        with urlopen(request, timeout=8) as response:
            raw = response.read()
            return json.loads(raw) if raw else None
    except HTTPError as error:
        if error.code == 409:
            raise ApiError("이미 사용 중인 별명입니다.", 409) from None
        raise ApiError("데이터베이스 연결을 확인해 주세요.", 503) from None
    except (URLError, TimeoutError, ValueError):
        raise ApiError("데이터베이스 연결을 확인해 주세요.", 503) from None


def token_hash(token):
    return hashlib.sha256(token.encode()).hexdigest() if token else ""


def game_request(action, session_token, data=None):
    result = supabase("rpc/game_request", "POST", {
        "action": action, "session_token": token_hash(session_token), "data": data or {},
    })
    if result.get("error"):
        raise ApiError(result["error"], result["status"])
    return result


def start_session(user_id, old_token):
    from datetime import datetime, timedelta, timezone

    token = secrets.token_urlsafe(32)
    if old_token:
        supabase("game_sessions?token=eq." + token_hash(old_token), "DELETE")
    now = datetime.now(timezone.utc)
    # 만료된 세션을 정리하고 브라우저 쿠키에는 원본, DB에는 해시를 저장합니다.
    supabase("game_sessions?expires=lte." + now.strftime("%Y-%m-%dT%H:%M:%SZ"), "DELETE")
    supabase("game_sessions", "POST", {
        "token": token_hash(token), "user_id": user_id,
        "expires": (now + timedelta(seconds=SESSION_AGE)).isoformat(),
    })
    cookie = f"session={token}; Path=/; HttpOnly; Secure; SameSite=Strict; Max-Age={SESSION_AGE}"
    return game_request("state", token), cookie


def authenticate(action, data, old_token):
    from urllib.parse import urlencode

    name = clean(data.get("nickname"))
    password = data.get("password")
    if not 2 <= len(name) <= 24 or not isinstance(password, str) or not 10 <= len(password) <= 128:
        raise ApiError("별명은 2~24자, 비밀번호는 10~128자로 입력해 주세요.")
    if action == "signup":
        phone = format_virtual_phone(data.get("virtualPhone"))
        salt = secrets.token_bytes(16)
        account = supabase("game_accounts?select=id", "POST", {
            "nickname": name, "salt": salt.hex(), "password_hash": password_hash(password, salt).hex(),
            "virtual_phone": phone,
        })[0]
    else:
        query = urlencode({"nickname": "eq." + name, "select": "id,salt,password_hash", "limit": "1"})
        accounts = supabase("game_accounts?" + query)
        account = accounts[0] if accounts else None
        salt = bytes.fromhex(account["salt"]) if account else bytes(16)
        digest = password_hash(password, salt).hex()
        if not account or not hmac.compare_digest(account["password_hash"], digest):
            raise ApiError("별명 또는 비밀번호를 확인해 주세요.", 401)
    return start_session(account["id"], old_token)


class handler(Handler):
    def do_GET(self):
        self.cloud_request()

    def do_POST(self):
        self.cloud_request()

    def cloud_request(self):
        try:
            parsed = urlsplit(self.path)
            action = parsed.path.removeprefix("/api/")
            if action == "index":
                action = parse_qs(parsed.query).get("route", [""])[0]
            if action not in ROUTES:
                raise ApiError("요청을 찾을 수 없습니다.", 404)
            if (self.command == "GET") != (action == "state"):
                raise ApiError("지원하지 않는 요청 방식입니다.", 405)
            data = {}
            if self.command == "POST":
                if self.headers.get("Origin") != "https://" + self.headers.get("Host", ""):
                    raise ApiError("이 화면에서 다시 시도해 주세요.", 403)
                if self.headers.get_content_type() != "application/json":
                    raise ApiError("지원하지 않는 요청 형식입니다.", 415)
                data = self.read_json()
            cookie = SimpleCookie(self.headers.get("Cookie", "")).get("session")
            token = cookie.value if cookie else ""
            if action in {"signup", "login"}:
                result, new_cookie = authenticate(action, data, token)
            else:
                if action == "queue":
                    neighborhood = clean(data.get("neighborhood"))
                    if not 1 <= len(neighborhood) <= 60:
                        raise ApiError("동네 이름을 1~60자로 입력해 주세요.")
                    data = {"neighborhood": neighborhood}
                elif action == "result":
                    if type(data.get("id")) is not int or data.get("result") not in ("win", "loss"):
                        raise ApiError("대결과 결과를 다시 확인해 주세요.")
                result = game_request(action, token, data)
                new_cookie = None
                if action == "logout":
                    new_cookie = "session=; Path=/; HttpOnly; Secure; SameSite=Strict; Max-Age=0"
            self.send_json(200, result, new_cookie)
        except ApiError as error:
            self.send_json(error.status, {"error": error.message})
        except CookieError:
            self.send_json(400, {"error": "로그인 쿠키를 확인해 주세요."})
