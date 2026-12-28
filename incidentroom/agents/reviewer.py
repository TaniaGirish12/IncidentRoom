"""Review agent. In: one draft and the evidence. Out: a verdict with coded objections.

These checks are deterministic. The best possible verdict is "plausible"; nothing
here can call a cause verified. A model reviewer may add objections afterwards.
"""
import re

from ..contracts import Critique, Objection, ReviewInput, ReviewOutput, SearchRequest
from ..knowledge import CATEGORIES, CHANGE_START
from ..parsing import TRACE_ID
from .hypothesis import matching

OVERCLAIM = re.compile(r"\b(verified|confirmed|proven|definitive|certain(ly)?|undoubtedly|without doubt|the root cause (is|was)|is the root cause)\b", re.I)
NEGATED = re.compile(r"\b(not|never|un|cannot be|no)\s*(yet\s+|been\s+)*(verified|confirmed|proven|certain|definitive)", re.I)


def _search(strategy, reason, **params):
    return SearchRequest(strategy=strategy, params=params, reason=reason)


def linked_services(affected: list[str], lines) -> set[str]:
    """Services the log connects to the affected ones, directly or through others.

    A link is a line that names the other service, a shared request or job ID, or
    a shared first name part, as in inventory-api and inventory-db.
    """
    text, ids = {}, {}
    for x in lines:
        if x.service:
            text[x.service] = text.get(x.service, "") + "\n" + x.text
            ids.setdefault(x.service, set()).update(TRACE_ID.findall(x.text))
    names = lambda service, body: re.search(rf"(?<![\w.-]){re.escape(service)}(?![\w-])", body, re.I)  # noqa: E731
    stem = lambda service: re.split(r"[-_.]", service)[0].lower()  # noqa: E731
    linked, queue = set(affected), list(affected)
    while queue:
        a = queue.pop()
        for b in text.keys() - linked:
            if names(b, text.get(a, "")) or names(a, text[b]) or ids.get(a, set()) & ids[b] or stem(a) == stem(b):
                linked.add(b)
                queue.append(b)
    return linked


def run(inp: ReviewInput) -> ReviewOutput:
    d, by_no = inp.draft, {x.line_no: x for x in inp.evidence}
    cause = CATEGORIES[d.category]
    reject, doubt = [], []

    invented = [n for n in d.supporting + d.contradicting if n not in by_no]
    if invented:
        reject.append(Objection(code="unknown_citation", message="The claim cites lines that are not in the evidence.", lines=invented))
    cited = [by_no[n] for n in dict.fromkeys(d.supporting) if n in by_no]
    if not cited:
        reject.append(Objection(code="no_citation", message="No usable log line supports the claim."))
    if OVERCLAIM.search(NEGATED.sub("", d.statement)):
        reject.append(Objection(code="overclaim", message="The wording claims certainty. Logs alone cannot verify a root cause."))
    hostile = [x.line_no for x in cited if x.injection]
    if hostile:
        doubt.append(Objection(code="untrusted_text", message="A cited line contains instruction-like text and does not count as evidence.", lines=hostile))
    foreign = [x.line_no for x in cited if x.context]
    if foreign:
        doubt.append(Objection(code="other_block", message="A cited line belongs to another block.", lines=foreign))
    repeated = [x.line_no for x in cited if x.duplicate]
    if repeated:
        doubt.append(Objection(code="duplicate_lines", message="Exact duplicates count as one observation.", lines=repeated))
    usable = [x for x in cited if not (x.injection or x.context or x.duplicate)]
    direct, symptom = matching(usable, cause.direct), matching(usable, cause.symptom)
    if cited and not direct and not symptom:
        reject.append(Objection(code="no_signal", message="The cited lines do not describe this cause.", lines=[x.line_no for x in cited][:10]))

    clean = [x for x in inp.evidence if not (x.injection or x.context or x.duplicate)]
    if inp.affected_services:
        linked = linked_services(inp.affected_services, clean)
        apart = [x for x in direct + symptom if x.service and x.service not in linked]
        if apart:
            doubt.append(Objection(code="unrelated_service", message="No line connects this service to the affected one: "
                                   + ", ".join(sorted({x.service for x in apart})) + ".", lines=sorted({x.line_no for x in apart})[:10]))
            direct, symptom = [x for x in direct if x not in apart], [x for x in symptom if x not in apart]
    errors = sorted((x for x in clean if x.level in ("ERROR", "FATAL") and x.time), key=lambda x: x.time)
    if d.category == "bad_deployment" and not reject:
        changes = [x for x in clean if CHANGE_START.search(x.text)]
        dated = [x for x in changes if x.time]
        if errors and dated and all(x.time > errors[0].time for x in dated):
            reject.append(Objection(code="cause_after_symptom", message="The errors began before the change.", lines=[errors[0].line_no, dated[0].line_no]))
        elif errors and changes and not direct and not {x.service for x in changes} & {x.service for x in errors}:
            reject.append(Objection(code="unrelated_change", message="The change was made to a service that shows no errors.", lines=[x.line_no for x in changes][:5]))
    planned = matching(clean, CATEGORIES["operator_or_planned_action"].direct)
    if planned and d.category != "operator_or_planned_action" and usable:
        first = min((x.time for x in planned if x.time), default=None)
        if first and all(x.time and x.time >= first for x in usable):
            reject.append(Objection(code="planned_action", message="A planned action began before these lines and explains them.", lines=[x.line_no for x in planned]))

    against = [x for x in matching(clean, cause.counter) if x.line_no not in d.supporting]
    if against:
        doubt.append(Objection(code="counter_evidence", message="Other lines speak against this cause.", lines=[x.line_no for x in against][:10]))
    if usable and not direct and symptom:
        doubt.append(Objection(code="symptom_only", message="Only symptoms are cited. No line states the condition.", lines=[x.line_no for x in symptom][:10]))

    searches = []
    if reject:
        verdict = "rejected"
        searches = [_search("preceding_changes", "Look for changes before the first error", hours=24),
                    _search("time_neighbourhood", "Look at nearby events for another cause", minutes=30)]
    elif not direct and against:
        verdict = "rejected"
        searches = [_search("time_neighbourhood", "Look at nearby events for another cause", minutes=30)]
    elif not direct or len(against) >= len(direct):
        verdict = "needs_evidence"
        searches = [_search("category_signals", f"Look for a line that states: {cause.label.lower()}", category=d.category),
                    _search("shared_host", "Look for other trouble on the same hosts"),
                    _search("same_service", "Read the affected services' other lines")]
    else:
        verdict = "plausible"
    cap = "low" if against or not direct else "medium"
    return ReviewOutput(verdict=verdict, objections=reject + doubt, confidence_cap=cap, next_searches=searches)


def tighten(result: ReviewOutput, critique: Critique, known: set[int]) -> ReviewOutput:
    """Apply a model objection. It can lower a verdict but never raise one."""
    if not critique.has_problem or result.verdict == "rejected":
        return result
    lines = [n for n in critique.lines if n in known]
    objection = Objection(code="model_objection", message=critique.problem or "The model reviewer objected without giving a reason.", lines=lines)
    return result.model_copy(update={
        "verdict": "needs_evidence", "confidence_cap": "low", "objections": result.objections + [objection],
        "next_searches": result.next_searches or [_search("same_service", "Read the affected services' other lines"),
                                                  _search("repeat_pattern", "See whether the pattern occurs elsewhere")]})
