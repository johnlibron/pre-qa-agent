"""The text classifier behind ``ask``: a yes/no question about one piece of free text.

Two engines answer with the same contract, a probability that the answer is "yes":

* ``NliClassifier``: a real machine-learning classifier. A natural-language-inference model
  (DeBERTa-v3, quantized ONNX, run locally on the CPU) scores how strongly the text entails the
  rule's ``statement``. It needs no key and no network once the model files are on disk
  (``python -m app.download_model``; the Docker image includes them).
* ``PhraseClassifier``: a deterministic phrase matcher over the rule's ``phrases``. It is the
  fallback when the model files aren't there, and the engine the tests use.

``CLASSIFIER=auto`` (the default) uses the model when its files are present and the phrases
otherwise. Every answer records which engine gave it, so a card never overstates how it was decided.

An ask that marks ``passages: true`` is read a paragraph at a time (at most ``PASSAGE_CHARS``
each): its answer is one sentence that could be anywhere, and the model reads at most 512 tokens.
The answer is the best passage's, and records that passage when it says yes, so the card can quote
what decided it. Every other ask reads its text whole, because its question is about all of it.
"""

from __future__ import annotations

import re
import threading
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Protocol

MODEL_FILES = ("config.json", "tokenizer.json", "model_quantized.onnx")


@dataclass(frozen=True)
class Answer:
    question: str
    text: str
    probability: float
    matched: tuple[str, ...]
    engine: str
    passage: str = ""


PASSAGE_CHARS = 1200


def passages(text: str, limit: int = PASSAGE_CHARS) -> list[str]:
    """The text in pieces of at most ``limit`` characters: each paragraph, and a long one in runs of
    whole sentences (a sentence longer than ``limit`` is cut)."""
    pieces: list[str] = []
    for paragraph in (p.strip() for p in re.split(r"\n", text)):
        if len(paragraph) <= limit:
            pieces += [paragraph] if paragraph else []
            continue
        run = ""
        for sentence in re.split(r"(?<=[.!?])\s+", paragraph):
            for cut in (sentence[i : i + limit] for i in range(0, len(sentence), limit)):
                if run and len(run) + 1 + len(cut) > limit:
                    pieces.append(run)
                    run = ""
                run = f"{run} {cut}" if run else cut
        pieces.append(run)
    return pieces


class Classifier(Protocol):
    name: str

    def ask(self, text: str, spec: dict[str, Any]) -> Answer: ...


class PhraseClassifier:
    """Each listed phrase found in the text raises the probability of "yes"."""

    name = "phrases"

    def ask(self, text: str, spec: dict[str, Any]) -> Answer:
        phrases = list(spec.get("phrases", []))
        haystack = text.lower()
        matched = tuple(p for p in phrases if p.lower() in haystack)
        if not haystack.strip():
            probability = 0.02
        elif not matched:
            probability = 0.12
        else:
            probability = min(0.97, 0.55 + 0.15 * len(matched))
        passage = next((p for p in passages(text) if matched and matched[0].lower() in p.lower()), "")
        return Answer(spec["question"], text, round(probability, 2), matched, self.name, passage)


class NliClassifier:
    """Zero-shot classification by entailment: P(text entails the rule's statement).

    The probability is the entailment share of the model's three classes (entailment, neutral,
    contradiction). An ``ask`` without a ``statement`` is answered by the phrase matcher instead.
    """

    def __init__(self, model_dir: Path) -> None:
        missing = [f for f in MODEL_FILES if not (model_dir / f).is_file()]
        if missing:
            raise FileNotFoundError(f"{model_dir} is missing {', '.join(missing)}; run python -m app.download_model")
        self.model_dir = model_dir
        self.name = f"nli:{model_dir.name}"
        self._fallback = PhraseClassifier()
        self._lock = threading.Lock()
        self._session = None
        self._tokenizer = None
        self._entailment = 1

    def _load(self) -> None:
        import json

        import onnxruntime
        from tokenizers import Tokenizer

        labels = json.loads((self.model_dir / "config.json").read_text())["id2label"]
        self._entailment = next(int(i) for i, label in labels.items() if label.lower() == "entailment")
        tokenizer = Tokenizer.from_file(str(self.model_dir / "tokenizer.json"))
        tokenizer.enable_truncation(max_length=512, strategy="only_first")
        options = onnxruntime.SessionOptions()
        options.intra_op_num_threads = 2
        self._session = onnxruntime.InferenceSession(
            str(self.model_dir / "model_quantized.onnx"), options, providers=["CPUExecutionProvider"]
        )
        self._tokenizer = tokenizer

    def entailment(self, premise: str, hypothesis: str) -> float:
        import numpy as np

        with self._lock:
            if self._session is None:
                self._load()
            encoded = self._tokenizer.encode(premise, hypothesis)
            inputs = {"input_ids": [encoded.ids], "attention_mask": [encoded.attention_mask]}
            names = {i.name for i in self._session.get_inputs()}
            if "token_type_ids" in names:
                inputs["token_type_ids"] = [encoded.type_ids]
            feed = {k: np.array(v, dtype=np.int64) for k, v in inputs.items() if k in names}
            logits = self._session.run(None, feed)[0][0]
        scores = np.exp(logits - logits.max())
        return float(scores[self._entailment] / scores.sum())

    def ask(self, text: str, spec: dict[str, Any]) -> Answer:
        statement = spec.get("statement")
        if not statement:
            return self._fallback.ask(text, spec)
        if not text.strip():
            return Answer(spec["question"], text, 0.02, (), self.name)
        if not spec.get("passages"):  # the question is about the text as a whole, so read it whole
            return Answer(spec["question"], text, round(self.entailment(text, statement), 2), (), self.name)
        probability, best = max((self.entailment(p, statement), p) for p in passages(text) or [text])
        return Answer(spec["question"], text, round(probability, 2), (), self.name, best if probability >= 0.5 else "")


DEFAULT_MODEL_DIR = Path(__file__).resolve().parent.parent / "models" / "nli-deberta-v3-base"


def make_classifier(setting: str = "auto", model_dir: Path = DEFAULT_MODEL_DIR) -> Classifier:
    """``phrases``, ``nli`` (the model must be on disk) or ``auto`` (the model if present)."""
    if setting == "phrases":
        return PhraseClassifier()
    if setting == "nli":
        return NliClassifier(model_dir)
    if setting == "auto":
        try:
            return NliClassifier(model_dir)
        except FileNotFoundError:
            return PhraseClassifier()
    raise ValueError(f"CLASSIFIER must be auto, nli or phrases, not {setting!r}")


class RecordingAsker:
    """Callable for expr.evaluate that keeps every answer, so the finding can show its working."""

    def __init__(self, classifier: Classifier | None = None) -> None:
        self.classifier = classifier or PhraseClassifier()
        self.answers: list[Answer] = []

    def __call__(self, text: str, spec: dict[str, Any]) -> float:
        answer = self.classifier.ask(text, spec)
        self.answers.append(answer)
        return answer.probability
