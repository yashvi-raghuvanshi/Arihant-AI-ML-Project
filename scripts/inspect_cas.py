"""Manual check of a real CAS: python scripts/inspect_cas.py data/samples/my_cas.pdf

Prompts for the password (never as a command-line argument, never saved). Prints scheme-level
results only: no name, PAN, email, mobile, address or folio. Does NOT delete the PDF.
Compare units and values against the PDF yourself.
"""
import sys
from getpass import getpass
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from app.parsers.cas_parser import parse_cas_file  # noqa: E402
from app.parsers.errors import LedgerError  # noqa: E402


def main() -> None:
    if len(sys.argv) != 2:
        sys.exit("Usage: python scripts/inspect_cas.py path/to/cas.pdf")
    try:
        cas = parse_cas_file(sys.argv[1], getpass("CAS password: "), delete_after=False)
    except LedgerError as err:
        sys.exit(err.message)
    print(f"Statement: {cas.statement_type}, {cas.statement_from} to {cas.statement_to}, "
          f"latest NAV date {cas.as_of_date}")
    print(f"{len(cas.holdings)} holdings, {len(cas.transactions)} transactions\n")
    for h in cas.holdings:
        flags = []
        if not h.supported:
            flags.append("UNSUPPORTED")
        if not h.xirr_available:
            flags.append("no XIRR")
        print(f"- {h.symbol}\n    units {h.quantity:.3f} | value {h.value} | cost {h.cost} "
              f"{'| ' + ', '.join(flags) if flags else ''}")
        for why in (h.reason, h.xirr_reason):
            if why:
                print(f"    {why}")
    if cas.warnings:
        print("\nWarnings:")
        for w in cas.warnings:
            print(f"- {w}")


if __name__ == "__main__":
    main()
