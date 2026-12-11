"""Review a report from the command line.

    python -m app.cli reports/my-report.json            # a report file
    python -m app.cli EXP-1002                          # a sample by id
    python -m app.cli my-report.json --rules ./my-rules --json

Exits 1 when any critical rule is flagged, so it can gate a pipeline.
"""

from __future__ import annotations

import argparse
import json
import sys
import tempfile
from pathlib import Path

from app.config import Settings
from app.db import make_sessionmaker
from app.reports import Report
from app.service import PreQaService

MARKS = {"flagged": "FLAG", "passed": "ok  ", "not_run": "skip"}


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Check a report against the compliance rules.")
    parser.add_argument("report", help="path to a report JSON file, or the id of a sample")
    parser.add_argument("--rules", type=Path, help="rules folder (default: the bundled packs)")
    parser.add_argument("--model", help='"offline" or a Claude model id (default: PREQA_MODEL)')
    parser.add_argument("--json", action="store_true", help="print the review as JSON")
    args = parser.parse_args(argv)

    overrides: dict = {"offline_delay_seconds": 0}
    if args.rules:
        overrides["rules_dir"] = args.rules
    if args.model:
        overrides["preqa_model"] = args.model
    with tempfile.TemporaryDirectory() as tmp:
        settings = Settings(**overrides, database_url=f"sqlite:///{tmp}/cli.db")
        service = PreQaService(settings, make_sessionmaker(settings.database_url))

        path = Path(args.report)
        report = Report(**json.loads(path.read_text())) if path.is_file() else service.get_report(args.report)
        if report is None:
            parser.error(f"{args.report} is neither a file nor a sample id ({', '.join(service.samples)})")
        review = service.review(report)

    if args.json:
        print(review.model_dump_json(indent=2))
    else:
        print(f"{report.title} ({report.type}) · judged by {review.model} · {review.duration_ms} ms")
        for f in review.findings:
            where = f" p.{f.page}" if f.page else ""
            detail = f.reason if f.status != "passed" else ""
            print(f"  {MARKS[f.status]} {f.severity:<8} {f.rule_id}{where:<5} {f.message}")
            if detail and f.status == "not_run":
                print(f"{'':24}{detail}")
        flagged = [f for f in review.findings if f.status == "flagged"]
        print(f"{len(flagged)} flagged, {sum(f.status == 'passed' for f in review.findings)} passed, "
              f"{sum(f.status == 'not_run' for f in review.findings)} could not run · "
              f"US${review.cost_usd:.4f}")  # fmt: skip
    return 1 if any(f.status == "flagged" and f.severity == "critical" for f in review.findings) else 0


if __name__ == "__main__":
    sys.exit(main())
