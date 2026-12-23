"""Negative controls for the synthetic client host. No Docker or network required."""
import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import AsyncMock, MagicMock, patch

from tools.remote.auth import authorization_url
from tools.remote.workers import Worker
from .__main__ import evaluate
from .client import Fixture, endpoint
from .oauth import (Authorization, CALLBACK, Denied, bearer, callback, discover, loopback,
                    register, scopes, token_request)

BASE = "http://localhost:9000"
ISSUER = "http://localhost:9100"
META = {"issuer": ISSUER, "authorization_endpoint": ISSUER + "/authorize",
        "token_endpoint": ISSUER + "/token", "registration_endpoint": ISSUER + "/register",
        "code_challenge_methods_supported": ["S256"], "token_endpoint_auth_methods_supported": ["none"]}


class Boundaries(unittest.TestCase):
    def test_worker_deadline_is_limited_to_referee_clients(self):
        for mode in ("--check-auth", "--check-meta"):
            command = Worker.example(b"fixture", mode).argv[-1]
            self.assertTrue(command.endswith("exec timeout -s KILL 30 /tmp/stock " + mode))
        self.assertTrue(Worker.example(b"fixture", "--client").argv[-1].endswith("exec /tmp/stock --client"))
        with self.assertRaises(ValueError):
            Worker.example(b"fixture", "--check-other")

    def test_literal_dial_only(self):
        self.assertEqual(endpoint(BASE + "/mcp"), ("http://127.0.0.1:9000", "/mcp"))
        self.assertEqual(loopback(ISSUER + "/tenant1"), "http://127.0.0.1:9100/tenant1")
        for bad in ("http://localhost:80", "http://localhost:70000", "http://localhost@example.org:8900",
                    "https://example.org", BASE + "/../admin", BASE + "?alias=1", BASE + "#fragment",
                    BASE + "/%2e%2e", "http://127.0.0.2:3000", BASE + "//other"):
            with self.assertRaises(ValueError):
                loopback(bad)
            with self.assertRaises(ValueError):
                Fixture(bad)

    def test_bearer_parser(self):
        self.assertEqual(bearer('Bearer scope="mcp:read", error_description="a, b"')["scope"], "mcp:read")
        for bad in ('Basic foo', 'Bearer scope="one", Scope="two"', 'Bearer scope="a\nb"', "Bearer scope=*"):
            with self.assertRaises(ValueError):
                bearer(bad)
        with self.assertRaises(ValueError):
            scopes(["unreviewed"])

    def test_exact_issuer_and_state(self):
        meta = dict(META, authorization_response_iss_parameter_supported=True)
        redirect = CALLBACK + "?code=ok&state=state"
        self.assertEqual(callback(redirect + "&iss=" + ISSUER, "state", meta), "ok")
        self.assertEqual(callback(redirect, "state", META), "ok")
        for value in ("", "&iss=" + ISSUER + "/", "&iss=http://localhost:9101"):
            with self.assertRaises(Denied):
                callback(redirect + value, "state", meta)
        with self.assertRaises(Denied):
            callback(redirect + "&iss=other", "state", META)
        for value in ("&state=state", "&error=no", "&iss=x&iss=x", "#x"):
            with self.assertRaises(ValueError):
                callback(redirect + value, "state", META)
        with self.assertRaises(ValueError):
            callback(redirect, "different", META)

    def test_pkce_and_token_method_separation(self):
        url, state, verifier = authorization_url(ISSUER + "/authorize", "test", CALLBACK, BASE, None)
        self.assertIn("code_challenge_method=S256", url)
        self.assertNotIn(verifier, url)
        self.assertIn(state, url)
        for method in ("none", "client_secret_basic", "client_secret_post"):
            result = token_request(("id", "example", method), BASE, "code", verifier)
            self.assertEqual("Authorization" in result["headers"], method == "client_secret_basic")
            self.assertEqual("client_secret" in result["data"], method == "client_secret_post")
            self.assertEqual(result["data"]["resource"], BASE)
            self.assertEqual(result["data"]["code_verifier"], verifier)

    def test_negative_scenario_requires_specific_refusal(self):
        client = Authorization(BASE + "/mcp", "auth/resource-mismatch")
        self.assertTrue(client.expected_denial(ExceptionGroup("group", [Denied("resource")])))
        for errors in ([TimeoutError()], [Denied("issuer")], [Denied("resource"), ValueError()]):
            self.assertFalse(client.expected_denial(ExceptionGroup("group", errors)))

    def test_referee_exit_and_child_marker(self):
        with tempfile.TemporaryDirectory() as d:
            root = Path(d)
            name = "auth/resource-mismatch"
            folder = root / (name + "-2026-12-23T00-00-00-000Z")
            folder.mkdir(parents=True)
            checks = folder / "checks.json"
            checks.write_text('[{"id":"observed","status":"SUCCESS","details":{"secret":"omit"}}]')
            marker = folder / "stdout.txt"
            marker.write_text("prism-client completed\n")
            self.assertFalse(evaluate(name, 0, root)["passed"])
            marker.write_text("prism-client denied\n")
            self.assertTrue(evaluate(name, 0, root)["passed"])
            self.assertNotIn("secret", json.dumps(evaluate(name, 0, root)))
            self.assertFalse(evaluate(name, 1, root)["passed"])
            for status in ("FAILURE", "WARNING"):
                checks.write_text(json.dumps([{"id": "observed", "status": "SUCCESS"},
                                              {"id": "other", "status": status}]))
                self.assertFalse(evaluate(name, 0, root)["passed"])
            checks.write_text('[{"id":"observed","status":"SKIPPED"}]')
            self.assertFalse(evaluate(name, 0, root)["passed"])


class Discovery(unittest.IsolatedAsyncioTestCase):
    async def test_ambiguous_call_is_never_replayed(self):
        http = MagicMock()
        http.post.return_value.__aenter__.side_effect = TimeoutError()
        grant = Authorization(BASE + "/mcp", "auth/metadata-default")
        with self.assertRaises(TimeoutError):
            async with Fixture(BASE, grant)._post(http, {"mcp-method": "tools/call"}, b"request"):
                self.fail("unexpected response")
        http.post.assert_called_once()
        self.assertFalse(http.post.call_args.kwargs["allow_redirects"])
        self.assertEqual(grant.attempts, 0)

    async def test_reject_ambiguous_challenge(self):
        http, response = MagicMock(), MagicMock()
        response.status = 401
        response.headers.getall.return_value = ['Bearer scope="mcp:read"', 'Bearer scope="mcp:admin"']
        http.post.return_value.__aenter__.return_value = response
        grant = Authorization(BASE + "/mcp", "auth/metadata-default")
        with self.assertRaises(ValueError):
            async with Fixture(BASE, grant)._post(http, {"mcp-method": "tools/list"}, b"request"):
                self.fail("unexpected response")
        http.post.assert_called_once()
        self.assertEqual(grant.attempts, 0)

    async def test_untrusted_routes(self):
        doc = {"resource": BASE + "/mcp", "authorization_servers": [ISSUER]}
        with patch("tools.referee.oauth.json_request", new_callable=AsyncMock) as fetch:
            with self.assertRaises(ValueError):
                await discover(None, BASE, {"resource_metadata": ISSUER + "/metadata"})
            fetch.assert_not_awaited()
            for bad in (dict(META, token_endpoint=BASE + "/token"), dict(META, code_challenge_methods_supported=[])):
                fetch.side_effect = [doc, bad]
                with self.assertRaises(ValueError):
                    await discover(None, BASE, {})
            fetch.side_effect = [doc, dict(META, issuer=ISSUER + "/")]
            with self.assertRaises(Denied):
                await discover(None, BASE, {})

    async def test_reject_cross_issuer_credentials(self):
        with self.assertRaises(ValueError):
            await register(None, dict(META, token_endpoint_auth_methods_supported=["client_secret_basic"]),
                           {"issuer": BASE, "client_id": "id", "client_secret": "fixture"}, False)
        with self.assertRaises(ValueError):
            await register(None, dict(META, registration_endpoint=BASE + "/register"), None, False)

    async def test_no_retry_after_repeated_scope_denial(self):
        client = Authorization(BASE + "/mcp", "auth/scope-retry-limit")
        client.token = "synthetic"
        client.attempts = 2
        with self.assertRaisesRegex(Denied, "scope-limit"):
            await client.authorize(None, 403, 'Bearer error="insufficient_scope", scope="mcp:admin"')
