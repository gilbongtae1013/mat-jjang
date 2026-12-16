"""Vercel용 가상 대결 API. Supabase는 HTTPS로 호출합니다."""

import json
import secrets
from http.cookies import CookieError, SimpleCookie
from urllib.error import HTTPError, URLError
from urllib.parse import parse_qs, urlsplit
from urllib.request import Request, urlopen

from server import ApiError, Handler, clean, format_virtual_phone


SESSION_AGE = 43200
ROUTES = {"state", "signup", "login", "logout", "queue", "cancel", "result"}
# 이 키는 공개용입니다. 계정과 세션은 DB 함수가 검증합니다.
SUPABASE_URL = "https://jkbcofuibnidzjccnmaq.supabase.co"
SUPABASE_PUBLISHABLE_KEY = "sb_publishable_wTKhG0wHgG11UNB1BulY4Q_xoIMlfTA"


def supabase_rpc(name, data):
    request = Request(
        SUPABASE_URL + "/rest/v1/rpc/" + name,
        data=json.dumps(data).encode(),
        headers={"apikey": SUPABASE_PUBLISHABLE_KEY, "Content-Type": "application/json"},
        method="POST",
    )
    try:
        with urlopen(request, timeout=8) as response:
            result = json.load(response)
    except (HTTPError, URLError, TimeoutError, ValueError):
        raise ApiError("데이터베이스 연결을 확인해 주세요.", 503) from None
    if not isinstance(result, dict):
        raise ApiError("데이터베이스 응답을 확인해 주세요.", 503)
    if result.get("error"):
        raise ApiError(result["error"], result["status"])
    return result


def game_request(action, session_token, data=None):
    return supabase_rpc("game_public_request", {
        "operation": action, "session_token": session_token, "input": data or {},
    })


def authenticate(action, data):
    name = clean(data.get("nickname"))
    password = data.get("password")
    if not 2 <= len(name) <= 24 or not isinstance(password, str) or not 10 <= len(password) <= 128:
        raise ApiError("별명은 2~24자, 비밀번호는 10~128자로 입력해 주세요.")
    phone = format_virtual_phone(data.get("virtualPhone")) if action == "signup" else None
    token = secrets.token_urlsafe(32)
    supabase_rpc("game_authenticate", {
        "mode": action, "player_name": name, "passphrase": password,
        "phone": phone, "session_token": token,
    })
    cookie = f"session={token}; Path=/; HttpOnly; Secure; SameSite=Strict; Max-Age={SESSION_AGE}"
    return game_request("state", token), cookie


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
                result, new_cookie = authenticate(action, data)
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
