"""Build and run the supervised Rattle stock client tutorial and lifecycle checks."""
import subprocess
import sys

import client_cases
import verify


def main():
    files = verify.snapshot()
    result = verify.run(verify.COMPILE + client_cases.SCRIPT, files)
    _, marker, output = verify.require_success(result).partition("CLIENTS\n")
    if not marker:
        raise ValueError("Missing client run")
    count = client_cases.check(output)
    print("stock.lookup(A17) = 7, stock.reserved(B42) = 1, stock.lookup(B42) denied")
    print(f"Rattle client passed {count} supervised scenarios")


if __name__ == "__main__":
    try:
        main()
    except (ValueError, OSError, RuntimeError, subprocess.SubprocessError) as error:
        sys.exit(str(error))
