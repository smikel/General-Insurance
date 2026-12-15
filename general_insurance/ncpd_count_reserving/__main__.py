"""Run one reproducible PPCI/PPCF research pilot on Australian published flow counts."""
import argparse
import csv
import hashlib
import sys
import zipfile
from pathlib import Path
from urllib.error import URLError

from general_insurance.reserving.__main__ import csv_bytes, immutable_write, json_bytes

from .model import CUTOFFS, ENDPOINT, MIN_ORIGINS, fold
from .source import APRA, PIN, SCOPE, SOURCE, WORKBOOK, input_bytes, load_pinned

RESEARCH = "https://doi.org/10.1017/S1357321726100518"
SCHEMA = "gi-ncpd-count-pilot-v1"


def code_digest():
    sha = hashlib.sha256()
    here = Path(__file__).parent
    for name in ("__main__.py", "source.py", "model.py"):
        sha.update(name.encode())
        sha.update((here / name).read_bytes())
    return sha.hexdigest()


def run(raw, out):
    flows, exposure_audit, by_period = load_pinned(raw)
    outputs = {"source_summary.json": json_bytes(exposure_audit),
               "source_flow_audit_by_reporting_year.csv": csv_bytes(by_period),
               "selected_triangle.csv": csv_bytes([{"origin": f.origin, "reporting_year": f.period, "age": f.age,
                                                    "incremental_gross_paid_aud": f.paid,
                                                    "published_new_reports": f.new_reports,
                                                    "published_finalisations": f.finalisations} for f in flows.values()])}
    tables = {}
    for year in CUTOFFS:
        for table, rows in fold(flows, year).items():
            tables.setdefault(table, []).extend(dict(cutoff_year=year, **row) for row in rows)
    for year in CUTOFFS:
        seen = {(r["target"], r["model"]) for r in tables["metrics"]
                if r["cutoff_year"] == year and r["comparison"] == "all_three_common"}
        if len(seen) != 6:
            raise ValueError(f"Insufficient comparable actual outcomes at cutoff {year}; no partial result scored")
    fields = {"exclusions": ("cutoff_year", "origin", "model", "reason"),
              "target_missing": ("cutoff_year", "origin", "observed_age", "target", "model", "reason")}
    outputs.update({f"{name}.csv": csv_bytes(rows, fields.get(name)) for name, rows in tables.items()})
    manifest = {
        "schema": SCHEMA, "code_sha256": code_digest(), "source_uri": SOURCE, "source_sha256": PIN,
        "source_license": "APRA CC BY 4.0", "source_workbook": WORKBOOK,
        "source_reporting_end": "2024-12-31", "source_publication": "2026-07-03", "scope": SCOPE,
        "source_scope_limit": "exact published named bucket only; leave privacy aggregation/unassignable rows out",
        "source_notes": APRA, "method_reference": RESEARCH, "cutoffs": CUTOFFS, "endpoint_age": ENDPOINT,
        "minimum_fit_origins_per_lag": MIN_ORIGINS, "target_unit": "nominal signed gross AUD payments",
        "fit_mask": "published reporting year <= historical cutoff; score only later periods",
        "pay_basis_limit": "one retrospective revised snapshot; does not recreate what data were available then",
        "ppci": "visible count development and lag-specific nominal gross paid over estimated age-7 reports",
        "ppcf": "reporting-period finalisation proxy, not deduplicated or event-year closures; anchor to visible closures",
        "ppcf_proxy_details": "closure endpoint = finite reports * closure-to-report ratio from visible mature origins; "
                              "allocate positive remaining closures across visible projected age pattern",
        "zero_closure_policy": "retain signed cash in pooled lag numerator; never fabricate closure counts",
        "comparison": "WAPE and signed bias on identical origin and future cash for each cutoff/pair; no pooled folds",
        "sensitivity": "score-only omission of largest absolute actual origin on the same cohort; not an uncertainty interval",
        "not_estimated": ["historical vintage accuracy", "price-level inflation", "discounting", "post-age-7 tail",
                          "claim-level closure uniqueness or reopens", "commercial production reserve", "Kaggle rank"],
    }
    outputs["run_manifest.json"] = json_bytes(manifest)
    outputs["REPORT.md"] = (
        "# NCPD published flow-count reserving pilot\n\n"
        "Victorian pure public liability, stated limit AUD 10m or more, named published bucket only. "
        "Compare paid CL, nominal PPCI and a reporting-period PPCF proxy on the same future cash. "
        "Read the mask and date-discrepancy audit before interpreting results. "
        "Prior periods may have been restated in the December 2024 snapshot. "
        "Zero reported closures do not imply zero cash or missing counts. This is not an ultimate or a leaderboard.\n\n"
        "Data source: Australian Prudential Regulation Authority, CC BY 4.0. APRA does not endorse this pilot.\n"
    ).encode()
    path = out / "ncpd_count_reserving" / hashlib.sha256(outputs["run_manifest.json"]).hexdigest()
    immutable_write(path, outputs)
    return path


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--input", type=Path, help="Pinned APRA claims ZIP; omit to download the public release")
    parser.add_argument("--out", type=Path, required=True)
    args = parser.parse_args(argv)
    try:
        path = run(input_bytes(args.input), args.out)
    except (ValueError, OSError, KeyError, csv.Error, zipfile.BadZipFile, URLError) as exc:
        print(f"NCPD count pilot stopped: {exc}", file=sys.stderr)
        return 1
    print(f"NCPD count benchmark: {path}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
