"""Entry point for the isolated SoapySDR collector image."""

import argparse
import json
import re
import signal
import sys
from importlib import import_module
from pathlib import PurePath

EXPECTED_ABI = "0.8"
FILE_LABEL = re.compile(r"[A-Za-z0-9][A-Za-z0-9_.+-]{0,127}\Z")


def software_report() -> dict:
    """Inspect installed software without loading plugins or enumerating devices."""
    base = {"schema": 1, "mode": "software_only"}
    try:
        import_module("numpy")
        soapy = import_module("SoapySDR")
        abi = soapy.getABIVersion()
        if abi != EXPECTED_ABI:
            return {**base, "runtime": "incompatible_abi"}
        version = soapy.getLibVersion()
        if not isinstance(version, str) or not FILE_LABEL.fullmatch(version):
            raise ValueError("Unexpected installed library version")
        labels = set()
        for index, path in enumerate(soapy.listModules()):
            if index >= 128 or not isinstance(path, str) or len(path) > 4096:
                return {**base, "runtime": "inventory_limit"}
            labels.add(PurePath(path).name)
        modules = sorted(label for label in labels if FILE_LABEL.fullmatch(label))
    except Exception:
        # Some Soapy bindings raise a plain Exception for an import-time ABI
        # mismatch. Do not expose raw loader paths or errors in the report.
        return {**base, "runtime": "software_unavailable"}
    return {
        **base,
        "runtime": "software_ready" if modules else "no_modules",
        "soapy_abi": abi,
        "soapy_library": version,
        "modules": modules,
    }


def main(argv: list[str] | None = None) -> int:
    args = sys.argv[1:] if argv is None else argv
    if args and args[0] == "snapshot":
        try:
            from . import soapy_rx

            return soapy_rx.main(args[1:], dedicated_snapshot=True)
        except KeyboardInterrupt:
            return 130
        except Exception:
            print("Snapshot failed in the packaged receiver runtime", file=sys.stderr)
            return 1
    parser = argparse.ArgumentParser(description=__doc__, allow_abbrev=False)
    parser.add_argument(
        "command",
        nargs="?",
        choices=("check",),
        default="check",
        help="Check installed software only. See 'snapshot --help' for explicit RX.",
    )
    parser.parse_args(args)
    report = software_report()
    print(json.dumps(report, allow_nan=False, separators=(",", ":")))
    return 0 if report["runtime"] == "software_ready" else 1


def _interrupt(_signal, _frame):
    raise KeyboardInterrupt


if __name__ == "__main__":
    signal.signal(signal.SIGTERM, _interrupt)
    raise SystemExit(main())
