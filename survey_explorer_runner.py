from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
from typing import Any
import re


def normalize_qid(qid: object) -> str:
    text = str(qid or "").strip()
    return text[4:] if text.startswith("hid_") else text


def normalize_code(code: object) -> str:
    return str(code or "").strip()


@dataclass(frozen=True)
class LiveOption:
    qid: str
    raw_qid: str
    code: str
    label: str
    control_type: str
    selector: str = ""

    def key(self) -> tuple[str, str]:
        return (normalize_qid(self.qid), normalize_code(self.code))

    def path_key(self) -> tuple[str, str, str]:
        return (normalize_qid(self.qid), normalize_code(self.code), self.control_type)

    def display(self) -> str:
        label = self.label or self.code
        return f"{self.qid}={label} ({self.code})"


@dataclass
class ExecutionResult:
    run_id: str
    runner: str
    purpose: str
    question_id: str
    answer_selected: str
    answer_label: str
    expected: str
    actual: str
    status: str
    risk: str
    path: str = ""
    persona_id: str = ""
    persona_name: str = ""
    persona_type: str = ""


class SurveyExplorerRunner:

    def __init__(
        self,
        url: str,
        headless: bool = True,
        timeout_ms: int = 10000,
        max_depth: int = 30,
        max_experiments: int = 10000,
        demo_mode: bool = False,
    ):
        self.url = url
        self.headless = headless
        self.timeout_ms = timeout_ms
        self.max_depth = max_depth
        self.max_experiments = max_experiments
        self.demo_mode = demo_mode

    # ------------------------------------------------------------------
    # Page discovery
    # ------------------------------------------------------------------

    def _visible_questions(self, page):
        questions = []
        locator = page.locator(".cf-question")
        seen = set()

        for i in range(locator.count()):
            q = locator.nth(i)
            try:
                if not q.is_visible(timeout=500):
                    continue
            except Exception:
                continue

            raw_qid = q.get_attribute("id") or ""
            qid = normalize_qid(raw_qid)

            if (
                qid.endswith("_text")
                or qid.endswith("_instruction")
                or qid.endswith("_content")
                or re.search(r"_\d+(?:_text)?$", qid)
            ):
                continue

            if not qid or qid in {"iMockIntro", "iMockEnd"}:
                continue

            if qid in seen:
                continue
            seen.add(qid)
            questions.append((raw_qid, qid, q))

        return questions

    def _click_next(self, page) -> bool:
        selectors = [
            ".cf-navigation-next",
            "button:has-text('Next')",
            "input[type=submit]",
            "button[type=submit]",
            "a:has-text('Next')",
        ]
        for selector in selectors:
            btn = page.locator(selector).first
            try:
                if btn.count() == 0:
                    continue
                btn.click(force=True, timeout=3000)
                try:
                    page.wait_for_load_state("domcontentloaded", timeout=5000)
                except Exception:
                    pass
                page.wait_for_timeout(500)
                return True
            except Exception:
                continue
        return False

    def _options_for_question(
        self, question, raw_qid: str, qid: str
    ) -> list[LiveOption]:
        options: list[LiveOption] = []

        select = question.locator("select")
        if select.count() > 0:
            select_id = select.first.get_attribute("id") or f"{raw_qid}_input"
            option_nodes = select.first.locator("option")
            for i in range(option_nodes.count()):
                option = option_nodes.nth(i)
                code = normalize_code(option.get_attribute("value"))
                label = option.inner_text().strip()
                if code:
                    options.append(
                        LiveOption(
                            qid=normalize_qid(qid),
                            raw_qid=raw_qid,
                            code=code,
                            label=label,
                            control_type="dropdown",
                            selector=f"#{select_id}",
                        )
                    )
            return options
        number_inputs = question.locator("input.cf-numeric-answer__input")
        if number_inputs.count() > 0:
            inp = number_inputs.first
            input_id = inp.get_attribute("id") or f"{raw_qid}_input"

            return [
                LiveOption(
                    qid=normalize_qid(qid),
                    raw_qid=raw_qid,
                    code=str(v),
                    label=f"{v} days",
                    control_type="open",
                    selector=f"#{input_id}",
                )
                for v in range(0, 8)
            ]

        items = question.locator(".cf-single-answer")

        for i in range(items.count()):
            item = items.nth(i)
            item_id = item.get_attribute("id") or ""
            if not item_id:
                continue

            code = ""
            for prefix in (f"{raw_qid}_", f"hid_{qid}_", f"{qid}_"):
                if item_id.startswith(prefix):
                    code = item_id.replace(prefix, "", 1)
                    break
            code = normalize_code(code)

            label = (
                item.inner_text().strip() or item.get_attribute("aria-label") or ""
            ).strip()
            if code:
                options.append(
                    LiveOption(
                        qid=normalize_qid(qid),
                        raw_qid=raw_qid,
                        code=code,
                        label=label,
                        control_type="single",
                        selector=f"#{item_id}",
                    )
                )
        multi_items = question.locator(".cf-multi-answer")
        for i in range(multi_items.count()):
            item = multi_items.nth(i)
            item_id = item.get_attribute("id") or ""
            if not item_id:
                continue

            code = ""
            for prefix in (f"{raw_qid}_", f"{qid}_"):
                if item_id.startswith(prefix):
                    code = item_id.replace(prefix, "", 1)
                    break

            code = normalize_code(code)

            label = (
                item.inner_text().strip() or item.get_attribute("aria-label") or ""
            ).strip()

            if code:
                options.append(
                    LiveOption(
                        qid=normalize_qid(qid),
                        raw_qid=raw_qid,
                        code=code,
                        label=label,
                        control_type="multi",
                        selector=f"#{item_id}",
                    )
                )
        inputs = question.locator("input[type=radio], input[type=checkbox]")
        existing = {x.path_key() for x in options}
        for i in range(inputs.count()):
            inp = inputs.nth(i)
            input_id = inp.get_attribute("id") or ""
            name = inp.get_attribute("name") or raw_qid
            code = normalize_code(inp.get_attribute("value") or "")
            if not code and input_id:
                prefix = f"{raw_qid}_"
                code = (
                    input_id.replace(prefix, "", 1)
                    if input_id.startswith(prefix)
                    else input_id.rsplit("_", 1)[-1]
                )
            if not code:
                continue

            label = inp.get_attribute("aria-label") or ""
            if input_id and not label:
                try:
                    label = (
                        question.locator(f"label[for='{input_id}']")
                        .first.inner_text(timeout=500)
                        .strip()
                    )
                except Exception:
                    label = ""

            selector = (
                f"#{input_id}" if input_id else f"input[name='{name}'][value='{code}']"
            )
            opt = LiveOption(
                qid=normalize_qid(qid),
                raw_qid=raw_qid,
                code=code,
                label=label.strip(),
                control_type="input",
                selector=selector,
            )
            if opt.path_key() not in existing:
                options.append(opt)
                existing.add(opt.path_key())
        text_inputs = question.locator("textarea:visible, input[type='text']:visible")
        if text_inputs.count() > 0 and not options:
            inp = text_inputs.first
            input_id = inp.get_attribute("id") or f"{raw_qid}_input"

            return [
                LiveOption(
                    qid=normalize_qid(qid),
                    raw_qid=raw_qid,
                    code="TEST_TEXT",
                    label="Test text",
                    control_type="open_text",
                    selector=f"#{input_id}",
                )
            ]
        return options

    def _all_options_on_page(self, page) -> list[LiveOption]:
        out: list[LiveOption] = []
        for raw_qid, qid, question in self._visible_questions(page):
            out.extend(self._options_for_question(question, raw_qid, qid))
        return out

    # ------------------------------------------------------------------
    # Parsed spec index and generic rule evaluation
    # ------------------------------------------------------------------

    def _spec_options_by_qid(
        self, parsed_spec: dict[str, Any]
    ) -> dict[str, dict[str, dict[str, Any]]]:
        out: dict[str, dict[str, dict[str, Any]]] = {}
        for q in parsed_spec.get("questions", []):
            qid = normalize_qid(q.get("id", ""))
            if not qid:
                continue
            for a in q.get("answers", []):
                code = normalize_code(a.get("code", ""))
                if code:
                    out.setdefault(qid, {})[code] = a
        return out

    def _known_spec_options(self, parsed_spec: dict[str, Any]) -> set[tuple[str, str]]:
        out = {
            (qid, code)
            for qid, answers in self._spec_options_by_qid(parsed_spec).items()
            for code in answers
        }

        for q in parsed_spec.get("questions", []):
            qid = normalize_qid(q.get("id", ""))
            qtype = str(q.get("qtype", "")).lower()

            if not qid or "open" not in qtype:
                continue

            # Allow numeric open inputs like RG_Use
            for v in range(0, 8):
                out.add((qid, str(v)))

            # Also allow free-text open inputs like RG_Review
            out.add((qid, "TEST_TEXT"))

        return out

    def _path_state(self, path: tuple[LiveOption, ...]) -> dict[str, str]:
        return {
            normalize_qid(option.qid): normalize_code(option.code) for option in path
        }

    def _path_context(self, path: tuple[LiveOption, ...]) -> str:
        state = self._path_state(path)

        # Adjust the value if RG_Prior uses a different code for "Yes"
        if state.get("RG_Prior") == "1":
            return "PRIOR"

        return "CURRENT"

    def _right_values(self, value: Any) -> set[str]:
        if isinstance(value, list):
            return {normalize_code(v) for v in value}
        return {normalize_code(value)}

    def _predicate_matches(self, pred: dict[str, Any], state: dict[str, str]) -> bool:
        left = normalize_qid(pred.get("left", ""))
        op = str(pred.get("op", "eq")).lower()
        actual = normalize_code(state.get(left, ""))
        rights = self._right_values(pred.get("right", ""))

        if op in {"eq", "=", "==", "is"}:
            return actual in rights
        if op in {"ne", "!=", "<>", "not"}:
            return actual not in rights
        if op == "in":
            return actual in rights
        if op == "answered":
            return bool(actual)
        if op in {"gt", "ge", "lt", "le", ">", ">=", "<", "<="}:
            try:
                a = float(actual)
                b = float(next(iter(rights)))
            except Exception:
                return False
            if op in {"gt", ">"}:
                return a > b
            if op in {"ge", ">="}:
                return a >= b
            if op in {"lt", "<"}:
                return a < b
            if op in {"le", "<="}:
                return a <= b
        return False

    def _condition_matches(
        self, condition: dict[str, Any] | None, state: dict[str, str]
    ) -> bool:
        if not condition:
            return True
        preds = condition.get("predicates", []) if isinstance(condition, dict) else []
        if not preds:
            return True

        result = None
        for pred in preds:
            matched = self._predicate_matches(pred, state)
            connector = str(pred.get("connector", "AND")).upper()
            if result is None:
                result = matched
            elif connector == "OR":
                result = result or matched
            else:
                result = result and matched
        return bool(result)

    def _evaluate_state(
        self, path: tuple[LiveOption, ...], parsed_spec: dict[str, Any]
    ) -> dict[str, str]:
        state = self._path_state(path)
        changed = True
        while changed:
            changed = False
            for q in parsed_spec.get("questions", []):
                target = normalize_qid(q.get("id", ""))
                for rule in q.get("derived_from", []):
                    condition = {
                        "raw": rule.get("condition", ""),
                        "predicates": rule.get("predicates", []),
                    }
                    if self._condition_matches(condition, state):
                        value = normalize_code(rule.get("set_value", ""))
                        if target and value and state.get(target) != value:
                            state[target] = value
                            changed = True
        return state

    def _visibility_matches(
        self, visibility: dict[str, Any] | None, state: dict[str, str]
    ) -> bool:
        if not visibility:
            return True

        show_if = visibility.get("show_if", []) or []
        hide_if = visibility.get("hide_if", []) or []
        mask = bool(visibility.get("mask", False))

        if mask:
            return False
        if show_if and not all(self._predicate_matches(p, state) for p in show_if):
            return False
        if hide_if and any(self._predicate_matches(p, state) for p in hide_if):
            return False
        return True

    def _expected_visible_codes_for_qid(
        self, parsed_spec: dict[str, Any], qid: str, path: tuple[LiveOption, ...]
    ) -> set[str]:
        qid = normalize_qid(qid)
        state = self._evaluate_state(path, parsed_spec)
        expected: set[str] = set()

        context = self._path_context(path)

        question = None
        for q in parsed_spec.get("questions", []):
            if normalize_qid(q.get("id", "")) == qid:
                question = q
                break

        if not question:
            return expected

        qtype = str(question.get("qtype", "")).lower()

        if "open text" in qtype:
            return {"TEST_TEXT"}

        if "open" in qtype:
            return {str(v) for v in range(0, 8)}
        for answer in question.get("answers", []):
            if qid != "RG_Brand":
                if context == "CURRENT" and not answer.get("current_label"):
                    continue

                if context == "PRIOR" and not answer.get("prior_label"):
                    continue

            code = normalize_code(answer.get("code", ""))

            if qid == "RG_Brand" and code == "999":
                continue

            if code and self._visibility_matches(answer.get("visibility"), state):
                expected.add(code)

        return expected

    # ------------------------------------------------------------------
    # Actions and replay
    # ------------------------------------------------------------------
    def _matching_option(
        self, options: list[LiveOption], target: LiveOption
    ) -> LiveOption | None:
        target_qid = normalize_qid(target.qid)
        target_code = normalize_code(target.code)

        target_codes = {target_code}
        if target_code.startswith("_"):
            target_codes.add(target_code[1:])
        else:
            target_codes.add(f"_{target_code}")

        for candidate in options:
            cand_qid = normalize_qid(candidate.qid)
            cand_code = normalize_code(candidate.code)

            cand_codes = {cand_code}
            if cand_code.startswith("_"):
                cand_codes.add(cand_code[1:])
            else:
                cand_codes.add(f"_{cand_code}")

            if cand_qid == target_qid and cand_codes & target_codes:
                return candidate

        return None

    def _filter_known_options(self, options, known_spec_options):
        if not known_spec_options:
            return options

        filtered = []
        for opt in options:
            key = opt.key()
            alt_key = (normalize_qid(opt.qid), f"_{normalize_code(opt.code)}")

            if key in known_spec_options:
                filtered.append(opt)
            elif alt_key in known_spec_options:
                filtered.append(
                    LiveOption(
                        qid=opt.qid,
                        raw_qid=opt.raw_qid,
                        code=alt_key[1],
                        label=opt.label,
                        control_type=opt.control_type,
                        selector=opt.selector,
                    )
                )

        return filtered

    def _unanswered_options(
        self, page, path: tuple[LiveOption, ...], known_spec_options=None
    ) -> list[LiveOption]:
        answered_qids = {normalize_qid(choice.qid) for choice in path}
        options = self._filter_known_options(
            self._all_options_on_page(page), known_spec_options
        )
        unanswered = [
            opt for opt in options if normalize_qid(opt.qid) not in answered_qids
        ]
        if not unanswered:
            return []
        next_qid = normalize_qid(unanswered[0].qid)
        return [opt for opt in unanswered if normalize_qid(opt.qid) == next_qid]

    def _fill_other_write_in(self, page, option: LiveOption) -> None:
        qid = normalize_qid(option.qid)
        code = normalize_code(option.code)
        code = code[1:] if code.startswith("_") else code

        selectors = [
            f"#{qid}_{code}_other",
            f"#hid_{qid}_{code}_other",
        ]

        for selector in selectors:
            other = page.locator(selector).first

            if other.count() == 0:
                continue

            try:
                other.wait_for(state="visible", timeout=3000)
                other.fill("Test Other", timeout=3000)
                other.press("Tab")
                page.wait_for_timeout(300)
                return
            except Exception:
                continue

    def _select_option(self, page, option: LiveOption) -> bool:
        try:
            if option.control_type == "dropdown":
                loc = page.locator(option.selector).first
                if loc.count() == 0:
                    return False
                page.select_option(option.selector, value=option.code, timeout=3000)
                try:
                    loc.dispatch_event("change")
                    loc.dispatch_event("blur")
                except Exception:
                    pass
                page.wait_for_timeout(500)
                return True

            if option.control_type == "open":
                loc = page.locator(option.selector).first
                if loc.count() == 0:
                    return False

                loc.click(force=True, timeout=3000)
                loc.fill("")
                loc.type(option.code, delay=50)

                try:
                    loc.press("Tab")
                    loc.dispatch_event("input")
                    loc.dispatch_event("change")
                    loc.dispatch_event("blur")
                except Exception:
                    pass

                page.wait_for_timeout(500)
                return True

            if option.control_type == "multi":
                loc = page.locator(option.selector).first
                if loc.count() == 0:
                    return False

                cls = loc.get_attribute("class") or ""
                checked = loc.get_attribute("aria-checked") or ""

                # Already selected: do NOT click again.
                if "cf-multi-answer--selected" in cls or checked == "true":
                    self._fill_other_write_in(page, option)
                    page.wait_for_timeout(500)
                    return True

                loc.scroll_into_view_if_needed(timeout=3000)
                loc.click(force=True, timeout=3000)

                page.wait_for_function(
                    """el => el.classList.contains('cf-multi-answer--selected') || el.getAttribute('aria-checked') === 'true'""",
                    arg=loc.element_handle(),
                    timeout=3000,
                )

                page.wait_for_timeout(500)
                self._fill_other_write_in(page, option)
                return True

            if option.control_type == "open_text":
                loc = page.locator(option.selector).first
                if loc.count() == 0:
                    return False

                loc.click(force=True, timeout=3000)
                loc.fill("")
                loc.type("This is a test review for validation.", delay=20)

                try:
                    loc.press("Tab")
                    loc.dispatch_event("input")
                    loc.dispatch_event("change")
                    loc.dispatch_event("blur")
                except Exception:
                    pass

                page.wait_for_timeout(500)
                return True
            '''if option.control_type == "multi":
                loc = page.locator(option.selector).first
                if loc.count() == 0:
                    return False

                if normalize_qid(option.qid) == "RG_Problems":
                    target_code = normalize_code(option.code).lstrip("_")
                    selected = page.locator("#RG_Problems .cf-multi-answer--selected")

                    for i in range(selected.count()):
                        item = selected.nth(i)
                        item_id = item.get_attribute("id") or ""
                        selected_code = item_id.rsplit("_", 1)[-1]

                        if selected_code != target_code:
                            item.click(force=True, timeout=3000)
                            page.wait_for_timeout(200)

                cls = loc.get_attribute("class") or ""
                checked = loc.get_attribute("aria-checked") or ""

                if "cf-multi-answer--selected" in cls or checked == "true":
                    self._fill_other_write_in(page, option)
                    page.wait_for_timeout(500)
                    return True

                loc.scroll_into_view_if_needed(timeout=3000)
                loc.click(force=True, timeout=3000)

                page.wait_for_function(
                    """el => el.classList.contains('cf-multi-answer--selected') || el.getAttribute('aria-checked') === 'true'""",
                    arg=loc.element_handle(),
                    timeout=3000,
                )

                page.wait_for_timeout(500)
                self._fill_other_write_in(page, option)
                return True'''

            if option.control_type in {"single", "input"}:
                selectors = [
                    option.selector,
                    f"[id='hid_{option.qid}_{option.code}']",
                    f"[id='{option.qid}_{option.code}']",
                    f"input[name='hid_{option.qid}'][value='{option.code}']",
                    f"input[name='{option.qid}'][value='{option.code}']",
                    f"input[id='hid_{option.qid}_{option.code}']",
                    f"input[id='{option.qid}_{option.code}']",
                    f"label[for='hid_{option.qid}_{option.code}']",
                    f"label[for='{option.qid}_{option.code}']",
                ]
                seen = set()
                for selector in selectors:
                    if not selector or selector in seen:
                        continue
                    seen.add(selector)
                    loc = page.locator(selector).first
                    if loc.count() == 0:
                        continue
                    try:
                        if option.control_type == "input":
                            loc.check(force=True, timeout=3000)
                        else:
                            loc.click(force=True, timeout=3000)
                        page.wait_for_timeout(500)

                        self._fill_other_write_in(page, option)
                        return True
                    except Exception:
                        try:
                            loc.click(force=True, timeout=3000)
                            page.wait_for_timeout(500)
                            return True
                        except Exception:
                            continue
        except Exception:
            return False
        return False

    def _open_start_state(self, browser):
        page = browser.new_page()
        page.set_default_timeout(self.timeout_ms)
        try:
            page.goto(self.url, wait_until="domcontentloaded", timeout=self.timeout_ms)
            page.wait_for_timeout(400)
            return page
        except Exception:
            try:
                page.close()
            except Exception:
                pass
            return None

    def _is_terminal_or_info_page(self, page) -> bool:
        try:
            body = page.locator("body").inner_text(timeout=3000).lower()
        except Exception:
            return False
        terminal_words = [
            "thank you",
            "survey is now closed",
            "you do not qualify",
            "thanks for your interest",
            "complete",
            "completed",
            "terminated",
        ]
        return any(word in body for word in terminal_words)

    def _advance_past_info_pages(self, page, max_pages: int = 5) -> bool:
        for _ in range(max_pages):
            if self._all_options_on_page(page):
                return True

            visible_qids = [qid for _, qid, _ in self._visible_questions(page)]

            if visible_qids:

                return True

            if self._is_terminal_or_info_page(page):
                return False

            if not self._click_next(page):
                return False

        return False

    def _advance_past_answered_seed_questions(
        self,
        page,
        path: tuple[LiveOption, ...],
        known_spec_options,
        max_pages: int = 5,
    ):
        for _ in range(max_pages):
            page_options = self._unanswered_options(page, path, known_spec_options)

            if page_options:
                return page_options

            visible_qids = {
                normalize_qid(qid) for _, qid, _ in self._visible_questions(page)
            }

            answered_qids = {normalize_qid(choice.qid) for choice in path}

            # If current visible question is not already answered by seed,
            # stop and let normal runner validate/explore it.
            if not visible_qids or not visible_qids.issubset(answered_qids):
                return page_options

            if not self._click_next(page):
                return page_options

            self._advance_past_info_pages(page)

        return self._unanswered_options(page, path, known_spec_options)

    def _replay_path(self, browser, path: tuple[LiveOption, ...]):

        page = self._open_start_state(browser)
        if page is None:
            return None, False
        self._advance_past_info_pages(page)

        for idx, option in enumerate(path):
            match = self._matching_option(self._all_options_on_page(page), option)
            advance_attempts = 0
            while match is None and advance_attempts < 5:
                if self._is_terminal_or_info_page(page):
                    return page, False
                if not self._click_next(page):
                    return page, False
                self._advance_past_info_pages(page)
                match = self._matching_option(self._all_options_on_page(page), option)
                advance_attempts += 1

            if match is None or not self._select_option(page, match):
                return page, False

            if idx + 1 < len(path):
                next_option = path[idx + 1]
                page.wait_for_timeout(500)
                if self._matching_option(self._all_options_on_page(page), next_option):
                    continue

                if not self._click_next(page):
                    return page, False
                self._advance_past_info_pages(page)

        return page, True

    # ------------------------------------------------------------------
    # Validation rows
    # ------------------------------------------------------------------

    def _describe_path(self, path: tuple[LiveOption, ...]) -> str:
        return " > ".join(option.display() for option in path)

    def _validate_visible_questions_per_path(
        self,
        *,
        current_qids: list[str],
        path: tuple[LiveOption, ...],
        seen_visible_question_validations: set[tuple[str, str]],
        results: list[ExecutionResult],
        row_id: int,
    ) -> int:
        path_text = self._describe_path(path)
        path_key = path_text or "START"

        for qid in current_qids:
            qid = normalize_qid(qid)
            if not qid:
                continue
            key = (path_key, qid)
            if key in seen_visible_question_validations:
                continue
            seen_visible_question_validations.add(key)

            row_id += 1
            exp_id = f"EXP{row_id:04d}"
            print(f"{exp_id}: DISPLAY_VISIBLE {qid} path={path_key} [PASS]")
            results.append(
                ExecutionResult(
                    run_id=exp_id,
                    runner="Question Visibility Validation",
                    purpose="Confirm visible question is displayed on this path",
                    question_id=qid,
                    answer_selected="",
                    answer_label="",
                    expected=f"{qid} visible",
                    actual=f"{qid} visible",
                    status="PASS",
                    risk="Low",
                    path=path_text,
                )
            )
        return row_id

    def _validate_visible_options_once(
        self,
        *,
        parsed_spec: dict[str, Any],
        page_options: list[LiveOption],
        path: tuple[LiveOption, ...],
        seen_option_validations: set[tuple],
        results: list[ExecutionResult],
        row_id: int,
    ) -> int:
        grouped: dict[str, list[LiveOption]] = {}
        for opt in page_options:
            qid = normalize_qid(opt.qid)
            if qid:
                grouped.setdefault(qid, []).append(opt)

        for qid, opts in grouped.items():
            live_codes = {
                normalize_code(opt.code) for opt in opts if normalize_code(opt.code)
            }
            if not live_codes:
                continue

            expected_codes = self._expected_visible_codes_for_qid(
                parsed_spec, qid, path
            )

            normalized_live_codes = set()

            for code in live_codes:
                if f"_{code}" in expected_codes:
                    normalized_live_codes.add(f"_{code}")
                else:
                    normalized_live_codes.add(code)

            validation_key = (
                qid,
                tuple(sorted(normalized_live_codes)),
                tuple(sorted(expected_codes)),
            )
            if validation_key in seen_option_validations:
                continue
            seen_option_validations.add(validation_key)

            if not expected_codes:
                missing = set()
                unexpected = live_codes
            else:
                missing = expected_codes - normalized_live_codes
                unexpected = normalized_live_codes - expected_codes
            """print(
                "DEBUG",
                qid,
                "context=",
                self._path_context(path),
                "expected=",
                sorted(expected_codes),
                "live=",
                sorted(normalized_live_codes),
                "missing=",
                sorted(missing),
                "unexpected=",
                sorted(unexpected),
            )"""
            status = "PASS" if not missing and not unexpected else "FAIL"
            row_id += 1
            exp_id = f"EXP{row_id:04d}"
            print(
                f"{exp_id}: OPTIONS {qid} live={len(normalized_live_codes)} "
                f"missing={len(missing)} unexpected={len(unexpected)} [{status}]"
            )
            results.append(
                ExecutionResult(
                    run_id=exp_id,
                    runner="Answer Option Validation",
                    purpose="Compare visible live answer options with expected visible parsed-spec options",
                    question_id=qid,
                    answer_selected=", ".join(sorted(normalized_live_codes)),
                    answer_label="",
                    expected=f"Visible spec options={len(expected_codes)}; Missing={sorted(missing)}",
                    actual=f"Live options={len(live_codes)}; Unexpected={sorted(unexpected)}",
                    status=status,
                    risk="High" if status == "FAIL" else "Low",
                    path=self._describe_path(path),
                )
            )
        return row_id

    # ------------------------------------------------------------------
    # Main run
    # ------------------------------------------------------------------

    def run(self, parsed_spec=None, seed_path=None, **_legacy_kwargs):
        if parsed_spec is None:
            raise ValueError(
                "SurveyExplorerRunner.run requires parsed_spec=parsed_spec"
            )

        print("SPEC VALIDATION RUNNER STARTED")
        print(f"Max depth: {self.max_depth}; max logged rows: {self.max_experiments}")

        from playwright.sync_api import sync_playwright

        known_spec_options = self._known_spec_options(parsed_spec)
        parsed_rules_count = len(
            parsed_spec.get("rules", parsed_spec.get("action_rules", []))
        )

        print(f"Spec answer options: {len(known_spec_options)}")
        print(f"Parsed rules: {parsed_rules_count}")

        results: list[ExecutionResult] = []
        seen_paths: set[tuple[tuple[str, str, str], ...]] = set()
        seen_trace_paths: set[tuple[tuple[str, str], ...]] = set()
        seen_option_validations: set[tuple] = set()
        seen_visible_question_validations: set[tuple[str, str]] = set()
        seen_complete_paths: set[str] = set()

        queue: list[tuple[LiveOption, ...]] = [tuple(seed_path or ())]
        row_id = 0
        path_id = 0
        attempt_id = 0

        with sync_playwright() as pw:
            browser = pw.chromium.launch(headless=self.headless)

            while queue and row_id < self.max_experiments:
                path = queue.pop(0)
                if len(path) > self.max_depth:
                    continue

                page, ok = self._replay_path(browser, path)
                if not ok:
                    if page:
                        page.close()
                    continue

                page_options = self._advance_past_answered_seed_questions(
                    page,
                    path,
                    known_spec_options,
                )

                current_qids = [qid for _, qid, _ in self._visible_questions(page)]
                all_visible_options = self._all_options_on_page(page)

                row_id = self._validate_visible_questions_per_path(
                    current_qids=current_qids,
                    path=path,
                    seen_visible_question_validations=seen_visible_question_validations,
                    results=results,
                    row_id=row_id,
                )

                row_id = self._validate_visible_options_once(
                    parsed_spec=parsed_spec,
                    page_options=all_visible_options,
                    path=path,
                    seen_option_validations=seen_option_validations,
                    results=results,
                    row_id=row_id,
                )

                if not page_options:
                    full_path = self._describe_path(path)
                    if full_path and full_path not in seen_complete_paths:
                        seen_complete_paths.add(full_path)
                        path_id += 1
                        row_id += 1
                        actual_endpoint = (
                            ", ".join(current_qids) if current_qids else "TERMINAL"
                        )
                        print(f"PATH{path_id:04d}: {full_path} -> {actual_endpoint}")
                        results.append(
                            ExecutionResult(
                                run_id=f"PATH{path_id:04d}",
                                runner="Survey Path Validation",
                                purpose="Complete reachable survey path from start to endpoint",
                                question_id="FULL_PATH",
                                answer_selected="",
                                answer_label="",
                                expected="Complete survey path",
                                actual=actual_endpoint,
                                status="COMPLETE_PATH",
                                risk="Medium",
                                path=full_path,
                            )
                        )
                    page.close()
                    continue

                for option in page_options:

                    if row_id >= self.max_experiments:
                        break

                    new_path = path + (option,)
                    path_key = tuple(choice.path_key() for choice in new_path)
                    if path_key in seen_paths:
                        continue
                    seen_paths.add(path_key)
                    attempt_id += 1
                    if self.demo_mode:
                        page.close()
                    test_page, replay_ok = self._replay_path(browser, path)
                    if not replay_ok:
                        if test_page:
                            test_page.close()
                        continue

                    fresh_options = self._filter_known_options(
                        self._all_options_on_page(test_page), known_spec_options
                    )
                    fresh_option = self._matching_option(fresh_options, option)

                    advance_attempts = 0
                    while fresh_option is None and advance_attempts < 5:
                        if self._is_terminal_or_info_page(test_page):
                            break
                        if not self._click_next(test_page):
                            break
                        self._advance_past_info_pages(test_page)
                        fresh_options = self._filter_known_options(
                            self._all_options_on_page(test_page), known_spec_options
                        )
                        fresh_option = self._matching_option(fresh_options, option)
                        advance_attempts += 1

                    if fresh_option is None:
                        test_page.close()
                        continue

                    option = fresh_option
                    selected = self._select_option(test_page, option)

                    if selected:
                        trace_key = tuple(
                            (normalize_qid(choice.qid), normalize_code(choice.code))
                            for choice in new_path
                        )
                        if trace_key not in seen_trace_paths:
                            seen_trace_paths.add(trace_key)
                            row_id += 1
                            exp_id = f"EXP{row_id:04d}"
                            print(f"{exp_id}: TRACE {self._describe_path(new_path)}")
                            results.append(
                                ExecutionResult(
                                    run_id=exp_id,
                                    runner="Survey Exploration",
                                    purpose="Trace every reachable visible spec option",
                                    question_id=option.qid,
                                    answer_selected=option.code,
                                    answer_label=option.label,
                                    expected="Reachable visible spec option",
                                    actual=self._describe_path(new_path),
                                    status="TRACE",
                                    risk="Low",
                                    path=self._describe_path(new_path),
                                )
                            )
                    same_page_unanswered = []

                    if selected:
                        same_page_unanswered = self._unanswered_options(
                            test_page, new_path, known_spec_options
                        )

                    if selected and not same_page_unanswered:

                        self._click_next(test_page)
                        self._advance_past_info_pages(test_page)

                    if selected and len(new_path) < self.max_depth:
                        queue.append(new_path)
                    same_page_unanswered = []

                    test_page.close()
                if not self.demo_mode:
                    page.close()

            browser.close()

        def result_sort_key(r):
            path = r.path or ""
            is_path = 0 if r.status == "COMPLETE_PATH" else 1
            return (path, is_path, r.run_id)

        return sorted(results, key=result_sort_key)

    # ------------------------------------------------------------------
    # Persona mode
    # ------------------------------------------------------------------

    def run_personas(self, personas_path, parsed_spec=None):
        import json
        from playwright.sync_api import sync_playwright

        with open(personas_path, "r", encoding="utf-8") as f:
            personas = json.load(f)

        known_spec_options = (
            self._known_spec_options(parsed_spec or {"questions": []})
            if parsed_spec
            else None
        )
        results: list[ExecutionResult] = []

        with sync_playwright() as pw:
            browser = pw.chromium.launch(headless=self.headless)

            for persona in personas:
                page = self._open_start_state(browser)
                if page is None:
                    continue

                self._advance_past_info_pages(page)
                path: list[LiveOption] = []

                for qid, expected_code in persona.get("answers", {}).items():
                    options = self._all_options_on_page(page)
                    if known_spec_options:
                        options = self._filter_known_options(
                            options, known_spec_options
                        )

                    match = None
                    for opt in options:
                        if normalize_qid(opt.qid) == normalize_qid(
                            qid
                        ) and normalize_code(opt.code) == normalize_code(expected_code):
                            match = opt
                            break

                    advance_attempts = 0
                    while (
                        match is None
                        and advance_attempts < 5
                        and not self._is_terminal_or_info_page(page)
                    ):
                        if not self._click_next(page):
                            break
                        self._advance_past_info_pages(page)
                        options = self._all_options_on_page(page)
                        if known_spec_options:
                            options = self._filter_known_options(
                                options, known_spec_options
                            )
                        for opt in options:
                            if normalize_qid(opt.qid) == normalize_qid(
                                qid
                            ) and normalize_code(opt.code) == normalize_code(
                                expected_code
                            ):
                                match = opt
                                break
                        advance_attempts += 1
                    if match is None:
                        visible_qids = sorted(
                            {
                                normalize_qid(opt.qid)
                                for opt in self._all_options_on_page(page)
                            }
                        )

                        expected_label = str(expected_code)
                        for question in parsed_spec.get("questions", []):
                            if normalize_qid(question.get("id")) == normalize_qid(qid):
                                for answer in question.get("answers", []):
                                    if normalize_code(
                                        answer.get("code")
                                    ) == normalize_code(expected_code):
                                        expected_label = answer.get(
                                            "label", str(expected_code)
                                        )
                                        break
                                break

                        results.append(
                            ExecutionResult(
                                run_id=persona.get(
                                    "persona_id", persona.get("id", "PERSONA")
                                ),
                                runner="Persona Validation",
                                purpose=persona.get("name", "Persona path"),
                                question_id=qid,
                                answer_selected=str(expected_code),
                                answer_label=expected_label,
                                expected=f"Expected '{expected_label}' ({expected_code}) to be visible and selectable",
                                actual=f"Question '{qid}' was not visible. Current visible question(s): {', '.join(visible_qids) if visible_qids else 'None'}",
                                status="FAIL",
                                risk="High",
                                path=self._describe_path(tuple(path)),
                                persona_id=persona.get("persona_id", ""),
                                persona_name=persona.get("name", ""),
                                persona_type="persona_uat",
                            )
                        )
                        break

                    if not self._select_option(page, match):
                        results.append(
                            ExecutionResult(
                                run_id=persona.get(
                                    "persona_id", persona.get("id", "PERSONA")
                                ),
                                runner="Persona Validation",
                                purpose=persona.get("name", "Persona path"),
                                question_id=qid,
                                answer_selected=str(expected_code),
                                answer_label=match.label,
                                expected=f"{qid}={expected_code} selectable",
                                actual="Could not select option",
                                status="FAIL",
                                risk="High",
                                path=self._describe_path(tuple(path)),
                                persona_id=persona.get("persona_id", ""),
                                persona_name=persona.get("name", ""),
                                persona_type="persona_uat",
                            )
                        )
                        break

                    path.append(match)

                    persona_id = persona.get("persona_id", persona.get("id", "PERSONA"))
                    persona_name = persona.get("name", "")

                    results.append(
                        ExecutionResult(
                            run_id=f"{persona_id}_{len(path):03d}",
                            runner="Persona Validation",
                            purpose="Persona answer selected",
                            question_id=qid,
                            answer_selected=match.code,
                            answer_label=match.label,
                            expected=f"{qid}={expected_code}",
                            actual=f"{qid}={match.label} ({match.code})",
                            status="TRACE",
                            risk="Low",
                            path=self._describe_path(tuple(path)),
                            persona_id=persona_id,
                            persona_name=persona_name,
                            persona_type="persona_uat",
                        )
                    )

                    print(f"{persona_id}: TRACE {qid}={match.label} ({match.code})")

                else:
                    results.append(
                        ExecutionResult(
                            run_id=persona.get(
                                "persona_id", persona.get("id", "PERSONA")
                            ),
                            runner="Persona Validation",
                            purpose=persona.get("name", "Persona path"),
                            question_id="FULL_PERSONA_PATH",
                            answer_selected="",
                            answer_label="",
                            expected="Persona path completes",
                            actual="Completed",
                            status="PASS",
                            risk="Medium",
                            path=self._describe_path(tuple(path)),
                            persona_id=persona.get("persona_id", ""),
                            persona_name=persona.get("name", ""),
                            persona_type="persona_uat",
                        )
                    )

                page.close()

            browser.close()

        return results
