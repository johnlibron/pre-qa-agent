"""The text classifier behind ``ask``: a yes/no question about one piece of free text.

In a production system this is a small hosted classifier that returns a probability. Here it is a
phrase matcher with the same contract, so text rules run offline and give the same answer every
time: each phrase the rule lists that appears in the text raises the probability of "yes".
"""

from __future__ import annotations

from dataclasses import dataclass


@dataclass(frozen=True)
class Answer:
    question: str
    text: str
    probability: float
    matched: tuple[str, ...]


def ask(text: str, question: str, phrases: list[str]) -> Answer:
    haystack = text.lower()
    matched = tuple(p for p in phrases if p.lower() in haystack)
    if not haystack.strip():
        probability = 0.02
    elif not matched:
        probability = 0.12
    else:
        probability = min(0.97, 0.55 + 0.15 * len(matched))
    return Answer(question=question, text=text, probability=round(probability, 2), matched=matched)


class RecordingAsker:
    """Callable for expr.evaluate that keeps every answer, so the finding can show its working."""

    def __init__(self) -> None:
        self.answers: list[Answer] = []

    def __call__(self, text: str, question: str, phrases: list[str]) -> float:
        answer = ask(text, question, phrases)
        self.answers.append(answer)
        return answer.probability
