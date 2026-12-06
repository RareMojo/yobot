"""Discord OAuth2 login and cookie sessions for the web UI.

Only the `identify` scope is requested: guild membership and voice state are read
from the bot's own cache, so the bot decides what a user may see and do.
"""
import secrets
import time
from dataclasses import dataclass, field
from typing import Optional
from urllib.parse import urlencode

import aiohttp
from aiohttp import web

DISCORD_API = "https://discord.com/api/v10"
AUTHORIZE_URL = "https://discord.com/oauth2/authorize"
SESSION_COOKIE = "yobot_session"
STATE_COOKIE = "yobot_oauth_state"
SESSION_TTL = 7 * 24 * 3600
STATE_TTL = 600


@dataclass
class WebUser:
    id: int
    name: str
    avatar: Optional[str]
    expires: float = field(default_factory=lambda: time.time() + SESSION_TTL)

    def to_json(self) -> dict:
        avatar_url = (f"https://cdn.discordapp.com/avatars/{self.id}/{self.avatar}.png?size=64"
                      if self.avatar else None)
        return {"id": str(self.id), "name": self.name, "avatar": avatar_url}


class SessionStore:
    """In-memory sessions: a restart of the bot means logging in again."""

    def __init__(self):
        self._sessions: dict[str, WebUser] = {}

    def create(self, user: WebUser) -> str:
        self._prune()
        session_id = secrets.token_urlsafe(32)
        self._sessions[session_id] = user
        return session_id

    def get(self, session_id: Optional[str]) -> Optional[WebUser]:
        if not session_id:
            return None
        user = self._sessions.get(session_id)
        if user is None or user.expires < time.time():
            self._sessions.pop(session_id, None)
            return None
        return user

    def delete(self, session_id: Optional[str]) -> None:
        if session_id:
            self._sessions.pop(session_id, None)

    def _prune(self) -> None:
        now = time.time()
        for sid in [sid for sid, user in self._sessions.items() if user.expires < now]:
            del self._sessions[sid]


class DiscordOAuth:
    """The authorization-code flow against Discord."""

    def __init__(self, client_id_getter, client_secret: str, public_url: str):
        self._client_id_getter = client_id_getter  # the application id is only known after login
        self.client_secret = client_secret
        self.public_url = public_url.rstrip("/")
        self.redirect_uri = f"{self.public_url}/auth/callback"
        self.secure_cookies = self.public_url.startswith("https://")

    @property
    def client_id(self) -> Optional[int]:
        return self._client_id_getter()

    def authorize_url(self, state: str) -> str:
        params = {"client_id": self.client_id, "redirect_uri": self.redirect_uri,
                  "response_type": "code", "scope": "identify", "state": state, "prompt": "none"}
        return f"{AUTHORIZE_URL}?{urlencode(params)}"

    async def fetch_user(self, code: str) -> WebUser:
        """Exchanges the code for a token and returns who logged in. Raises on failure."""
        data = {"client_id": str(self.client_id), "client_secret": self.client_secret,
                "grant_type": "authorization_code", "code": code, "redirect_uri": self.redirect_uri}
        timeout = aiohttp.ClientTimeout(total=15)
        async with aiohttp.ClientSession(timeout=timeout) as http:
            async with http.post(f"{DISCORD_API}/oauth2/token", data=data) as resp:
                if resp.status != 200:
                    raise web.HTTPBadRequest(text="Discord rejected the login.")
                token = (await resp.json())["access_token"]
            async with http.get(f"{DISCORD_API}/users/@me",
                                headers={"Authorization": f"Bearer {token}"}) as resp:
                if resp.status != 200:
                    raise web.HTTPBadRequest(text="Could not read the Discord user.")
                me = await resp.json()
        return WebUser(id=int(me["id"]), name=me.get("global_name") or me["username"], avatar=me.get("avatar"))


def set_cookie(response: web.StreamResponse, name: str, value: str, max_age: int, secure: bool) -> None:
    response.set_cookie(name, value, max_age=max_age, httponly=True, samesite="Lax", secure=secure, path="/")
