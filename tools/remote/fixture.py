"""Ephemeral loopback issuer for synthetic tests only. No human consent or live accounts."""
import secrets
import ssl
import time
from contextlib import asynccontextmanager
from urllib.parse import urlencode

from aiohttp import web
from authlib.oauth2.rfc7636 import create_s256_code_challenge
from cryptography.hazmat.primitives.asymmetric import rsa
import jwt
import trustme

from . import wire
from .auth import Policy, SCOPE, session
from .server import serve
from .wire import require

CLIENT = "prism-fixture"
SUBJECT = "stock-reviewer"


class Fixture:
    def __init__(self):
        ca = trustme.CA()
        self.tls = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
        ca.issue_cert("127.0.0.1").configure_cert(self.tls)
        self.trust = ssl.SSLContext(ssl.PROTOCOL_TLS_CLIENT)
        ca.configure_trust(self.trust)
        self.key = rsa.generate_private_key(public_exponent=65537, key_size=2048)
        self.codes = {}
        self.fallback = False
        self.resource = None

    def sign(self, **overrides):
        now = int(time.time())
        payload = dict(iss=self.base, aud=self.resource, sub=SUBJECT, scope=SCOPE,
                       client_id=CLIENT, jti=secrets.token_urlsafe(24), iat=now, exp=now + 180)
        payload.update(overrides)
        return jwt.encode(payload, self.key, algorithm="RS256", headers={"typ": "at+jwt"})

    async def metadata(self, req):
        if self.fallback and req.path.endswith("authorization-server"):
            raise web.HTTPNotFound()
        return web.json_response({"issuer": self.base, "authorization_endpoint": self.base + "/authorize",
                                  "token_endpoint": self.base + "/token", "response_types_supported": ["code"],
                                  "code_challenge_methods_supported": ["S256"],
                                  "authorization_response_iss_parameter_supported": True})

    async def authorize(self, req):
        q = req.query
        expected = {"client_id": CLIENT, "resource": self.resource, "redirect_uri": self.callback,
                    "code_challenge_method": "S256", "scope": SCOPE, "response_type": "code"}
        if (len(self.codes) >= 8 or not q.get("state") or not q.get("code_challenge")
                or any(q.getall(k, []) != [v] for k, v in expected.items())):
            raise web.HTTPBadRequest()
        code = secrets.token_urlsafe(32)
        self.codes[code] = (q["code_challenge"], time.monotonic() + 15, self.resource)
        query = urlencode({"code": code, "state": q["state"], "iss": self.base})
        return web.Response(status=302, headers={"Location": self.callback + "?" + query, "Cache-Control": "no-store"})

    async def token(self, req):
        data = await req.post()
        pending = self.codes.pop(data.get("code"), None)
        if (not pending or time.monotonic() >= pending[1] or pending[2] != self.resource
                or data.get("grant_type") != "authorization_code" or data.get("resource") != self.resource
                or data.get("redirect_uri") != self.callback or data.get("client_id") != CLIENT
                or not secrets.compare_digest(pending[0], create_s256_code_challenge(data.get("code_verifier", "")))):
            raise web.HTTPBadRequest()
        return web.json_response({"access_token": self.sign(), "token_type": "Bearer", "expires_in": 180},
                                 headers={"Cache-Control": "no-store"})

    async def consent(self, login):
        url = await login.begin()
        require(url.startswith(self.base + "/authorize?"))
        async with session() as http, http.get(url, ssl=self.trust, allow_redirects=False) as res:
            require(res.status == 302)
            return res.headers["Location"]


@asynccontextmanager
async def issuer():
    example = Fixture()
    app = web.Application(client_max_size=8192)
    app.router.add_get("/.well-known/oauth-authorization-server", example.metadata)
    app.router.add_get("/.well-known/openid-configuration", example.metadata)
    app.router.add_get("/authorize", example.authorize)
    app.router.add_post("/token", example.token)
    runner = web.AppRunner(app, access_log=None, auto_decompress=False)
    await runner.setup()
    try:
        await web.TCPSite(runner, "127.0.0.1", 0, ssl_context=example.tls).start()
        example.base = "https://127.0.0.1:" + str(runner.addresses[0][1])
        example.callback = example.base + "/callback"
        example.policy = Policy(example.base, example.key.public_key(), CLIENT, SUBJECT)
        yield example
    finally:
        await runner.cleanup()


# Only the synthetic conformance profile advertises this mirror. The edge
# checks the local schema against the Rattle registration on tools/list.
CONFORMANCE_SCHEMAS = {
    "test_custom_headers": {
        "type": "object",
        "properties": {"region": {"type": "string", "x-mcp-header": "Region"}},
        "required": ["region"],
        "additionalProperties": False,
    },
}


def conformance_host(pool, *, port=0):
    """Use the same annotated catalog for the runner and manual diagnostics."""
    return serve(pool, port=port, schemas=CONFORMANCE_SCHEMAS)


MIRROR = {"type": "object", "properties": {"sku": {"type": "string", "minLength": 1,
          "maxLength": 32, "x-mcp-header": "Region"}}, "required": ["sku"], "additionalProperties": False}


def request(method="tools/call", ident=1, **fields):
    params = {"_meta": {wire.VERSION: wire.REVISION, "io.modelcontextprotocol/clientCapabilities": {}}}
    if method == "tools/call":
        params.update(name="stock.lookup", arguments={"sku": "A17"})
    params.update(fields)
    msg = {"jsonrpc": "2.0", "method": method, "params": params}
    if ident is not None:
        msg["id"] = ident
    return msg


def initial(msg):
    return {**wire.headers(msg, {}), "Content-Type": "application/json", "Accept": wire.ACCEPT}


async def one(remote, message):
    rows = [wire.decode(row) async for row in remote.exchange(wire.encode(message))]
    wire.require(len(rows) == 1)
    return rows[0]
