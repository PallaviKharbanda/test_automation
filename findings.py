def build_findings(results):
    """
    Only FAIL rows become findings.

    """
    findings = []

    for r in results:
        if r.status != "FAIL":
            continue

        comments = "Live survey behavior did not match the parsed spec."

        findings.append(
            {
                "issue_id": f"F{len(findings) + 1:04d}",
                "run_id": r.run_id,
                "runner": r.runner,
                "question_id": r.question_id,
                "answer_selected": r.answer_selected,
                "answer_label": r.answer_label,
                "expected": r.expected,
                "actual": r.actual,
                "severity": (
                    "Critical" if str(r.expected).lower().startswith("term") else r.risk
                ),
                "comments": comments,
                "path": r.path,
            }
        )

    return findings


def analyze_findings(findings):
    analyses = []

    for f in findings:
        answer_display = f["answer_selected"]

        if f.get("answer_label") and f["answer_label"] != f["answer_selected"]:
            answer_display = f'{f["answer_label"]} ({f["answer_selected"]})'

        analyses.append(
            {
                "issue_id": f["issue_id"],
                "analysis": (
                    f"Live explorer selected {answer_display} at {f['question_id']}. "
                    f"Expected {f['expected']}, but observed {f['actual']}."
                ),
                "recommendation": (
                    "Review the parsed rule, live survey programming, and path-specific conditions for this case."
                ),
                "severity": f["severity"],
            }
        )

    return analyses
