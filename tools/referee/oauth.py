"""Synthetic OAuth host for the local referee only. Never follow redirects or resolve peer hosts."""
import base64
import os
import re
from urllib.parse import quote_plus

from tools.remote.auth import authorization_url, body, callback_fields
from tools.remote.wire import decode, require, unique

CALLBACK = "http://127.0.0.1:3000/callback"  # compared as text, never contacted
CIMD = "https://conformance-test.local/client-metadata.json"  # opaque fixture identifier
PRM = "/.well-known/oauth-protected-resource"
DENIALS = {
    "auth/resource-mismatch": "resource",
    "auth/iss-supported-missing": "missing-issuer",
    "auth/iss-wrong-issuer": "issuer",
    "auth/iss-normalized": "issuer",
    "auth/iss-unexpected": "issuer",
    "auth/metadata-issuer-mismatch": "metadata-issuer",
    "auth/scope-retry-limit": "scope-limit",
}


class Denied(Exception):
    """Distinguish intentional protocol refusal from transport failure."""


def loopback(url):
    # The referee advertises localhost. Dial a literal address without DNS.
    match = re.fullmatch(r"http://(localhost|127\.0\.0\.1):([1-9]\d{0,4})(/[A-Za-z0-9._/-]+)?", url, re.ASCII)
    require(match and 1024 <= int(match[2]) <= 65535)
    path = match[3] or ""
    require(not any(p in (".", "..") for p in path.split("/")) and "//" not in path)
    return "http://127.0.0.1:" + match[2] + path


def bearer(raw):
    scheme, _, params = raw.partition(" ")
    require(len(raw) <= 8192 and scheme.lower() == "bearer")
    # The synthetic issuer only emits quoted string parameters.
    pairs = []
    while params:
        m = re.match(r'([A-Za-z_]+)="([^"\\\r\n]*)"(?:, *|$)', params)
        require(m)
        pairs.append((m[1].lower(), m[2]))
        params = params[m.end():]
    return unique(pairs)


def scopes(values):
    require(isinstance(values, list) and len(values) <= 16)
    require(all(v in ("mcp:basic", "mcp:read", "mcp:write", "mcp:profile", "mcp:admin", "offline_access")
                for v in values))
    return set(values)


async def json_request(http, url, *, optional=False, **kwargs):
    async with http.request("POST" if kwargs else "GET", loopback(url),
                            allow_redirects=False, **kwargs) as res:
        if optional and res.status == 404:
            return None
        require(res.status in (200, 201) and res.content_type == "application/json")
        return decode(await body(res, 65536))


async def discover(http, base, challenge):
    hinted = challenge.get("resource_metadata")
    paths = [base + PRM + "/mcp", base + PRM]
    if hinted is not None:
        require(hinted in paths + [base + "/custom/metadata/location.json"])
        paths = [hinted]
    for location in paths:
        doc = await json_request(http, location, optional=True)
        if doc is not None:
            break
    require(doc is not None)
    if doc.get("resource") != (base if location == base + PRM else base + "/mcp"):
        raise Denied("resource")
    servers = doc.get("authorization_servers")
    require(isinstance(servers, list) and len(servers) == 1)
    issuer = servers[0]
    loopback(issuer)
    root = issuer.removesuffix("/tenant1")
    require(root.count("/") == 2)
    prefix = issuer[len(root):]
    for url in dict.fromkeys((root + "/.well-known/oauth-authorization-server" + prefix,
                              root + "/.well-known/openid-configuration" + prefix,
                              issuer + "/.well-known/openid-configuration")):
        meta = await json_request(http, url, optional=True)
        if meta is not None:
            break
    require(meta is not None)
    if meta.get("issuer") != issuer:
        raise Denied("metadata-issuer")
    for route, key in (("authorize", "authorization_endpoint"), ("token", "token_endpoint")):
        require(meta.get(key) == issuer + "/" + route)
    require(isinstance(meta.get("code_challenge_methods_supported"), list)
            and "S256" in meta["code_challenge_methods_supported"]
            and type(meta.get("authorization_response_iss_parameter_supported", False)) is bool)
    return doc, meta


async def register(http, meta, context, offline):
    issuer = meta["issuer"]
    methods = meta["token_endpoint_auth_methods_supported"]
    require(isinstance(methods, list))
    method = next((v for v in ("none", "client_secret_basic", "client_secret_post") if v in methods), None)
    require(method)
    if context is not None:
        require(context["issuer"] == issuer and method == "client_secret_basic")
        result = context
    elif meta.get("client_id_metadata_document_supported") is True and not offline:
        require(method == "none")
        return CIMD, None, method
    else:
        require(meta.get("registration_endpoint") == issuer + "/register")
        registration = {"client_name": "Prism local test", "application_type": "native",
                        "grant_types": ["authorization_code"] + (["refresh_token"] if offline else []),
                        "response_types": ["code"], "redirect_uris": [CALLBACK],
                        "token_endpoint_auth_method": method}
        result = await json_request(http, issuer + "/register", json=registration)
        require(result.get("token_endpoint_auth_method", method) == method
                and result.get("redirect_uris") == [CALLBACK])
    client_id = result["client_id"]
    secret = result.get("client_secret") if method != "none" else None
    require(isinstance(client_id, str) and 0 < len(client_id) <= 512)
    require(method == "none" or (isinstance(secret, str) and 0 < len(secret) <= 512))
    return client_id, secret, method


def callback(redirect, state, meta):
    fields = callback_fields(redirect, CALLBACK, state)
    if meta.get("authorization_response_iss_parameter_supported") and "iss" not in fields:
        raise Denied("missing-issuer")
    if "iss" in fields and fields["iss"] != meta["issuer"]:
        raise Denied("issuer")
    return fields["code"]


def token_request(credentials, resource, code, verifier):
    client_id, secret, method = credentials
    form = {"grant_type": "authorization_code", "code": code, "redirect_uri": CALLBACK,
            "resource": resource, "code_verifier": verifier}
    headers = {}
    if method == "client_secret_basic":
        raw = (quote_plus(client_id) + ":" + quote_plus(secret)).encode()
        headers["Authorization"] = "Basic " + base64.b64encode(raw).decode()
    else:
        require(method in ("none", "client_secret_post"))
        form["client_id"] = client_id
        if method == "client_secret_post":
            form["client_secret"] = secret
    return {"data": form, "headers": headers}


class Authorization:
    """One local scenario, no credential cache shared between issuers or processes."""
    def __init__(self, url, scenario):
        require(url.endswith("/mcp") and url.count("/") == 3 and scenario.startswith("auth/"))
        loopback(url)
        self.base = url.removesuffix("/mcp")
        self.denial = DENIALS.get(scenario)
        self.context = None
        if scenario == "auth/pre-registration":
            self.context = decode(os.environ.pop("MCP_CONFORMANCE_CONTEXT").encode())
            require(self.context["name"] == scenario)
        self.issuer = self.token = self.credentials = None
        self.granted = set()
        self.attempts = 0

    def expected_denial(self, errors):
        return (len(errors.exceptions) == 1 and isinstance(errors.exceptions[0], Denied)
                and errors.exceptions[0].args == (self.denial,))

    async def authorize(self, http, status, raw):
        challenge = bearer(raw)
        if status == 403:
            require(self.token and challenge.get("error") == "insufficient_scope" and challenge.get("scope"))
            if self.attempts >= 2:
                raise Denied("scope-limit")
        else:
            require(status == 401 and self.attempts < 2)
        self.token = None
        doc, meta = await discover(http, self.base, challenge)
        if self.issuer != meta["issuer"]:
            self.credentials = None
            self.granted.clear()
            self.issuer = meta["issuer"]
        offline = "offline_access" in scopes(meta.get("scopes_supported", []))
        requested = scopes(challenge["scope"].split() if challenge.get("scope")
                           else doc.get("scopes_supported", []))
        if status == 403:
            requested |= self.granted
        if offline:
            requested.add("offline_access")
        else:
            requested.discard("offline_access")
        if not self.credentials:
            self.credentials = await register(http, meta, self.context, offline)
        self.attempts += 1
        url, state, verifier = authorization_url(loopback(meta["authorization_endpoint"]), self.credentials[0],
                                                 CALLBACK, doc["resource"], " ".join(sorted(requested)) or None)
        async with http.get(url, allow_redirects=False) as res:
            require(res.status == 302 and len(res.headers.getall("Location", [])) == 1)
            code = callback(res.headers["Location"], state, meta)
        payload = token_request(self.credentials, doc["resource"], code, verifier)
        reply = await json_request(http, meta["token_endpoint"], **payload)
        token = reply.get("access_token")
        require(reply.get("token_type") == "Bearer" and isinstance(token, str)
                and re.fullmatch(r"[A-Za-z0-9._-]{1,6000}", token))
        self.granted = scopes(reply["scope"].split()) if "scope" in reply else requested
        self.token = token
