"""Discover and run the existing local actuarial workflow CLIs."""

import argparse
import runpy
import sys

WORKFLOWS = {
    "retail": "Motor claim-cost benchmark and judgement scenario",
    "commercial": "Commercial and liability occurrence-layer pricing",
    "reserving": "Historical loss-development benchmark",
    "statistics": "Traceable OECD and APRA extracts",
    "insurance_cpi": "Indexed US insurance CPI and separate Australian basket contributions",
    "planning": "Local AFG 10-K underwriting reconciliation and annual sensitivity",
    "capital": "APRA Level 1 reported general insurance capital and sensitivity",
}


def main() -> None:
    parser = argparse.ArgumentParser(
        prog="python -m general_insurance",
        description="General Insurance actuarial research workbench",
        formatter_class=argparse.RawDescriptionHelpFormatter,
        epilog="Workflows:\n" + "\n".join(
            f"  {key:<12} {description}" for key, description in WORKFLOWS.items()
        ) + "\n\nUse WORKFLOW --help for inputs and options.",
    )
    parser.add_argument("workflow", metavar="WORKFLOW", choices=WORKFLOWS)
    parser.add_argument("arguments", metavar="OPTIONS", nargs=argparse.REMAINDER)
    if len(sys.argv) == 1:
        parser.print_help()
        return
    args = parser.parse_args()
    # Delegate without importing the other engines or changing their flags,
    # outputs or exit codes. Their original module entry points remain usable.
    sys.argv[1:] = args.arguments
    runpy.run_module(f"{__package__}.{args.workflow}", run_name="__main__", alter_sys=True)


if __name__ == "__main__":
    main()
