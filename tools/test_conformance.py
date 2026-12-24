"""Server referee accounting and pool pressure controls. No Docker or Node needed."""
import asyncio
import json
import math
import tempfile
import time
import unittest
from pathlib import Path

from .conformance import HEADER_PROBE, PROBES, SCHEMA_PROBE, healthy, probe_passed, read_checks
from .remote import wire
from .remote.fixture import request
from .remote.workers import Busy, Pool, Replicas, Stale


class TaskRelay(unittest.IsolatedAsyncioTestCase):
    async def test_expired_token_preserves_empty_unauthorized_response(self):
        from .remote.auth import session
        from .remote.fixture import issuer
        from .remote.server import serve
        from .task_conformance import relay
        pool = Pool(lambda _: self.fail("denied request reached worker"))
        async with issuer() as mock, serve(pool, tls=mock.tls, policy=mock.policy) as base:
            mock.resource = base + "/mcp"
            token = mock.sign(exp=int(time.time()) - 60)
            async with session() as http, relay(mock, token) as url:
                async with http.post(url) as res:
                    self.assertEqual(res.status, 401)
                    self.assertEqual(await res.read(), b"")
                    self.assertEqual(res.headers["Cache-Control"], "no-store")
                    self.assertNotIn("WWW-Authenticate", res.headers)


    async def test_only_local_uncredentialed_posts_at_issued_path(self):
        from .remote.auth import session
        from .task_conformance import relay
        # No upstream configured. None of these requests may reach one.
        async with session() as http, relay(None, "synthetic") as url:
            for headers in ({"Host": "example.invalid"}, {"Origin": "https://example.invalid"},
                            {"Authorization": "Bearer external"}, {"Content-Encoding": "gzip"}):
                async with http.post(url, headers=headers) as res:
                    self.assertEqual(res.status, 403)
            async with http.post(url + "?query") as res:
                self.assertEqual(res.status, 403)
            async with http.post(url + "/extra") as res:
                self.assertEqual(res.status, 404)
            async with http.get(url) as res:
                self.assertEqual(res.status, 405)


class TaskChallenges(unittest.TestCase):
    def test_task_results_require_all_reviewed_checks(self):
        from .task_conformance import EXPECTED, passed
        for name, ids in EXPECTED.items():
            checks = [{"id": key, "status": "SUCCESS"} for key in ids | {"wire-schema-valid"}]
            def valid(rows):
                return passed(name, {"checks": {name: rows}, "exit": 0, "pool": {}})
            self.assertTrue(valid(checks))
            self.assertFalse(valid(checks[1:]))
            self.assertFalse(valid(checks + checks[:1]))
            self.assertFalse(valid([*checks[1:], checks[1]]))
            self.assertFalse(valid([*checks[1:], dict(checks[0], status="SKIPPED")]))

    def test_only_issued_bound_challenge_can_queue_a_greeting(self):
        from .compat.tasks import CAPS, PROFILE
        from .task_conformance import Fixture
        host = Fixture(None, None)
        def call(**fields):
            msg = request(name="test_tool_with_task", arguments={}, **fields)
            msg["params"]["_meta"][CAPS] = {"elicitation": {}, "extensions": PROFILE}
            return msg
        answers = {"user_name": {"action": "accept", "content": {"name": "Lin"}}}
        first = host.prepare(call())["result"]
        self.assertNotIn("taskId", first)
        retry = call(requestState=first["requestState"], inputResponses=answers)
        changed = call(requestState=first["requestState"], inputResponses=answers)
        changed["params"]["_meta"][CAPS]["roots"] = {}
        for invalid in [call(inputResponses=answers), changed, call(requestState="forged", inputResponses=answers)]:
            with self.assertRaises((ValueError, KeyError)):
                host.prepare(invalid)
        params = host.prepare(retry)["params"]
        self.assertEqual(params["arguments"], {"name": "Lin"})
        self.assertEqual(set(params), {"arguments", "name", "_meta"})
        with self.assertRaises(KeyError):
            host.prepare(retry)


class Results(unittest.TestCase):
    def test_require_exact_results(self):
        with tempfile.TemporaryDirectory() as d:
            root = Path(d)
            first = root / "server-tools-list-2026-12-22T00-00-00-000Z"
            first.mkdir()
            file = first / "checks.json"
            for bad in ([], [{"id": "test", "status": "UNKNOWN"}]):
                file.write_text(json.dumps(bad))
                with self.assertRaises(ValueError):
                    read_checks(root, ["tools-list"])
            file.write_text('[{"id":"test","status":"SUCCESS","details":{"secret":"omit"}}]')
            result = read_checks(root, ["tools-list"])
            self.assertEqual(result, {"tools-list": [{"id": "test", "status": "SUCCESS"}]})
            with self.assertRaises(ValueError):
                read_checks(root, ["tools-list", "missing"])
            second = root / "server-tools-list-2026-12-22T00-00-01-000Z"
            second.mkdir()
            (second / "checks.json").write_bytes(file.read_bytes())
            with self.assertRaises(ValueError):
                read_checks(root, ["tools-list"])

    def test_keyword_ids_are_limited_to_the_schema_probe(self):
        with tempfile.TemporaryDirectory() as d:
            root = Path(d)
            folder = root / f"server-{SCHEMA_PROBE}-2026-12-23T00-00-00-000Z"
            folder.mkdir()
            path = folder / "checks.json"
            for keyword in ("$schema", "$defs"):
                check = {"id": f"{SCHEMA_PROBE}-{keyword}", "status": "SUCCESS"}
                path.write_text(json.dumps([check]))
                self.assertEqual(read_checks(root, [SCHEMA_PROBE])[SCHEMA_PROBE], [check])
            for bad in ("json-schema-2020-12-$other", "$defs", "ok\n", "../escape"):
                path.write_text(json.dumps([{"id": bad, "status": "SUCCESS"}]))
                with self.assertRaises(ValueError):
                    read_checks(root, [SCHEMA_PROBE])
            path.write_text(json.dumps([check]))
            folder.rename(root / "server-tools-list-2026-12-23T00-00-00-000Z")
            with self.assertRaises(ValueError):
                read_checks(root, ["tools-list"])

    def test_unscored_probe_needs_every_case(self):
        for name, count in ((SCHEMA_PROBE, 8), (HEADER_PROBE, 10)):
            rows = [{"id": ident, "status": "SUCCESS"} for ident in PROBES[name].elements()]
            self.assertEqual(len(rows), count)
            result = {"checks": {name: rows}}
            self.assertTrue(probe_passed(result, name))
            for status in ("SKIPPED", "FAILURE", "WARNING"):
                rows[0]["status"] = status
                self.assertFalse(probe_passed(result, name))
            rows[0]["status"] = "SUCCESS"
            rows.pop(1)
            self.assertFalse(probe_passed(result, name))
            rows.append(rows[0])
            self.assertFalse(probe_passed(result, name))

    def test_never_pass_on_saturation_or_skips_alone(self):
        result = {"exit": 0, "pool": {}, "checks": {"test": [{"status": "SKIPPED"}]}}
        self.assertFalse(healthy(result, ["test"]))
        result["checks"]["test"].append({"status": "SUCCESS"})
        self.assertTrue(healthy(result, ["test"]))
        self.assertFalse(healthy(dict(result, exit=1), ["test"]))
        self.assertFalse(healthy(dict(result, pool={"busy": 1}), ["test"]))
        result["checks"]["test"].append({"status": "FAILURE"})
        self.assertFalse(healthy(result, ["test"]))

    def test_logs_require_level(self):
        msg = {"jsonrpc": "2.0", "method": "notifications/message", "params": {"level": "info", "data": "ok"}}
        req = request()
        for level in (None, "invalid", "warning"):
            if level:
                req["params"]["_meta"]["io.modelcontextprotocol/logLevel"] = level
            with self.assertRaises(ValueError):
                wire.terminal(msg, req)
        req["params"]["_meta"]["io.modelcontextprotocol/logLevel"] = "debug"
        self.assertFalse(wire.terminal(msg, req))


class Child:
    def __init__(self, counts):
        self.closing = asyncio.Event()
        self.release = asyncio.Event()
        self.release.set()
        self.closed = False

    async def start(self):
        pass

    async def close(self):
        self.closing.set()
        await self.release.wait()
        self.closed = True


async def call(pool, *, params=None, outcome=None, expires=math.inf):
    async with pool.lease({"params": params or {}}, expires) as (worker, result):
        result.update(outcome or {})
        return worker


class Pressure(unittest.IsolatedAsyncioTestCase):
    def pool(self, capacity=1, reserve=0):
        pool = Pool(Child, capacity, continuation_slots=reserve)
        self.addAsyncCleanup(pool.close)
        return pool

    async def test_oldest_cursor_only(self):
        pool = self.pool(3)
        paused = await call(pool, outcome={"requestState": "state"})
        oldest = await call(pool, outcome={"nextCursor": "old"})
        newer = await call(pool, outcome={"nextCursor": "new"})
        await call(pool)
        self.assertTrue(oldest.closed)
        with self.assertRaises(Stale):
            await call(pool, params={"cursor": "old"})
        self.assertIs(await call(pool, params={"requestState": "state"}), paused)
        self.assertIs(await call(pool, params={"cursor": "new"}), newer)
        self.assertEqual(pool.counts["reclaimed_cursors"], 1)
        self.assertEqual(pool.counts["peak_live"], 3)

    async def test_active_and_held_limits(self):
        with self.assertRaises(ValueError):
            Pool(Child, 4, continuation_slots=5)
        pool = self.pool(reserve=1)
        owner = await call(pool, outcome={"requestState": "a"})
        async with pool.lease(request(), math.inf) as (_, result):
            with self.assertRaises(Busy):
                await call(pool, params={"requestState": "a"})
            with self.assertRaises(Busy):
                await call(pool)
            result["requestState"] = "b"
        with self.assertRaises(Busy):
            await call(pool)
        self.assertIs(await call(pool, params={"requestState": "a"}), owner)
        with self.assertRaises(Stale):
            await call(pool, params={"requestState": "a"})
        self.assertEqual(pool.counts["peak_active"], 1)
        self.assertEqual(pool.counts["peak_held"], 2)

    async def test_cancel_during_reclaim(self):
        pool = self.pool()
        old = await call(pool, outcome={"nextCursor": "a"})
        old.release.clear()
        try:
            pending = asyncio.create_task(call(pool))
            await asyncio.wait_for(old.closing.wait(), 1)
            with self.assertRaises(Busy):
                await call(pool)
            with self.assertRaises(Stale):
                await call(pool, params={"cursor": "a"})
            pending.cancel()
            with self.assertRaises(asyncio.CancelledError):
                await pending
            self.assertEqual(pool.counts["started"], 1)
            self.assertFalse(pool.waiting)
        finally:
            old.release.set()
        await call(pool)
        self.assertTrue(old.closed)
        self.assertEqual(pool.counts["peak_live"], 1)

    async def test_expiry_and_drain(self):
        pool = self.pool()
        old = await call(pool, outcome={"nextCursor": "a"})
        with self.assertRaises(Stale):
            await call(pool, expires=time.time() - 1)
        self.assertFalse(old.closed)
        old.release.clear()
        pending = asyncio.create_task(call(pool))
        try:
            await asyncio.wait_for(old.closing.wait(), 1)
            closing = asyncio.create_task(pool.close())
            await asyncio.sleep(0)
        finally:
            old.release.set()
        await closing
        with self.assertRaises(Busy):
            await pending
        self.assertFalse(pool.live)
        self.assertEqual(pool.counts["started"], 1)

    async def test_prefer_free_replica_and_preserve_affinity(self):
        a, b = self.pool(), self.pool()
        pair = Replicas(a, b)
        first = await call(a, outcome={"nextCursor": "a"})
        await call(pair, outcome={"requestState": "b"})
        self.assertEqual(a.counts["reclaimed_cursors"], 0)
        self.assertIs(await call(pair, params={"cursor": "a"}), first)
        await call(pair)
        self.assertIn(("requestState", "b"), b.held)
