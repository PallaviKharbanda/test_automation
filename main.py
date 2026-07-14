from __future__ import annotations

import argparse
import json
from dataclasses import asdict, is_dataclass
from pathlib import Path
from typing import Any


from spec_parser import SpecParser
from survey_explorer_runner import SurveyExplorerRunner, LiveOption
from findings import build_findings, analyze_findings
from output_writer import OutputWriter


def detect_spec_file() -> Path:
    candidates: list[Path] = []
    input_dir = Path("input")
    if input_dir.exists():
        candidates.extend(sorted(input_dir.glob("*.xlsx")))
    candidates.extend(sorted(Path(".").glob("spec.xlsx")))
    candidates = [p for p in candidates if not p.name.startswith("~$")]

    if not candidates:
        raise FileNotFoundError(
            "No spec workbook found. Put one .xlsx file in input/ or pass --spec."
        )

    if len(candidates) > 1:
        print("Multiple workbooks found. Using first:", candidates[0])

    return candidates[0]


def to_jsonable(value: Any) -> Any:
    if is_dataclass(value):
        return {k: to_jsonable(v) for k, v in asdict(value).items()}
    if isinstance(value, dict):
        return {str(k): to_jsonable(v) for k, v in value.items()}
    if isinstance(value, (list, tuple, set)):
        return [to_jsonable(v) for v in value]
    if isinstance(value, Path):
        return str(value)
    return value


def write_json(path: Path, payload: Any) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(
        json.dumps(to_jsonable(payload), indent=2, ensure_ascii=False),
        encoding="utf-8",
    )


def parse_seed(seed_text: str):
    if not seed_text:
        return None

    seed_text = seed_text.strip()

    # Handles PowerShell cases where quotes were passed as \"
    seed_text = seed_text.replace('\\"', '"')

    rows = json.loads(seed_text)

    return tuple(
        LiveOption(
            qid=qid,
            raw_qid=qid,
            code=code,
            label=label,
            control_type=control_type,
        )
        for qid, code, label, control_type in rows
    )


def build_parser() -> argparse.ArgumentParser:
    ap = argparse.ArgumentParser(description="Consumer Reports live survey validator")

    ap.add_argument("--spec", default="", help="Path to spec .xlsx")
    ap.add_argument("--survey-url", default="", help="Live or mock survey URL")
    ap.add_argument("--mode", choices=["persona", "explore", "both"], default="explore")
    ap.add_argument("--specs-sheet", default="Specs")
    ap.add_argument("--personas", default="", help="Path to personas JSON file")
    ap.add_argument("--ranges-sheet", default="Ranges Coding List")
    ap.add_argument("--out", default="outputs")
    ap.add_argument("--headed", action="store_true", help="Run Playwright headed")
    ap.add_argument("--max-experiments", type=int, default=10000)
    ap.add_argument("--max-depth", type=int, default=30)

    ap.add_argument(
        "--explore-all-paths",
        action="store_true",
        help="Use larger limits so the runner can explore deep branches",
    )

    ap.add_argument("--seed-file", default="", help="Optional path to seed JSON file")

    return ap


def main() -> None:
    args = build_parser().parse_args()

    if args.explore_all_paths:
        args.max_experiments = max(args.max_experiments, 5000)
        args.max_depth = max(args.max_depth, 20)

    if not args.survey_url:
        raise ValueError("--survey-url is required")

    spec_path = Path(args.spec) if args.spec else detect_spec_file()
    out_dir = Path(args.out)
    out_dir.mkdir(parents=True, exist_ok=True)

    print(f"Spec file: {spec_path}")

    parser = SpecParser(
        spec_path,
        specs_sheet=args.specs_sheet,
        ranges_sheet=args.ranges_sheet,
    )

    print(f"Workbook sheets: {parser.sheet_names}")

    parsed_spec = parser.parse()

    write_json(out_dir / "parsed_spec.json", parsed_spec)
    print(f"Wrote {out_dir / 'parsed_spec.json'}")

    seed_path = None
    if args.seed_file:
        seed_path = parse_seed(Path(args.seed_file).read_text(encoding="utf-8"))

    runner = SurveyExplorerRunner(
        args.survey_url,
        headless=not args.headed,
        max_experiments=args.max_experiments,
        max_depth=args.max_depth,
        demo_mode=args.headed,
    )

    results = []

    if args.mode in {"explore", "both"}:
        results.extend(
            runner.run(
                parsed_spec=parsed_spec,
                seed_path=seed_path,
            )
        )

    if args.mode in {"persona", "both"}:
        if not args.personas:
            raise ValueError(
                "--personas is required when --mode persona or both is used"
            )

        personas_path = Path(args.personas)

        if hasattr(runner, "run_personas"):
            results.extend(
                runner.run_personas(
                    personas_path,
                    parsed_spec=parsed_spec,
                )
            )
        else:
            raise AttributeError("SurveyExplorerRunner does not have run_personas().")

    findings = build_findings(results)
    analyses = analyze_findings(findings)

    excel_path = OutputWriter(out_dir).write_all(
        questions=parsed_spec["questions"],
        results=results,
        findings=findings,
        analyses=analyses,
        survey_url=args.survey_url,
        parsed_spec=parsed_spec,
        mode=args.mode,
    )

    print(f"Wrote {excel_path}")


if __name__ == "__main__":
    main()
