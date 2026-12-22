"""Run two Rattle processes over private, bounded stdio pipes in the build container."""

SCENARIOS = ("direct_and_discovered", "cancel", "deadline", "peer_eof", "forced_shutdown", "interactions")

# Timeouts include FIFO opens. Only fixed arguments cross the shell boundary.
# Both endpoints have a wall-clock bound even if the other fails before exec.
SCRIPT = r"""
echo CLIENTS
mkdir -m 700 /tmp/pair
cd /tmp/pair
mkfifo requests replies
pair() {
    timeout -k 1s 10s bash -c 'exec /tmp/example "$1" <requests >replies' _ "$2" 2>server.log &
    peer=$!
    client_status=0
    timeout -k 1s 8s bash -c 'exec /tmp/example "$1" >requests <replies' _ "$1" 2>client.log || client_status=$?
    peer_status=0
    wait "$peer" || peer_status=$?
    cat client.log server.log
    test "$client_status" = 0
    test "$peer_status" = 0
    echo REAPED
}
pair --client-interactions --stdio-interactions
pair --client --stdio-peer
pair --client-cancel --stdio-wait
pair --client-timeout --stdio-wait
timeout -k 1s 8s /tmp/example --client-eof </dev/null >out 2>client.log
cat client.log
echo REAPED
# This peer closes stdout but ignores TERM and holds stdin open.
# --foreground lets timeout reap this single child even after SIGKILL.
timeout --foreground -k 1s 2s bash -c '
    trap "" TERM
    exec <requests >replies
    exec 1>&-
    exec sleep 60
' 2>server.log &
peer=$!
status=0
timeout -k 1s 6s bash -c 'exec /tmp/example --client-eof >requests <replies' 2>client.log || status=$?
dead=0
wait "$peer" || dead=$?
test "$status" = 0
test "$dead" = 137
cat client.log
echo KILLED
"""


def check(output):
    stopped = "stock-handler-entry\nstock-handler-stopped\n"
    primitives = "primitive read\nprimitive read\nprimitive prompt\nprimitive completion\nprimitive completion\n"
    # Immediate cancellation can win before the worker enters.
    for cancel in ("", stopped):
        expected = ("--client-interactions ok\ninteraction-entry\nREAPED\n"
                    f"--client ok\nentry 1 stock.lookup\nentry 5 stock.reserved\n{primitives}REAPED\n"
                    f"--client-cancel ok\n{cancel}REAPED\n"
                    f"--client-timeout ok\n{stopped}REAPED\n"
                    "--client-eof ok\nREAPED\n--client-eof ok\nKILLED\n")
        if output == expected:
            return len(SCENARIOS)
    raise ValueError("Unexpected client results, handler observations or process cleanup")
