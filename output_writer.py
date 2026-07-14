from pathlib import Path
from datetime import datetime
import pandas as pd


class OutputWriter:
    """Write one concise reviewer-friendly Excel report."""

    def __init__(self, out_dir):
        self.out_dir = Path(out_dir)
        self.out_dir.mkdir(parents=True, exist_ok=True)

    def write_all(
        self,
        *,
        questions,
        results,
        findings,
        analyses=None,
        survey_url="",
        parsed_spec=None,
        mode="explore",
        **_,
    ):
        analyses = analyses or []
        parsed_spec = parsed_spec or {}

        timestamp = datetime.now().strftime("%Y%m%d_%H%M%S")
        path = self.out_dir / f"survey_validation_summary_{timestamp}.xlsx"

        passes = sum(1 for r in results if r.status == "PASS")
        fails = sum(1 for r in results if r.status == "FAIL")
        traces = sum(1 for r in results if r.status == "TRACE")
        complete_paths = sum(1 for r in results if r.status == "COMPLETE_PATH")
        parsed_rules = len(parsed_spec.get("rules", []))

        summary_df = pd.DataFrame(
            [
                {"Metric": "Mode", "Value": mode},
                {"Metric": "Survey URL", "Value": survey_url},
                {"Metric": "Questions Parsed", "Value": len(questions)},
                {"Metric": "Parsed Rules", "Value": parsed_rules},
                {"Metric": "PASS Rows", "Value": passes},
                {"Metric": "FAIL Rows", "Value": fails},
                {"Metric": "Trace Rows", "Value": traces},
                {"Metric": "Complete Paths", "Value": complete_paths},
                {"Metric": "Issues", "Value": len(findings)},
                {"Metric": "Overall Status", "Value": "PASS" if fails == 0 else "FAIL"},
            ]
        )

        persona_summary_df = self._build_persona_summary(results)

        analysis_by_id = {a.get("issue_id"): a for a in analyses}

        issues_rows = []
        for f in findings:
            a = analysis_by_id.get(f.get("issue_id"), {})
            issues_rows.append(
                {
                    "Issue ID": f.get("issue_id", ""),
                    "Severity": f.get("severity", ""),
                    "Question": f.get("question_id", ""),
                    "Expected": f.get("expected", ""),
                    "Actual": f.get("actual", ""),
                    "Path": f.get("path", ""),
                    "Explanation": a.get("analysis", f.get("comments", "")),
                    "Recommendation": a.get("recommendation", ""),
                }
            )

        issues_df = (
            pd.DataFrame(issues_rows)
            if issues_rows
            else pd.DataFrame([{"Issue ID": "No issues found"}])
        )

        trace_df = self._build_trace(results)

        with pd.ExcelWriter(path, engine="openpyxl") as writer:
            summary_df.to_excel(writer, index=False, sheet_name="Summary")

            if mode == "persona":
                persona_summary_df.to_excel(
                    writer, index=False, sheet_name="Persona Summary"
                )

            trace_df.to_excel(writer, index=False, sheet_name="Trace")
            issues_df.to_excel(writer, index=False, sheet_name="Issues")

            for ws in writer.sheets.values():
                ws.freeze_panes = "A2"
                for column_cells in ws.columns:
                    max_length = max(
                        len(str(cell.value or "")) for cell in column_cells
                    )
                    ws.column_dimensions[column_cells[0].column_letter].width = min(
                        max_length + 2, 80
                    )

        return path

    def _build_persona_summary(self, results):
        personas = {}

        for r in results:
            persona_id = getattr(r, "persona_id", "") or ""
            if not persona_id:
                continue

            item = personas.setdefault(
                persona_id,
                {
                    "Persona ID": persona_id,
                    "Persona Name": getattr(r, "persona_name", ""),
                    "Status": "PASS",
                    "Questions Answered": 0,
                    "Last Question": "",
                    "Path": "",
                    "Failure": "",
                },
            )

            if r.status == "TRACE":
                item["Questions Answered"] += 1
                item["Last Question"] = r.question_id
                item["Path"] = r.path

            elif r.status == "FAIL":
                item["Status"] = "FAIL"
                item["Last Question"] = r.question_id
                item["Path"] = r.path
                item["Failure"] = r.actual

            elif r.status == "PASS" and r.question_id == "FULL_PERSONA_PATH":
                item["Status"] = "PASS"
                item["Path"] = r.path or item["Path"]

        if not personas:
            return pd.DataFrame(
                columns=[
                    "Persona ID",
                    "Persona Name",
                    "Status",
                    "Questions Answered",
                    "Last Question",
                    "Path",
                    "Failure",
                ]
            )

        return pd.DataFrame(list(personas.values()))

    def _build_trace(self, results):
        trace_rows = [
            r
            for r in results
            if r.question_id not in {"FULL_PATH", "FULL_PERSONA_PATH"}
        ]

        rows = []
        for r in trace_rows:
            rows.append(
                {
                    "Run ID": r.run_id,
                    "Runner": r.runner,
                    "Question": r.question_id,
                    "Answer Selected": (
                        f"{r.answer_label} ({r.answer_selected})"
                        if r.answer_label and r.answer_label != r.answer_selected
                        else r.answer_selected
                    ),
                    "Expected": r.expected,
                    "Actual": r.actual,
                    "Status": r.status,
                    "Risk": r.risk,
                    "Path": r.path,
                    "Persona ID": getattr(r, "persona_id", ""),
                    "Persona Name": getattr(r, "persona_name", ""),
                }
            )

        if rows:
            return pd.DataFrame(rows)

        return pd.DataFrame(
            columns=[
                "Run ID",
                "Runner",
                "Question",
                "Answer Selected",
                "Expected",
                "Actual",
                "Status",
                "Risk",
                "Path",
                "Persona ID",
                "Persona Name",
            ]
        )
