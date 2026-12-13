"""Signed login sessions for the asset QR detail and inventory paths."""

from __future__ import annotations

import base64
import hashlib
import hmac
import html
import json
import os
import time
from dataclasses import dataclass
from typing import Callable
from urllib.parse import urlencode, urlsplit

from fastapi import Depends, FastAPI, Form, HTTPException, Request
from fastapi.responses import HTMLResponse, RedirectResponse

SESSION_COOKIE = "spatial_hub_session"
SESSION_TTL_SECONDS = 8 * 60 * 60
ALLOWED_ROLES = {"admin", "manager", "requester", "auditor"}


@dataclass(frozen=True)
class Principal:
    username: str
    role: str


class QrSessionAuth:
    """A small HMAC cookie session backed by explicitly configured accounts."""

    def __init__(self, secret: str | None, users_json: str | None, secure_cookie: bool) -> None:
        self._secret = secret.encode("utf-8") if secret else b""
        self._users = self._parse_users(users_json)
        self.secure_cookie = secure_cookie
        self.configured = len(self._secret) >= 32 and bool(self._users)

    @staticmethod
    def _parse_users(value: str | None) -> dict[str, tuple[str, str]]:
        if not value:
            return {}
        try:
            raw = json.loads(value)
        except (TypeError, json.JSONDecodeError):
            return {}
        if not isinstance(raw, dict):
            return {}
        users: dict[str, tuple[str, str]] = {}
        for username, item in raw.items():
            if (
                not isinstance(username, str)
                or not username.strip()
                or not isinstance(item, dict)
                or not isinstance(item.get("password"), str)
                or not item["password"]
                or item.get("role") not in ALLOWED_ROLES
            ):
                return {}
            users[username] = (item["password"], item["role"])
        return users

    @classmethod
    def from_environment(cls) -> QrSessionAuth:
        secure_cookie = os.getenv("SPATIAL_HUB_COOKIE_SECURE", "true").lower() not in {
            "0",
            "false",
            "no",
        }
        return cls(
            os.getenv("SPATIAL_HUB_SESSION_SECRET"),
            os.getenv("SPATIAL_HUB_AUTH_USERS_JSON"),
            secure_cookie,
        )

    @staticmethod
    def _encode(data: bytes) -> str:
        return base64.urlsafe_b64encode(data).decode("ascii").rstrip("=")

    @staticmethod
    def _decode(value: str) -> bytes:
        return base64.urlsafe_b64decode(value + "=" * (-len(value) % 4))

    def _sign(self, payload: str) -> str:
        digest = hmac.new(self._secret, payload.encode("ascii"), hashlib.sha256).digest()
        return self._encode(digest)

    def _session_cookie(self, username: str) -> str:
        payload = self._encode(
            json.dumps(
                {"u": username, "exp": int(time.time()) + SESSION_TTL_SECONDS},
                separators=(",", ":"),
            ).encode("utf-8")
        )
        return f"{payload}.{self._sign(payload)}"

    def _principal(self, request: Request) -> Principal | None:
        if not self.configured:
            return None
        value = request.cookies.get(SESSION_COOKIE, "")
        try:
            payload, signature = value.rsplit(".", 1)
            if not hmac.compare_digest(self._sign(payload), signature):
                return None
            data = json.loads(self._decode(payload))
            username = data["u"]
            expiry = int(data["exp"])
            account = self._users.get(username)
            if expiry <= int(time.time()) or account is None:
                return None
            return Principal(username=username, role=account[1])
        except (ValueError, KeyError, TypeError, json.JSONDecodeError):
            return None

    @staticmethod
    def _local_target(value: str | None, fallback: str = "/") -> str:
        if not value or "\\" in value or "\r" in value or "\n" in value:
            return fallback
        parsed = urlsplit(value)
        if parsed.scheme or parsed.netloc or not parsed.path.startswith("/") or parsed.path.startswith("//"):
            return fallback
        return parsed.path + (f"?{parsed.query}" if parsed.query else "")

    def require_roles(self, *roles: str, login_redirect: bool = False) -> Callable:
        allowed = frozenset(roles)

        def require_access(request: Request) -> Principal:
            if not self.configured:
                raise HTTPException(503, "QR login is not configured.")
            principal = self._principal(request)
            if principal is None:
                if login_redirect:
                    current = request.url.path
                    if request.url.query:
                        current += f"?{request.url.query}"
                    location = "/auth/login?" + urlencode(
                        {"next": self._local_target(current)}
                    )
                    raise HTTPException(303, headers={"Location": location})
                raise HTTPException(401, "Login required.", headers={"WWW-Authenticate": "Cookie"})
            if principal.role not in allowed:
                raise HTTPException(403, "Your role cannot access this resource.")
            return principal

        return require_access

    def register_routes(self, app: FastAPI) -> None:
        @app.get("/auth/me", include_in_schema=False)
        def current_user(
            principal: Principal = Depends(self.require_roles(*ALLOWED_ROLES)),
        ) -> dict[str, str]:
            return {"username": principal.username, "role": principal.role}

        @app.get("/auth/login", response_class=HTMLResponse, include_in_schema=False)
        def login_page(next: str = "/") -> HTMLResponse:
            target = html.escape(self._local_target(next), quote=True)
            return HTMLResponse(
                """<!doctype html><html lang="zh-CN"><meta charset="utf-8">
<meta name="viewport" content="width=device-width"><title>登录</title>
<link rel="icon" href="data:,">
<main><h1>空间资产中枢登录</h1><form method="post" action="/auth/login">
<input type="hidden" name="next" value=""" + f'"{target}"' + """>
<label>账号 <input name="username" autocomplete="username" required></label>
<label>密码 <input name="password" type="password" autocomplete="current-password" required></label>
<button type="submit">登录</button></form></main></html>"""
            )

        @app.post("/auth/login", response_model=None, include_in_schema=False)
        def login(
            request: Request,
            username: str = Form(),
            password: str = Form(),
            next: str = Form(default="/"),
        ) -> RedirectResponse | HTMLResponse:
            if not self.configured:
                raise HTTPException(503, "QR login is not configured.")
            account = self._users.get(username)
            if account is None or not hmac.compare_digest(
                account[0].encode("utf-8"), password.encode("utf-8")
            ):
                return HTMLResponse("账号或密码错误。", status_code=401)
            response = RedirectResponse(self._local_target(next), status_code=303)
            response.set_cookie(
                SESSION_COOKIE,
                self._session_cookie(username),
                max_age=SESSION_TTL_SECONDS,
                httponly=True,
                secure=self.secure_cookie,
                samesite="strict",
                path="/",
            )
            return response

        @app.post("/auth/logout", include_in_schema=False)
        def logout() -> RedirectResponse:
            response = RedirectResponse("/auth/login", status_code=303)
            response.delete_cookie(SESSION_COOKIE, path="/")
            return response
