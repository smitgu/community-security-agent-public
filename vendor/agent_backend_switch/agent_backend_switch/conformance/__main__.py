"""Run port cases against ``module:function`` exporting ``make(folder: Path) -> Port``.

Each case receives a new implementation in its own temporary folder, removed after the case. The factory supplies
local-trial-user and organizations alpha and beta for the case principals. This factory signature is independent of
an application's backend override factory, which receives its application object.
"""
import argparse
import importlib
import tempfile
from pathlib import Path


PORTS = ("identity", "records", "knowledge", "disclosure", "models")


def main(argv=None):
    parser = argparse.ArgumentParser(description="Check a port implementation")
    parser.add_argument("port", choices=PORTS)
    parser.add_argument("factory", help="module:function with make(folder: Path) -> Port")
    args = parser.parse_args(argv)
    try:
        module, function = args.factory.rsplit(":", 1)
        make = getattr(importlib.import_module(module), function)
        cases = importlib.import_module(f"agent_backend_switch.conformance.ports.{args.port}").cases(make)
    except Exception as exc:
        print(f"FAIL factory: {exc}")
        return 1
    failed = False
    for case in cases:
        try:
            with tempfile.TemporaryDirectory(prefix=f"port-{args.port}-") as folder:
                case(make(Path(folder)))
        except Exception as exc:
            failed = True
            print(f"FAIL {case.__name__}: {exc}")
        else:
            print(f"PASS {case.__name__}")
    return 1 if failed else 0


if __name__ == "__main__":
    raise SystemExit(main())
