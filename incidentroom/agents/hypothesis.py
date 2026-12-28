"""Hypothesis agent. In: evidence lines. Out: up to three competing causes with citations.

The offline version below matches the cause catalogue. The Gemini version is in
providers.py; both return the same contract.
"""
from ..contracts import Draft, HypothesisInput, HypothesisOutput
from ..knowledge import CATEGORIES


def matching(lines, pattern):
    return [x for x in lines if pattern and pattern.search(x.text)]


def offline(inp: HypothesisInput) -> HypothesisOutput:
    usable = [x for x in inp.evidence if not (x.duplicate or x.injection or x.context)]
    ranked = []
    for name, cause in CATEGORIES.items():
        if name in inp.excluded_categories:
            continue
        direct, symptom = matching(usable, cause.direct), matching(usable, cause.symptom)
        score = 3 * min(len(direct), 3) + min(len(symptom), 2)
        if not score:
            continue
        cited = sorted({x.line_no for x in direct + symptom})
        against = sorted({x.line_no for x in matching(usable, cause.counter)} - set(cited))
        ranked.append((score, Draft(
            category=name,
            statement=(f"{len(direct)} cited line{'s' if len(direct) > 1 else ''} describe{'' if len(direct) > 1 else 's'} this condition directly, first at L{direct[0].line_no}." if direct
                       else "The cited lines show only symptoms that would fit this cause."),
            supporting=cited[:60], contradicting=against[:60],
            confidence="high" if len(direct) > 1 else "medium" if direct else "low",
            uncertainty=("The log shows the condition, not why it arose or whether it caused every symptom." if direct
                         else "No line states this condition. Other causes give the same symptoms."))))
    ranked.sort(key=lambda p: -p[0])
    return HypothesisOutput(hypotheses=[d for _, d in ranked[:3]])
