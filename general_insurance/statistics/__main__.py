"""Run the OECD penetration comparison with an optional APRA control."""
from __future__ import annotations

import argparse
import csv
import json
import pathlib
import sys

from . import assemble, download, local_artifact, render_markdown
from . import claims
from .panel import DENS, PEN


def parser():
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("--oecd-csv", type=pathlib.Path, help="use a local raw SDMX CSV instead of fetching OECD")
    cli.add_argument("--oecd-panel", action="store_true", help="add pinned 2015–2025 OECD non-life penetration and density")
    cli.add_argument("--panel-penetration-csv", type=pathlib.Path, help="use a local verified panel penetration export")
    cli.add_argument("--panel-density-csv", type=pathlib.Path, help="use a local verified panel density export")
    cli.add_argument("--oecd-claims", action="store_true", help="add the reviewed OECD paid-claims and written-premium growth comparison")
    cli.add_argument("--oecd-claims-csv", type=pathlib.Path, help="use a local copy of the reviewed OECD claims and premiums export")
    apra = cli.add_mutually_exclusive_group()
    apra.add_argument("--apra", action="store_true", help="download and verify the pinned APRA release")
    apra.add_argument("--apra-xlsx", type=pathlib.Path, help="verify a local copy of that APRA release")
    cli.add_argument("--overrides", type=pathlib.Path, help="JSON scope/basis/break review file")
    cli.add_argument("--as-of", help="exclude overrides recorded after YYYY-MM-DD; default today in UTC")
    cli.add_argument("--previous", type=pathlib.Path, help="older report.json for a separate source revision bridge")
    output = cli.add_mutually_exclusive_group(required=True)
    output.add_argument("--out", type=pathlib.Path, help="new output directory (never overwritten)")
    output.add_argument("--stdout", action="store_true", help="print an auditable JSON report without writing files")
    return cli


CSV_COLUMNS = (
    "source", "market", "period", "period_end", "period_basis", "measure", "scope",
    "unit", "currency", "value", "status", "conf_status", "key", "source_row",
    "source_sha256", "basis_note", "comparison_break", "comparability",
)


def write_rows(stream, rows):
    writer = csv.DictWriter(stream, fieldnames=CSV_COLUMNS, extrasaction="ignore")
    writer.writeheader()
    for row in rows:
        # Do not let reviewer-provided free text execute as a spreadsheet formula.
        safe = {k: ("'" + v if k in {"scope", "basis_note", "comparison_break"} and
                    v.lstrip().startswith(("=", "+", "-", "@")) else v)
                for k, v in row.items()}
        writer.writerow(safe)


def main(argv=None):
    cli = parser()
    args = cli.parse_args(argv)
    if args.out is not None and args.out.exists():
        cli.error("--out must be a new directory; previous evidence is never overwritten")
    try:
        previous = None
        if args.previous:
            old = json.loads(args.previous.read_bytes())
            if old.get("format_version") != 1 or not isinstance(old.get("observations"), list):
                raise ValueError("--previous is not a compatible report.json")
            previous = old["observations"]
        mapping = args.overrides.read_bytes() if args.overrides else None
        artifacts = []
        errors = []
        requests = [("oecd", args.oecd_csv)]
        if args.oecd_panel or args.panel_penetration_csv or args.panel_density_csv:
            requests += [(PEN.kind, args.panel_penetration_csv), (DENS.kind, args.panel_density_csv)]
        if args.oecd_claims or args.oecd_claims_csv:
            requests.append((claims.SOURCE, args.oecd_claims_csv))
        if args.apra or args.apra_xlsx:
            requests.append(("apra", args.apra_xlsx))
        for source, path in requests:
            try:
                artifacts.append(local_artifact(source, path) if path else download(source))
            except OSError as exc:
                errors.append(f"{source}: unable to read local input ({type(exc).__name__})")
            except ValueError as exc:
                errors.append(str(exc))
        result = assemble(artifacts, errors=errors, mapping=mapping, previous=previous, as_of=args.as_of)
        data = json.dumps(result, indent=2, ensure_ascii=True) + "\n"
        if args.stdout:
            print(data, end="")
        else:
            args.out.mkdir(parents=True, exist_ok=False)
            for source in artifacts:
                ext = "xlsx" if source.source == "apra" else "csv"
                (args.out / f"raw-{source.source}.{ext}").write_bytes(source.content)
            if mapping is not None:
                (args.out / "mapping.json").write_bytes(mapping)
            (args.out / "report.json").write_text(data, encoding="utf-8")
            for name, view in (("published", "observations"), ("reviewed", "comparison_view")):
                with (args.out / f"{name}.csv").open("w", encoding="utf-8", newline="") as handle:
                    write_rows(handle, result[view])
            for view_name, file_name in (("oecd_panel", "oecd-peer-panel.csv"),
                                         ("oecd_claims", "oecd-claims-premiums.csv")):
                if view := result.get(view_name):
                    rows = view["data"]
                    with (args.out / file_name).open("w", encoding="utf-8", newline="") as handle:
                        writer = csv.DictWriter(handle, fieldnames=tuple(rows[0]))
                        writer.writeheader()
                        writer.writerows({**row, "source_keys": ";".join(row["source_keys"])}
                                         if "source_keys" in row else row for row in rows)
            (args.out / "summary.md").write_text(render_markdown(result), encoding="utf-8")
            print(f"{result['outcome']}: {len(result['observations'])} rows; see summary.md and report.json")
        return 0 if result["outcome"] == "complete" else 1
    except (OSError, KeyError, TypeError, ValueError) as exc:
        # OSError messages can include private local paths. Keep diagnostic output shareable.
        print(f"statistics: {type(exc).__name__ if isinstance(exc, OSError) else exc}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    raise SystemExit(main())
