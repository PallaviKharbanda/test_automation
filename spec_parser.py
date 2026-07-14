from __future__ import annotations

from pathlib import Path
from collections import defaultdict
from typing import Any
import json
import re

from openpyxl import load_workbook

QID_RE = re.compile(r"^[A-Za-z][A-Za-z0-9]*(?:_[A-Za-z0-9]+)*$|^_[A-Za-z0-9]+$")

OPS = {
    "=": "eq",
    "==": "eq",
    "eq": "eq",
    "ne": "ne",
    "!=": "ne",
    "<>": "ne",
    "ge": "ge",
    ">=": "ge",
    "gt": "gt",
    ">": "gt",
    "le": "le",
    "<=": "le",
    "lt": "lt",
    "<": "lt",
    "in": "in",
}


def clean(v: Any) -> str:
    if v is None:
        return ""
    s = str(v).replace("\u00a0", " ").strip()
    if re.fullmatch(r"-?\d+\.0", s):
        return s[:-2]
    return re.sub(r"[ \t]+", " ", s)


def norm_col(v: Any) -> str:
    return re.sub(r"[^a-z0-9]+", "_", clean(v).lower()).strip("_")


def is_qid(v: Any) -> bool:
    s = clean(v)
    return bool(s and len(s) <= 80 and " " not in s and QID_RE.match(s))


def is_question_type(v: Any) -> bool:
    s = clean(v).lower()
    return any(x in s for x in ["single", "multi", "open", "grid", "hidden", "info"])


def is_hidden(qtype: str) -> bool:
    return "hidden" in clean(qtype).lower()


def parse_value(v: str) -> Any:
    v = clean(v).strip(" .")
    if v.startswith("(") and v.endswith(")"):
        return [clean(x) for x in v[1:-1].split(",") if clean(x)]
    return v


def parse_predicates(expr: str) -> list[dict[str, Any]]:
    """
    Only parse condition-like substrings, e.g.
    RG_Type = 1
    RG_HidType in (1, 2, 4, 5)
    RG_Year ge 2018

    This intentionally avoids parsing random English phrases.
    """
    expr = clean(expr).strip()
    if not expr:
        return []

    expr = re.sub(r"^(show if|if|where|when)\s+", "", expr, flags=re.I).strip()

    # Case-sensitive left side to avoid parsing "page as" or "this section".
    comp_re = re.compile(
        r"(?P<left>[A-Z][A-Za-z0-9_]*(?:_[A-Za-z0-9]+)*)\s*"
        r"(?P<op>==|!=|<>|>=|<=|=|>|<|eq|ne|ge|gt|le|lt|in)\s*"
        r"(?P<right>\([^)]*\)|[A-Za-z0-9_./-]+)",
        flags=0,
    )

    preds = []
    for m in comp_re.finditer(expr):
        prefix = expr[: m.start()].lower()
        connector = "OR" if prefix.rfind(" or ") > prefix.rfind(" and ") else "AND"
        preds.append(
            {
                "left": clean(m.group("left")),
                "op": OPS.get(m.group("op").lower(), m.group("op").lower()),
                "right": parse_value(m.group("right")),
                "connector": connector,
                "raw": clean(m.group(0)),
            }
        )

    return preds


def condition_obj(raw: str, expr: str | None = None) -> dict[str, Any]:
    expr = raw if expr is None else expr
    preds = parse_predicates(expr)
    return {
        "raw": clean(expr or raw),
        "predicates": preds,
        "unparsed": [] if preds or not clean(expr or raw) else [clean(expr or raw)],
    }


class SpecParser:
    def __init__(
        self,
        spec_path: str | Path,
        specs_sheet: str = "Specs",
        ranges_sheet: str = "Ranges Coding List",
        test_links_sheet: str = "test links",
    ):
        self.spec_path = Path(spec_path)
        self.specs_sheet = specs_sheet
        self.ranges_sheet = ranges_sheet
        self.test_links_sheet = test_links_sheet
        self.wb = load_workbook(self.spec_path, data_only=True)

    @property
    def sheet_names(self) -> list[str]:
        return list(self.wb.sheetnames)

    def sheet(self, name: str):
        for s in self.wb.sheetnames:
            if s.lower().strip() == name.lower().strip():
                return self.wb[s]
        return None

    def header_map(self, ws, preferred_row: int | None = None):
        rows = [preferred_row] if preferred_row else range(1, min(ws.max_row, 20) + 1)
        best_row, best_h, best_score = 1, {}, -1

        for r in rows:
            values = [c.value for c in ws[r]]
            h = {norm_col(v): i for i, v in enumerate(values) if clean(v)}
            score = sum(
                k in h
                for k in [
                    "qid",
                    "qtype",
                    "current_question",
                    "precode",
                    "condition",
                    "brand",
                    "test_link",
                ]
            )
            if score > best_score:
                best_row, best_h, best_score = r, h, score

        return best_row, best_h

    def cell(self, row, idx):
        if idx is None or idx >= len(row):
            return ""
        return clean(row[idx])

    def parse(self) -> dict[str, Any]:
        questions, rules = self.parse_specs()
        self.attach_brand_answers(questions, rules)
        self.attach_answer_level_rules(questions, rules)
        self.attach_derived_rules(questions, rules)

        return {
            "metadata": {
                "source_file": str(self.spec_path),
                "sheets": self.sheet_names,
                "specs_sheet": self.specs_sheet,
                "ranges_sheet": self.ranges_sheet,
            },
            "summary": {
                "question_count": len(questions),
                "answer_count": sum(len(q["answers"]) for q in questions),
                "rule_count": len(rules),
                "derived_variable_count": sum(
                    1 for q in questions if q.get("derived_from")
                ),
            },
            "questions": questions,
            "rules": rules,
        }

    def answer_visibility_from_notes(self, condition: str, notes: str):
        text = clean(" ".join([condition or "", notes or ""]))
        if not text:
            return None

        show_if = []
        hide_if = []

        for part in re.split(r"\n+|;", text):
            part = clean(part)
            low = part.lower()

            if low.startswith("show if"):
                expr = re.sub(r"^show if\s+", "", part, flags=re.I)
                show_if.extend(parse_predicates(expr))

            elif low.startswith("mask if") or low.startswith("mask response choice if"):
                expr = re.sub(
                    r"^(mask if|mask response choice if)\s+",
                    "",
                    part,
                    flags=re.I,
                )
                hide_if.extend(parse_predicates(expr))

        if not show_if and not hide_if:
            return None

        return {
            "source": "Specs",
            "condition": text,
            "show_if": show_if,
            "hide_if": hide_if,
            "mask": False,
        }

    def parse_specs(self):
        ws = self.sheet(self.specs_sheet)
        if ws is None:
            return [], []

        header_row, h = self.header_map(ws)
        qid_i = h.get("qid")
        qtype_i = h.get("qtype")
        text_i = h.get("current_question") or h.get("question_text") or h.get("text")
        prior_i = h.get("prior_question")
        pre_i = h.get("precode")
        cond_i = h.get("condition")
        width_i = h.get("field_width")
        notes_i = h.get("notes_for_2026") or h.get("notes")

        questions = []
        rules = []
        current_q = None
        answer_id = 1

        for row_num in range(header_row + 1, ws.max_row + 1):
            row = tuple(c.value for c in ws[row_num])

            qid = self.cell(row, qid_i)
            qtype = self.cell(row, qtype_i)
            text = self.cell(row, text_i)
            precode = self.cell(row, pre_i)
            condition = self.cell(row, cond_i)
            notes = self.cell(row, notes_i)

            if not any([qid, qtype, text, precode, condition, notes]):
                continue

            raw = {
                "qid": qid,
                "qtype": qtype,
                "text": text,
                "prior_question": self.cell(row, prior_i),
                "precode": precode,
                "condition": condition,
                "field_width": self.cell(row, width_i),
                "notes": notes,
                "row": row_num,
            }

            if text.startswith("<") and "break" in text.lower():
                rules.append(
                    self.rule(
                        "page_break",
                        current_q["id"] if current_q else "",
                        "",
                        text,
                        row_num,
                    )
                )
                continue
            # Special case: spec encodes this checkbox as a question id,
            # but live survey exposes it as question RG_Review_No with option _1.
            if qid == "RG_Review_No_1":
                current_q = {
                    "id": "RG_Review_No",
                    "text": text,
                    "qtype": qtype,
                    "raw": raw,
                    "respondent_visible": not is_hidden(qtype),
                    "derived": False,
                    "derived_from": [],
                    "answers": [],
                }

                current_q["answers"].append(
                    {
                        "id": f"A{answer_id:04d}",
                        "question_id": "RG_Review_No",
                        "code": "_1",
                        "label": text,
                        "current_label": text,
                        "prior_label": self.cell(row, prior_i),
                        "value_range": precode,
                        "source": "Specs",
                    }
                )

                answer_id += 1
                questions.append(current_q)
                continue
            starts_question = (
                qid
                and is_qid(qid)
                and not qid.startswith("_")
                and (is_question_type(qtype) or text)
            )

            if starts_question:
                current_q = {
                    "id": qid,
                    "text": text,
                    "qtype": qtype,
                    "raw": raw,
                    "respondent_visible": not is_hidden(qtype),
                    "derived": is_hidden(qtype),
                    "derived_from": [],
                    "answers": [],
                }
                questions.append(current_q)

                for r in self.parse_condition_rules(
                    qid, "", condition, row_num, raw, text, qtype
                ):
                    rules.append(r)
                for r in self.parse_condition_rules(
                    qid, "", notes, row_num, raw, text, qtype
                ):
                    rules.append(r)

                continue

            if current_q and (precode or (qid and qid.startswith("_"))):
                code = clean(qid) if qid.startswith("_") else clean(precode)
                label = text or code
                ans = {
                    "id": f"A{answer_id:04d}",
                    "question_id": current_q["id"],
                    "code": code,
                    "label": label,
                    "current_label": text,
                    "prior_label": self.cell(row, prior_i),
                    "value_range": precode,
                    "source": "Specs",
                }
                visibility = self.answer_visibility_from_notes(condition, notes)
                if visibility:
                    ans["visibility"] = visibility
                answer_id += 1
                current_q["answers"].append(ans)

                for r in self.parse_condition_rules(
                    current_q["id"],
                    code,
                    condition,
                    row_num,
                    raw,
                    label,
                    qtype or current_q["qtype"],
                ):
                    rules.append(r)
                for r in self.parse_condition_rules(
                    current_q["id"],
                    code,
                    notes,
                    row_num,
                    raw,
                    label,
                    qtype or current_q["qtype"],
                ):
                    rules.append(r)

        return questions, rules

    def parse_condition_rules(self, qid, code, text, row, raw, label, qtype):
        text = clean(text)
        if not text:
            return []

        rules = []
        low = text.lower()

        if "required" in low:
            rules.append(self.rule("required", qid, "true", "Required.", row, raw=raw))

        # Show dynamically ... if CONDITION
        if "show dynamically" in low and " if " in low:
            cond = re.split(r"\bif\b", text, maxsplit=1, flags=re.I)[1]
            preds = parse_predicates(cond)
            for p in preds:
                values = p["right"] if isinstance(p["right"], list) else [p["right"]]
                for v in values:
                    rules.append(
                        self.rule(
                            "show",
                            qid,
                            "visible",
                            text,
                            row,
                            source_qid=p["left"],
                            source_code=str(v),
                            condition_expr=cond,
                            raw=raw,
                            severity="High",
                        )
                    )

        # If A = x then B = y
        m = re.search(
            r"if\s+(.+?)\s+then\s+([A-Z][A-Za-z0-9_]*)\s*=\s*([A-Za-z0-9_.-]+)",
            text,
            flags=re.I,
        )
        if m:
            rules.append(
                self.rule(
                    "set_value",
                    m.group(2),
                    clean(m.group(3)).rstrip("."),
                    text,
                    row,
                    condition_expr=m.group(1),
                    raw=raw,
                )
            )

        for m in re.finditer(
            r"(?:for\s+(?P<context>[A-Z]+):\s*)?"
            r"if\s+(?P<source_qid>[A-Z][A-Za-z0-9_]*)\s*=\s*(?P<source_code>[A-Za-z0-9_.-]+)"
            r"\s*,?\s*skip to\s+(?P<target>[A-Z][A-Za-z0-9_]*)",
            text,
            flags=re.I,
        ):
            rules.append(
                self.rule(
                    "skip",
                    m.group("target"),
                    "",
                    m.group(0),
                    row,
                    source_qid=m.group("source_qid"),
                    source_code=m.group("source_code").rstrip("."),
                    condition_expr=m.group(0),
                    raw={**raw, "context": clean(m.group("context") or "")},
                    severity="High",
                )
            )

        # If QID = code, exit this section / terminate
        if re.search(r"exit this section|terminate|screen out|ineligible", low):
            preds = parse_predicates(text)
            source_qid = preds[0]["left"] if preds else qid
            source_code = str(preds[0]["right"]) if preds else code
            rules.append(
                self.rule(
                    "terminate",
                    "Terminate",
                    "",
                    text,
                    row,
                    source_qid=source_qid,
                    source_code=source_code,
                    condition_expr=text,
                    raw=raw,
                    severity="Critical",
                )
            )

        if "capture write" in low or "write-in" in low or "write in" in low:
            target = f"{qid}_{code}" if code else qid
            rules.append(
                self.rule(
                    "capture_write_in",
                    target,
                    "true",
                    text,
                    row,
                    condition_expr=text,
                    raw=raw,
                )
            )

        # Mask question, but do not invent fake predicates from "auto-filling"
        if "mask this question" in low:
            rules.append(
                self.rule("mask", qid, "hidden", text, row, condition_expr="", raw=raw)
            )

        return rules

    def rule(
        self,
        rule_type,
        target,
        value,
        raw_text,
        row,
        *,
        source_qid="",
        source_code="",
        condition_expr=None,
        raw=None,
        severity="Medium",
        sheet=None,
    ):
        return {
            "id": f"{'B' if sheet == self.ranges_sheet else 'S'}{row:04d}_{rule_type}",
            "rule_type": rule_type,
            "target": clean(target),
            "value": clean(value),
            "source_qid": clean(source_qid),
            "source_code": clean(source_code).rstrip("."),
            "condition": condition_obj(raw_text, condition_expr),
            "raw": clean(raw_text),
            "sheet": sheet or self.specs_sheet,
            "row": row,
            "applies_to": clean(target),
            "severity": severity,
            "meta": {"row_raw": raw or {}},
        }

    def attach_brand_answers(self, questions, rules):
        ws = self.sheet(self.ranges_sheet)
        if ws is None:
            return

        brand_q = next((q for q in questions if q["id"] == "RG_Brand"), None)
        if brand_q is None:
            brand_q = {
                "id": "RG_Brand",
                "text": "RG_Brand",
                "qtype": "Single",
                "raw": {},
                "respondent_visible": True,
                "derived": False,
                "derived_from": [],
                "answers": [],
            }
            questions.append(brand_q)

        header_row, h = self.header_map(ws, preferred_row=1)
        brand_i = h.get("brand", 0)
        pre_i = h.get("precode", 1)
        cond_i = h.get("conditions", h.get("condition", 2))
        notes_i = h.get("2026_notes") or h.get("notes")

        existing = {a["code"] for a in brand_q["answers"]}

        for row_num in range(header_row + 1, ws.max_row + 1):
            row = tuple(c.value for c in ws[row_num])
            brand = self.cell(row, brand_i)
            code = self.cell(row, pre_i)
            cond = self.cell(row, cond_i)
            notes = self.cell(row, notes_i)

            if not brand or not code or code in existing:
                continue

            mask = bool(re.search(r"\bmask brand\b", cond, flags=re.I))
            preds = [] if mask else parse_predicates(cond)

            visibility = {
                "source": "Ranges Coding List",
                "condition": cond,
                "show_if": preds,
                "hide_if": [],
                "mask": mask,
            }

            raw = {
                "brand": brand,
                "code": code,
                "condition": cond,
                "notes": notes,
                "predicates": preds,
                "mask_brand": str(mask),
                "row": row_num,
            }

            brand_q["answers"].append(
                {
                    "id": f"B{len([a for a in brand_q['answers'] if a['id'].startswith('B')]) + 1:04d}",
                    "question_id": "RG_Brand",
                    "code": code,
                    "label": brand,
                    "source": "Range Coding List",
                    "visibility": visibility,
                    "raw": raw,
                }
            )
            existing.add(code)

            rules.append(
                {
                    "id": f"B{row_num:04d}_{'brand_mask' if mask else 'brand_show'}",
                    "rule_type": "brand_mask" if mask else "brand_show",
                    "target": "RG_Brand",
                    "value": code,
                    "source_qid": "",
                    "source_code": "",
                    "condition": condition_obj(cond),
                    "raw": cond,
                    "sheet": self.ranges_sheet,
                    "row": row_num,
                    "applies_to": "RG_Brand",
                    "severity": "High",
                    "meta": {"brand": brand, "notes": notes},
                }
            )

    def attach_answer_level_rules(self, questions, rules):
        display_id = 1
        flow_id = 1

        for q in questions:
            for a in q["answers"]:
                qid = a["question_id"]
                code = a["code"]

                for r in rules:
                    if (
                        r["rule_type"] == "show"
                        and r["source_qid"] == qid
                        and r["source_code"] == code
                    ):
                        a.setdefault("display_rules", []).append(
                            {
                                "id": f"D{display_id:04d}",
                                "question_id": qid,
                                "answer": code,
                                "expected_next": r["target"],
                                "condition": r["raw"],
                                "severity": r["severity"],
                                "answer_label": a["label"],
                            }
                        )
                        display_id += 1

                    if (
                        r["rule_type"] in {"terminate", "skip"}
                        and r["source_qid"] == qid
                        and r["source_code"] == code
                    ):
                        flow_rule = {
                            "id": f"R{flow_id:04d}",
                            "question_id": qid,
                            "answer": code,
                            "expected_next": r["target"],
                            "rule_type": r["rule_type"],
                            "context": r.get("meta", {})
                            .get("row_raw", {})
                            .get("context", ""),
                            "condition": r["raw"],
                            "severity": r["severity"],
                            "answer_label": a["label"],
                        }

                        a.setdefault("flow_rules", []).append(flow_rule)

                        # Optional backward-compatible single rule
                        if "flow_rule" not in a:
                            a["flow_rule"] = flow_rule

                        flow_id += 1

    def attach_derived_rules(self, questions, rules):
        by_target = defaultdict(list)

        for r in rules:
            if r["rule_type"] != "set_value":
                continue
            by_target[r["target"]].append(
                {
                    "condition": r["condition"]["raw"],
                    "set_value": r["value"].rstrip("."),
                    "predicates": r["condition"]["predicates"],
                    "raw": r["raw"],
                    "source_sheet": r["sheet"],
                    "source_row": r["row"],
                }
            )

        known = {q["id"] for q in questions}

        for q in questions:
            if q["id"] in by_target:
                q["derived"] = True
                q["derived_from"] = by_target[q["id"]]

        for target, derived_from in by_target.items():
            if target not in known:
                questions.append(
                    {
                        "id": target,
                        "text": target,
                        "qtype": "Hidden Derived",
                        "raw": {},
                        "respondent_visible": False,
                        "derived": True,
                        "derived_from": derived_from,
                        "answers": [],
                    }
                )

    def write_outputs(self, out_dir: str | Path):
        out = Path(out_dir)
        out.mkdir(parents=True, exist_ok=True)
        path = out / "parsed_spec.json"
        path.write_text(
            json.dumps(self.parse(), indent=2, ensure_ascii=False), encoding="utf-8"
        )
        return {"parsed_spec.json": str(path)}


if __name__ == "__main__":
    import argparse

    ap = argparse.ArgumentParser()
    ap.add_argument("spec")
    ap.add_argument("--out", default="outputs/parser")
    args = ap.parse_args()

    parser = SpecParser(args.spec)
    paths = parser.write_outputs(args.out)
    print(paths)
