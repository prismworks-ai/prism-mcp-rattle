"""Single-resource, pre-registered public client and pinned resource server."""
import asyncio
import re
import secrets
import ssl
import time
from dataclasses import dataclass
from urllib.parse import parse_qsl, urlsplit

import aiohttp
from authlib.oauth2.client import OAuth2Client
import jwt

from .wire import decode, require, unique

PRM = "/.well-known/oauth-protected-resource/mcp"
SCOPE = "stock.read"


def origin(url, *, plain=False):
    parsed = urlsplit(url)
    require(parsed.hostname == "127.0.0.1" and parsed.port and
            (parsed.scheme == "https" or (plain and parsed.scheme == "http")))
    root = f"{parsed.scheme}://127.0.0.1:{parsed.port}"
    require(url == root)
    return root


def session():
    return aiohttp.ClientSession(trust_env=False, cookie_jar=aiohttp.DummyCookieJar(),
                                 auto_decompress=False, headers={"Accept-Encoding": "identity"},
                                 timeout=aiohttp.ClientTimeout(total=30, connect=5, sock_read=15))


async def body(response, limit):
    require(not response.headers.getall("Content-Encoding", []))
    data = bytearray()
    async for chunk in response.content.iter_chunked(16384):
        require(len(data) + len(chunk) <= limit)
        data.extend(chunk)
    return bytes(data)


@dataclass(frozen=True)
class Policy:
    issuer: str
    public_key: object
    client_id: str
    subject: str

    def __post_init__(self):
        origin(self.issuer)
        require(self.client_id and self.subject)

    def metadata(self, resource):
        return {"resource": resource, "authorization_servers": [self.issuer],
                "scopes_supported": [SCOPE], "bearer_methods_supported": ["header"]}

    def verify(self, auth, resource):
        """One synthetic issuer/subject/client maps to one fixed Rattle principal."""
        if len(auth) != 1 or not re.fullmatch(r"(?i:Bearer) [A-Za-z0-9._-]{1,6000}", auth[0]):
            return 401, 0
        try:
            token = jwt.decode_complete(auth[0][7:], self.public_key, algorithms=["RS256"],
                                        audience=resource, issuer=self.issuer,
                                        options={"strict_aud": True, "require": [
                                            "exp", "iat", "sub", "aud", "iss", "client_id", "jti"]})
            claims = token["payload"]
            require(token["header"].get("typ") == "at+jwt" and not token["header"].get("crit"))
            require(type(claims["exp"]) is int and type(claims["iat"]) is int)
            require(claims["sub"] == self.subject and claims["client_id"] == self.client_id)
            scope = claims.get("scope", "")
            if not isinstance(scope, str) or SCOPE not in scope.split(" "):
                return 403, 0
            return 200, claims["exp"]
        except (jwt.PyJWTError, ValueError, TypeError, OverflowError):
            return 401, 0


def authorization_url(endpoint, client_id, callback, resource, scope):
    """Build a fresh S256 transaction after the host has validated its endpoints."""
    client = OAuth2Client(None, client_id=client_id, redirect_uri=callback,
                          scope=scope, code_challenge_method="S256", token_endpoint_auth_method="none")
    verifier = secrets.token_urlsafe(48)
    url, state = client.create_authorization_url(endpoint, resource=resource, code_verifier=verifier,
                                                 state=secrets.token_urlsafe(32))
    return url, state, verifier


def callback_fields(redirect, callback, state):
    require(len(redirect) <= 8192)
    prefix, _, query = redirect.partition("?")
    require(prefix == callback and "#" not in query)
    fields = unique(parse_qsl(query, keep_blank_values=True, strict_parsing=True, max_num_fields=8))
    require("error" not in fields and fields.get("code"))
    require(secrets.compare_digest(fields.get("state", "").encode(), state.encode()))
    return fields


class Login:
    """Host supplies trusted pins and mediates browser consent. Never follow a peer URL."""
    def __init__(self, base, issuer, tls, client_id, callback):
        self.base, self.issuer = origin(base), origin(issuer)
        self.resource = base + "/mcp"
        require(isinstance(tls, ssl.SSLContext) and tls.check_hostname and tls.verify_mode == ssl.CERT_REQUIRED)
        require(callback == origin(callback.removesuffix("/callback")) + "/callback" and client_id)
        self.tls, self.callback, self.client_id = tls, callback, client_id
        self.pending = None

    async def begin(self):
        require(self.pending is None)
        async with session() as http, asyncio.timeout(10):
            async def get(url, fallback=False):
                async with http.get(url, ssl=self.tls, allow_redirects=False) as res:
                    if res.status == 404 and fallback:
                        return None
                    require(res.status == 200 and res.content_type == "application/json")
                    return decode(await body(res, 65536))

            doc = await get(self.base + PRM)
            require(doc.get("resource") == self.resource and doc.get("authorization_servers") == [self.issuer])
            meta = await get(self.issuer + "/.well-known/oauth-authorization-server", True)
            if meta is None:
                meta = await get(self.issuer + "/.well-known/openid-configuration")
            require(meta.get("issuer") == self.issuer and
                    meta.get("authorization_endpoint") == self.issuer + "/authorize" and
                    meta.get("token_endpoint") == self.issuer + "/token" and
                    meta.get("authorization_response_iss_parameter_supported") is True and
                    isinstance(meta.get("code_challenge_methods_supported"), list) and
                    "S256" in meta["code_challenge_methods_supported"])
        url, state, verifier = authorization_url(meta["authorization_endpoint"], self.client_id,
                                                 self.callback, self.resource, SCOPE)
        self.pending = (state, verifier, self.issuer, time.monotonic() + 120)
        return url

    async def finish(self, redirect):
        pending, self.pending = self.pending, None
        require(pending and time.monotonic() < pending[3])
        fields = callback_fields(redirect, self.callback, pending[0])
        require(fields.get("iss") == pending[2] == self.issuer)
        form = {"grant_type": "authorization_code", "code": fields["code"], "redirect_uri": self.callback,
                "client_id": self.client_id, "resource": self.resource, "code_verifier": pending[1]}
        async with session() as http:
            async with http.post(self.issuer + "/token", ssl=self.tls, data=form, allow_redirects=False) as res:
                require(res.status == 200 and res.content_type == "application/json")
                reply = decode(await body(res, 65536))
                token = reply.get("access_token")
                require(reply.get("token_type") in ("Bearer", "bearer") and isinstance(token, str)
                        and re.fullmatch("[A-Za-z0-9._-]{1,6000}", token))
                return token
