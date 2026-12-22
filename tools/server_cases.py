"""Replay real stdio frames. Compare handler stderr separately from protocol stdout."""
import json
from typing import NamedTuple

from protocol_cases import message
from wire_cases import compact


class Case(NamedTuple):
    mode: str
    frames: list
    replies: list
    entries: int
    stopped: bool = False
    target: str = ""

    def observations(self):
        if self.target:
            return f"entry 1 {self.target}\n" * self.entries
        return "stock-handler-entry\n" * self.entries + "stock-handler-stopped\n" * self.stopped


def cases(fixtures):
    rows = json.loads(fixtures)
    by_name = {row["label"]: row for row in rows}
    for row in rows:
        mode = "hidden" if row["policy"] == "deny" else "test"
        yield Case(mode, [row["request"]], [row["expected"]], row["handlerEntries"])
    listing = by_name["list"]
    hidden = json.loads(compact(listing["expected"]))
    hidden["result"]["tools"] = []
    yield Case("hidden", [listing["request"]], [hidden], 0)
    valid = by_name["valid"]
    discover = by_name["discover"]
    yield Case("plain", [discover["request"], listing["request"], valid["request"]],
               [discover["expected"], listing["expected"], valid["expected"]], 0)
    invalid = by_name["invalid-argument"]
    wrong = json.loads(compact(valid["request"]))
    wrong["params"]["arguments"]["sku"] = "A18"
    yield Case("test", [wrong], [dict(by_name["hidden"]["expected"], id=wrong["id"])], 0)
    yield Case("hidden", [invalid["request"]], [dict(by_name["hidden"]["expected"], id=4)], 0)
    # Run each destination in a fresh process with a host-assigned attempt of 1.
    # The schemas coincide, so both the value and handler identity must match.
    for name, sku, units in [
        ("stock.lookup", "A17", 7), ("stock.reserved", "A17", 2),
        ("stock.reserved", "B42", 1), ("stock.lookup", "B42", None),
        ("stock.reserved", "A18", None), ("stock.lookup", 17, None),
        ("stock.reserved", 17, None),
    ]:
        request = json.loads(compact(valid["request"]))
        request["params"].update(name=name, arguments={"sku": sku})
        if units is None:
            denial = invalid if isinstance(sku, int) else by_name["hidden"]
            reply = dict(denial["expected"], id=request["id"])
        else:
            reply = json.loads(compact(valid["expected"]))
            reply["result"]["structuredContent"] = {"units": units}
            reply["result"]["content"][0]["text"] = compact({"units": units})
        yield Case("peer", [request], [reply], int(units is not None), target=name)

    call = json.loads(compact(valid["request"]))
    token = 'a"b\n🐈'
    call["params"]["_meta"]["progressToken"] = token
    progress = {"jsonrpc": "2.0", "method": "notifications/progress",
                "params": {"progressToken": token, "progress": 1, "message": "Tool call admitted."}}
    yield Case("test", [call], [progress, valid["expected"]], 1)
    timeout = {"jsonrpc": "2.0", "id": call["id"], "error": {"code": -32000, "message": "Tool call expired."}}
    yield Case("wait", [call], [progress, timeout], 1, True)
    cancel = {"jsonrpc": "2.0", "method": "notifications/cancelled", "params": {"requestId": call["id"]}}
    yield Case("cancel", [call, cancel, discover["request"]], [progress, discover["expected"]], 1, True)
    yield Case("test", [cancel, {"jsonrpc": "2.0", "method": "tools/call"}, valid["request"]],
               [valid["expected"]], 1)


def payload(fixtures):
    return "".join(case.mode + "\t" + "\t".join(map(compact, case.frames)) + "\n"
                   for case in cases(fixtures)).encode()


# Fixture strings are always data, never interpolated into shell source. Wait for
# independent evidence of entry before testing in-flight cancellation.
SCRIPT = r"""
echo STDIO
mkfifo /tmp/input
while IFS=$'\t' read -r mode first second third; do
    echo BEGIN
    if test "$mode" = wait; then printf '%s' "$first" >/tmp/truncated; fi
    case "$mode" in
        cancel)
            timeout -k 1s 5s /tmp/example --stdio-wait </tmp/input >/tmp/out 2>/tmp/err &
            pid=$!
            exec 4>/tmp/input
            printf '%s\n' "$first" >&4
            for ((i=0; i<200; i++)); do
                if test -s /tmp/err; then break; fi
                sleep 0.005
            done
            test -s /tmp/err
            printf '%s\n%s\n' "$second" "$third" >&4
            exec 4>&-
            wait "$pid"
            ;;
        test|hidden|plain|wait|peer)
            flag="--stdio-$mode"
            if test "$mode" = plain; then flag=--stdio; fi
            {
                printf '%s\r\n' "$first"
                if test -n "$second"; then printf '%s\n' "$second" "$third"; fi
            } | timeout -k 1s 5s /tmp/example "$flag" >/tmp/out 2>/tmp/err
            ;;
        *) exit 1 ;;
    esac
    cat /tmp/out
    echo OBSERVE
    cat /tmp/err
done < /tmp/work/server.txt
# Incomplete final frames must fail without dispatching their prefix.
if timeout 5s /tmp/example --stdio-test </tmp/truncated >/tmp/out 2>/tmp/err; then
    exit 1
else
    test "$?" = 1
fi
test ! -s /tmp/out && test ! -s /tmp/err || exit 1
# A pipe held open without a consumer must not pin the server forever.
mkfifo /tmp/stalled
exec 8<>/tmp/stalled
for ((n=1; n<=2048; n++)); do
    printf '{"jsonrpc":"2.0","id":%d,"method":"server/discover","params":{"_meta":{"io.modelcontextprotocol/protocolVersion":"2026-07-28","io.modelcontextprotocol/clientCapabilities":{}}}}\n' "$n"
done >/tmp/offers
if timeout -k 1s 6s /tmp/example --stdio </tmp/offers >&8 2>/tmp/err; then
    exit 1
else
    test "$?" = 1
fi
exec 8>&-
test ! -s /tmp/err || exit 1
echo FINISHED
"""


def check(fixtures, output):
    expected = list(cases(fixtures))
    groups = output.removesuffix("FINISHED\n").split("BEGIN\n")
    if not output.endswith("FINISHED\n") or groups[0] or len(groups) != len(expected) + 1:
        raise ValueError("Incomplete stdio run")
    for number, (case, group) in enumerate(zip(expected, groups[1:]), 1):
        wire, marker, stderr = group.partition("OBSERVE\n")
        observations = case.observations()
        if not marker or stderr != observations:
            raise ValueError(f"Unexpected handler observations in stdio case {number}")
        lines = wire.split("\n")
        if lines[-1] or len(lines) != len(case.replies) + 1:
            raise ValueError(f"Unexpected stdout framing in stdio case {number}")
        for actual, wanted in zip(lines, case.replies):
            if message(actual) != message(compact(wanted)):
                raise ValueError(f"Reply mismatch in stdio case {number}")
    return len(expected)
