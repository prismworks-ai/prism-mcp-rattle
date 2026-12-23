"""One isolated scenario. The Rattle process owns every MCP request and reply."""
import asyncio
import os
import re
import sys
from contextlib import asynccontextmanager
from pathlib import Path

from tools import launch
from tools.remote import wire
from tools.remote.client import Remote
from tools.remote.workers import Worker

PROFILES = {
    "tools_call": "--check-add",
    "request-metadata": "--check-meta",
    "sep-2322-client-request-state": "--check-rounds",
    "http-standard-headers": "--check-headers",
    "http-custom-headers": "--check-custom",
    "http-invalid-tool-headers": "--check-invalid",
    "json-schema-ref-no-deref": "--check-offline",
}


def endpoint(url):
    match = re.fullmatch(r"http://(?:localhost|127\.0\.0\.1):([1-9]\d{0,4})(/mcp|/)?", url, re.ASCII)
    wire.require(match and 1024 <= int(match[1]) <= 65535)
    return "http://127.0.0.1:" + match[1], match[2] or "/"


class Fixture(Remote):
    def __init__(self, url, grant=None):
        base, self.path = endpoint(url)
        super().__init__(base)
        self.grant = grant
        self.completed = []

    @asynccontextmanager
    async def _post(self, http, headers, raw):
        # Only the referee's two synthetic operations can be challenged.
        method = headers["mcp-method"]
        for attempt in range(3):
            values = headers.copy()
            if self.grant and self.grant.token:
                values["Authorization"] = "Bearer " + self.grant.token
            async with http.post(self.base + self.path, headers=values, data=raw, allow_redirects=False) as res:
                if not self.grant or res.status not in (401, 403):
                    yield res
                    self.completed.append(method)
                    return
                wire.require(method in ("tools/list", "tools/call"))
                challenge = res.headers.getall("WWW-Authenticate", [])
                wire.require(len(challenge) == 1)
                status = res.status
            await self.grant.authorize(http, status, challenge[0])
        raise ValueError("Too many challenges")


async def exercise(binary, url, scenario):
    grant = None
    if scenario in PROFILES:
        mode = PROFILES[scenario]
    else:
        from .oauth import Authorization
        mode = "--check-auth"
        grant = Authorization(url, scenario)
    remote = Fixture(url, grant)
    worker = Worker.example(binary, mode)
    try:
        async with asyncio.timeout(25):
            await remote.bridge(worker)
    except ExceptionGroup as errors:
        if grant is None or not grant.expected_denial(errors) or worker.process.returncode != 1:
            raise
        return "denied"
    wire.require(remote.completed and remote.completed[0] == "tools/list")
    if grant:
        wire.require(not grant.denial and remote.completed == ["tools/list", "tools/call"])
    return "completed"


def main():
    wire.require(os.environ["MCP_CONFORMANCE_PROTOCOL_VERSION"] == wire.REVISION)
    scenario = os.environ["MCP_CONFORMANCE_SCENARIO"]
    wire.require(scenario == os.environ["PRISM_REFEREE_SCENARIO"])
    binary = launch.checked_files(Path(os.environ["PRISM_REFEREE_RUNTIME"]).resolve())[launch.BINARY]
    result = asyncio.run(exercise(binary, sys.argv[1], scenario))
    print("prism-client", result)


if __name__ == "__main__":
    main()
