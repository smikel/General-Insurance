"""Run the same pricing pipeline as the notebook, from JSON settings."""
import argparse
import json
from pathlib import Path

from . import Config, PricingLab


def main(argv=None):
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--config", required=True, type=Path, help="JSON object with Config fields")
    p.add_argument("--holdout", help="Exact freeze ID from the reviewed validation run (otherwise sealed)")
    p.add_argument("--driver", help="Compare one configured rating factor on validation (default: first segment)")
    p.add_argument("--judgement", type=Path, help="Optional JSON array of reviewed validation-only adjustments")
    p.add_argument("--out", type=Path, help="Write aggregate results to a new file, instead of stdout")
    args = p.parse_args(argv)
    try:
        settings = json.loads(args.config.read_text(encoding="utf-8-sig"))
        settings["path"] = str(args.config.parent / settings["path"])
        lab = PricingLab(Config(**settings))
        lab.fit()
        comparison = lab.driver_review(args.driver)
        if args.holdout:
            lab.open_test(args.holdout)
        report = lab.report()
        report["driver_review"] = comparison
        report["validation_segments"] = lab.validation_segments()
        report["driver_stability"] = lab.driver_stability()
        if args.judgement:
            report["judgement"] = lab.judgement_bridge(json.loads(args.judgement.read_text(encoding="utf-8-sig")))
        raw = json.dumps(report, indent=2, sort_keys=True, allow_nan=False)
        if args.out is None:
            print(raw)
        else:
            with args.out.open("x", encoding="utf-8") as f:
                f.write(raw + "\n")
    except (OSError, ValueError, TypeError, KeyError) as err:
        p.error(str(err))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
