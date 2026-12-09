"""Session comprehension review: summary (JA/EN), silent-misreading highlights, quiz, grading.

Pipeline (each step is one or more AI calls; generation is offline, grading is live):

    lines ──chunk──▶ digest_chunk ×N ──▶ merge_digests ──▶ generate_quiz (batched) ──▶ SessionReviewResult
    (later) grade_answer(question, user_answer_ja) ──▶ QuizGrade

The generator only depends on an object exposing ``generate_raw_prompt(prompt, request_kind,
max_tokens)`` (``AIService``), so tests inject a fake. Everything the model returns is parsed
through ``parse_json_object`` which tolerates fences and leading/trailing prose.
"""

from __future__ import annotations

import json
import math
import re
from dataclasses import asdict, dataclass, field
from typing import Callable, Iterable, List, Optional, Sequence

from GameSentenceMiner.ai.prompts import session_review as prompts

# Tuning knobs. Chunk size is in characters of Japanese text (roughly 1 token per 1-2 chars).
DEFAULT_CHUNK_CHARS = 6000
MAX_CANDIDATES_PER_CHUNK = 6
MAX_HIGHLIGHTS = 12
MAX_GRAMMAR_PER_CHUNK = 8
MAX_GRAMMAR_POINTS = 20
GRAMMAR_LEVELS = ("N3", "N2", "N1")
QUIZ_CHARS_PER_QUESTION = 1200
QUIZ_MIN_QUESTIONS = 4
QUIZ_MAX_QUESTIONS = 30
QUIZ_BATCH_SIZE = 8
QUIZ_FULL_DIALOGUE_MAX_CHARS = 20000
DIGEST_MAX_TOKENS = 4096
MERGE_MAX_TOKENS = 8192
QUIZ_MAX_TOKENS = 8192
GRADE_MAX_TOKENS = 2048

ProgressCallback = Callable[[str, str], None]


class SessionReviewError(Exception):
    pass


@dataclass
class ReviewLine:
    id: str
    text: str
    timestamp: float = 0.0
    speaker: str = ""

    @classmethod
    def from_game_line(cls, line) -> "ReviewLine":
        # Accepts GameLinesTable rows (line_text) and in-memory GameLine objects (text).
        text = getattr(line, "line_text", None)
        if text is None:
            text = getattr(line, "text", "")
        return cls(
            id=str(getattr(line, "id", "")),
            text=str(text or ""),
            timestamp=float(getattr(line, "timestamp", 0.0) or 0.0),
            speaker=str(getattr(line, "speaker", "") or ""),
        )


@dataclass
class Highlight:
    line_id: str = ""
    quote: str = ""
    construction: str = ""
    naive_reading_ja: str = ""
    naive_reading_en: str = ""
    correct_reading_ja: str = ""
    correct_reading_en: str = ""
    why_it_matters_en: str = ""
    category: str = "other"
    confidence: float = 0.0


@dataclass
class GrammarPoint:
    """An N3+ construction the session used, e.g. とは言え, which is easy to read word by word."""

    line_id: str = ""
    quote: str = ""
    pattern: str = ""
    jlpt: str = ""
    meaning_ja: str = ""
    meaning_en: str = ""
    note_en: str = ""


@dataclass
class QuizQuestion:
    id: str
    kind: str
    question_ja: str
    hint_ja: str = ""
    reference_answer_ja: str = ""
    reference_answer_en: str = ""
    rubric_en: List[str] = field(default_factory=list)
    source_line_ids: List[str] = field(default_factory=list)


@dataclass
class QuizGrade:
    verdict: str
    score: int
    feedback_ja: str = ""
    feedback_en: str = ""
    japanese_fixes: List[dict] = field(default_factory=list)
    model_answer_ja: str = ""
    # Answer to a question the learner asked inside their answer ("explain the grammar of …").
    reply_ja: str = ""
    reply_en: str = ""


@dataclass
class SessionReviewResult:
    summary_ja: str
    summary_en: str
    characters: List[dict]
    highlights: List[Highlight]
    may_have_missed_ja: List[str]
    may_have_missed_en: List[str]
    quiz: List[QuizQuestion]
    digests: List[dict]
    line_count: int
    char_count: int
    grammar: List[GrammarPoint] = field(default_factory=list)

    def to_dict(self) -> dict:
        data = asdict(self)
        data.pop("digests", None)
        return data


# ---------------------------------------------------------------------------
# Pure helpers (unit-tested, no AI)
# ---------------------------------------------------------------------------


def parse_json_object(raw: str) -> dict:
    """Extract the first top-level JSON object from model output. Raises SessionReviewError."""
    if not raw or not isinstance(raw, str):
        raise SessionReviewError("Empty AI response")
    text = raw.strip()
    if text.startswith("Processing failed:"):
        raise SessionReviewError(text)
    text = re.sub(r"^```(?:json)?\s*|\s*```$", "", text, flags=re.IGNORECASE | re.MULTILINE).strip()
    start, end = text.find("{"), text.rfind("}")
    if start == -1 or end == -1 or end <= start:
        raise SessionReviewError("AI response contained no JSON object")
    try:
        parsed = json.loads(text[start : end + 1])
    except json.JSONDecodeError as exc:
        raise SessionReviewError(f"AI response was not valid JSON: {exc}") from exc
    if not isinstance(parsed, dict):
        raise SessionReviewError("AI response JSON was not an object")
    return parsed


def chunk_lines(lines: Sequence[ReviewLine], max_chars: int = DEFAULT_CHUNK_CHARS) -> List[List[ReviewLine]]:
    """Split in reading order into chunks of at most ``max_chars`` (a single long line is its own chunk)."""
    chunks: List[List[ReviewLine]] = []
    current: List[ReviewLine] = []
    size = 0
    for line in lines:
        length = len(line.text)
        if current and size + length > max_chars:
            chunks.append(current)
            current, size = [], 0
        current.append(line)
        size += length
    if current:
        chunks.append(current)
    return chunks


def quiz_question_count(char_count: int) -> int:
    """Quiz length scales with characters read, not time: ~1 question per 1200 chars, clamped."""
    if char_count <= 0:
        return 0
    return max(QUIZ_MIN_QUESTIONS, min(QUIZ_MAX_QUESTIONS, math.ceil(char_count / QUIZ_CHARS_PER_QUESTION)))


def format_dialogue(lines: Iterable[ReviewLine]) -> str:
    return "\n".join(
        prompts.LINE_FORMAT.format(id=ln.id, speaker=f"{ln.speaker}: " if ln.speaker else "", text=ln.text)
        for ln in lines
    )


def _as_list(value) -> list:
    return value if isinstance(value, list) else []


def _highlight_from_dict(data: dict) -> Highlight:
    fields = {k: v for k, v in data.items() if k in Highlight.__dataclass_fields__}
    try:
        fields["confidence"] = float(fields.get("confidence", 0.0) or 0.0)
    except (TypeError, ValueError):
        fields["confidence"] = 0.0
    return Highlight(**{k: (v if v is not None else "") for k, v in fields.items()})


def _grammar_from_dict(data: dict) -> Optional[GrammarPoint]:
    """None for N5/N4 or unlabeled points: the list is for grammar above the learner's level."""
    fields = {k: str(v or "").strip() for k, v in data.items() if k in GrammarPoint.__dataclass_fields__}
    fields["jlpt"] = fields.get("jlpt", "").upper().replace("JLPT", "").strip()
    if fields["jlpt"] not in GRAMMAR_LEVELS or not fields.get("pattern") or not fields.get("quote"):
        return None
    return GrammarPoint(**fields)


_QUOTE_EDGES = "「」『』“”\"'（）()。、！？!?…‥ 　"


def _normalize_for_match(text: str) -> str:
    return re.sub(r"\s+", "", text or "")


def _quote_in_line(quote: str, line_text: str) -> bool:
    """Every ellipsis-separated part of the quote appears, in order, in the line (whitespace ignored)."""
    haystack = _normalize_for_match(line_text)
    parts = [p.strip(_QUOTE_EDGES) for p in re.split(r"…|‥|\.\.\.", _normalize_for_match(quote))]
    parts = [p for p in parts if p]
    if not parts:
        return False
    position = 0
    for part in parts:
        found = haystack.find(part, position)
        if found < 0:
            return False
        position = found + len(part)
    return True


def anchor_quotes(items: Sequence, lines: Sequence[ReviewLine]) -> tuple[list, int, int]:
    """Keep items (with .line_id/.quote) that quote a real line; repair a wrong line_id, drop invented quotes."""
    by_id = {ln.id: ln for ln in lines}
    kept, relinked, dropped = [], 0, 0
    for item in items:
        line = by_id.get(item.line_id)
        if line is not None and _quote_in_line(item.quote, line.text):
            kept.append(item)
            continue
        match = next((ln for ln in lines if _quote_in_line(item.quote, ln.text)), None)
        if match is None:
            dropped += 1
            continue
        item.line_id = match.id
        relinked += 1
        kept.append(item)
    return kept, relinked, dropped


def check_consistency(
    highlights: Sequence[Highlight], quiz: Sequence[QuizQuestion], lines: Sequence[ReviewLine]
) -> tuple[List[Highlight], List[QuizQuestion], dict]:
    """Drop model output that points at text the session does not contain.

    Highlights must quote a real line: a wrong line_id is repaired when the quote is found elsewhere,
    an invented quote is dropped. Quiz questions whose cited source lines all do not exist are dropped,
    unless that would leave no questions (then their invalid ids are cleared instead).
    """
    by_id = {ln.id: ln for ln in lines}
    kept_highlights, relinked, dropped = anchor_quotes(highlights, lines)
    notes = {"highlights_relinked": relinked, "highlights_dropped": dropped, "questions_dropped": 0}

    cleaned: List[QuizQuestion] = []
    unsupported: List[QuizQuestion] = []
    for question in quiz:
        valid = [lid for lid in question.source_line_ids if lid in by_id]
        if question.source_line_ids and not valid:
            unsupported.append(question)
            continue
        question.source_line_ids = valid
        cleaned.append(question)
    if cleaned:
        notes["questions_dropped"] = len(unsupported)
    else:
        for question in unsupported:
            question.source_line_ids = []
        cleaned = list(unsupported)
    return kept_highlights, cleaned, notes


def _question_from_dict(data: dict, fallback_id: str) -> Optional[QuizQuestion]:
    question = str(data.get("question_ja") or "").strip()
    if not question:
        return None
    return QuizQuestion(
        id=str(data.get("id") or fallback_id),
        kind=str(data.get("kind") or "events"),
        question_ja=question,
        hint_ja=str(data.get("hint_ja") or ""),
        reference_answer_ja=str(data.get("reference_answer_ja") or ""),
        reference_answer_en=str(data.get("reference_answer_en") or ""),
        rubric_en=[str(x) for x in _as_list(data.get("rubric_en"))],
        source_line_ids=[str(x) for x in _as_list(data.get("source_line_ids"))],
    )


# ---------------------------------------------------------------------------
# Generator
# ---------------------------------------------------------------------------


SCORE_BANDS = {"correct": (80, 100), "partial": (30, 79), "incorrect": (0, 29)}


def _verdict_and_score(data: dict) -> tuple[str, int]:
    """Keep the score inside its verdict's band, so 不正解 never shows 60点."""
    verdict = str(data.get("verdict") or "").lower()
    if verdict not in SCORE_BANDS:
        verdict = "partial"
    try:
        score = int(round(float(data.get("score", 0))))
    except (TypeError, ValueError):
        score = 0
    low, high = SCORE_BANDS[verdict]
    return verdict, max(low, min(high, score))


def _wording_fixes(raw, answer: str) -> List[dict]:
    """Keep fixes that quote words the learner actually wrote and change them."""
    fixes = []
    for fix in _as_list(raw):
        if not isinstance(fix, dict):
            continue
        original, fixed = str(fix.get("original") or "").strip(), str(fix.get("fixed") or "").strip()
        if original and fixed and original != fixed and original in answer:
            fixes.append(fix)
    return fixes


class SessionReviewGenerator:
    def __init__(
        self, ai_service, native_language: str = "English", logger=None, chunk_chars: int = DEFAULT_CHUNK_CHARS
    ):
        self.ai = ai_service
        self.native_language = native_language
        self.logger = logger
        self.chunk_chars = chunk_chars

    # -- AI call wrapper -----------------------------------------------------
    def _call(self, prompt: str, kind: str, max_tokens: int) -> dict:
        raw = self.ai.generate_raw_prompt(prompt, request_kind=kind, max_tokens=max_tokens)
        try:
            return parse_json_object(raw)
        except SessionReviewError as first_error:
            if self.logger:
                self.logger.warning(f"Session review {kind}: unparseable response, retrying once ({first_error})")
            retry_prompt = prompt + "\n\nYour previous reply was not valid JSON. Reply with the JSON object only."
            raw = self.ai.generate_raw_prompt(retry_prompt, request_kind=kind, max_tokens=max_tokens)
            return parse_json_object(raw)

    def _values(self, **extra) -> dict:
        values = prompts.common_values(self.native_language)
        values.update(extra)
        return values

    # -- Stages --------------------------------------------------------------
    def digest_chunk(self, chunk: Sequence[ReviewLine], index: int, total: int, game_title: str) -> dict:
        prompt = prompts.render(
            prompts.CHUNK_DIGEST_PROMPT,
            **self._values(
                game_title=game_title,
                chunk_index=index,
                chunk_total=total,
                max_candidates=MAX_CANDIDATES_PER_CHUNK,
                max_grammar=MAX_GRAMMAR_PER_CHUNK,
                dialogue=format_dialogue(chunk),
            ),
        )
        digest = self._call(prompt, "session_review_digest", DIGEST_MAX_TOKENS)
        digest.setdefault("summary_ja", "")
        digest["candidates"] = [c for c in _as_list(digest.get("candidates")) if isinstance(c, dict)]
        digest["grammar"] = [g for g in _as_list(digest.get("grammar")) if isinstance(g, dict)]
        return digest

    def merge_digests(self, digests: Sequence[dict], game_title: str) -> dict:
        prompt = prompts.render(
            prompts.MERGE_PROMPT,
            **self._values(
                game_title=game_title,
                max_highlights=MAX_HIGHLIGHTS,
                max_grammar=MAX_GRAMMAR_POINTS,
                digests=json.dumps(list(digests), ensure_ascii=False, indent=1),
            ),
        )
        merged = self._call(prompt, "session_review_merge", MERGE_MAX_TOKENS)
        if not str(merged.get("summary_ja") or "").strip():
            raise SessionReviewError("Merged review has no Japanese summary")
        return merged

    def generate_quiz(
        self,
        merged: dict,
        digests: Sequence[dict],
        lines: Sequence[ReviewLine],
        game_title: str,
        count: int,
        progress: Optional[ProgressCallback] = None,
    ) -> List[QuizQuestion]:
        """Batched so each call stays small; later batches see earlier questions to avoid repeats."""
        char_count = sum(len(ln.text) for ln in lines)
        dialogue_section = (
            prompts.render(prompts.QUIZ_DIALOGUE_SECTION, dialogue=format_dialogue(lines))
            if char_count <= QUIZ_FULL_DIALOGUE_MAX_CHARS
            else "(Full dialogue omitted for length; rely on the digests.)"
        )
        questions: List[QuizQuestion] = []
        batch_index = 0
        while len(questions) < count:
            batch_index += 1
            batch_count = min(QUIZ_BATCH_SIZE, count - len(questions))
            prompt = prompts.render(
                prompts.QUIZ_PROMPT,
                **self._values(
                    game_title=game_title,
                    count=batch_count,
                    id_prefix=f"q{batch_index}-",
                    already_asked=json.dumps([q.question_ja for q in questions], ensure_ascii=False) or "[]",
                    summary_ja=merged.get("summary_ja", ""),
                    highlights=json.dumps(merged.get("highlights", []), ensure_ascii=False, indent=1),
                    digests=json.dumps(
                        [{"summary_ja": d.get("summary_ja", ""), "events_ja": d.get("events_ja", [])} for d in digests],
                        ensure_ascii=False,
                        indent=1,
                    ),
                    dialogue_section=dialogue_section,
                ),
            )
            data = self._call(prompt, "session_review_quiz", QUIZ_MAX_TOKENS)
            batch = [
                q
                for i, raw in enumerate(_as_list(data.get("questions")))
                if isinstance(raw, dict) and (q := _question_from_dict(raw, f"q{batch_index}-{i + 1}"))
            ]
            if not batch:
                raise SessionReviewError("Quiz generation returned no questions")
            questions.extend(batch[:batch_count])
            if progress and len(questions) < count:
                progress("quiz", f"{len(questions)}/{count}")
        return questions

    def grade_answer(
        self, question: QuizQuestion, answer: str, source_lines: Sequence[ReviewLine], game_title: str
    ) -> QuizGrade:
        if not answer or not answer.strip():
            raise ValueError("Enter an answer in Japanese.")
        prompt = prompts.render(
            prompts.GRADE_PROMPT,
            **self._values(
                game_title=game_title,
                question=json.dumps(asdict(question), ensure_ascii=False, indent=1),
                source_lines=format_dialogue(source_lines) or "(no source lines recorded)",
                answer=answer.strip(),
            ),
        )
        data = self._call(prompt, "session_review_grade", GRADE_MAX_TOKENS)
        verdict, score = _verdict_and_score(data)
        return QuizGrade(
            verdict=verdict,
            score=score,
            feedback_ja=str(data.get("feedback_ja") or ""),
            feedback_en=str(data.get("feedback_en") or ""),
            japanese_fixes=_wording_fixes(data.get("japanese_fixes"), answer),
            model_answer_ja=str(data.get("model_answer_ja") or ""),
            reply_ja=str(data.get("reply_ja") or ""),
            reply_en=str(data.get("reply_en") or ""),
        )

    def discuss_grade(
        self,
        question: QuizQuestion,
        answer: str,
        grade: dict,
        history: Sequence[dict],
        message: str,
        source_lines: Sequence[ReviewLine],
        game_title: str,
    ) -> dict:
        """The learner questions a grade; returns {reply_ja, reply_en, revised: {...} | None}."""
        if not message or not message.strip():
            raise ValueError("Write your question or objection.")
        shown_grade = {k: grade.get(k) for k in ("verdict", "score", "feedback_ja", "feedback_en", "model_answer_ja")}
        prompt = prompts.render(
            prompts.DISCUSS_PROMPT,
            **self._values(
                game_title=game_title,
                question=json.dumps(asdict(question), ensure_ascii=False, indent=1),
                source_lines=format_dialogue(source_lines) or "(no source lines recorded)",
                answer=answer,
                grade=json.dumps(shown_grade, ensure_ascii=False, indent=1),
                history=json.dumps(list(history), ensure_ascii=False, indent=1),
                message=message.strip(),
            ),
        )
        data = self._call(prompt, "session_review_discuss", GRADE_MAX_TOKENS)
        revised = data.get("revised")
        if isinstance(revised, dict):
            verdict, score = _verdict_and_score(revised)
            revised = {
                "verdict": verdict,
                "score": score,
                "feedback_ja": str(revised.get("feedback_ja") or ""),
                "feedback_en": str(revised.get("feedback_en") or ""),
            }
        else:
            revised = None
        return {
            "reply_ja": str(data.get("reply_ja") or ""),
            "reply_en": str(data.get("reply_en") or ""),
            "revised": revised,
        }

    # -- Whole pipeline ------------------------------------------------------
    def run(
        self,
        lines: Sequence[ReviewLine],
        game_title: str,
        progress: Optional[ProgressCallback] = None,
        question_count: Optional[int] = None,
    ) -> SessionReviewResult:
        lines = [ln for ln in lines if ln.text.strip()]
        if not lines:
            raise SessionReviewError("No lines in this session")
        char_count = sum(len(ln.text) for ln in lines)
        notify = progress or (lambda stage, detail: None)

        chunks = chunk_lines(lines, self.chunk_chars)
        digests: List[dict] = []
        for i, chunk in enumerate(chunks, start=1):
            notify("digest", f"{i}/{len(chunks)}")
            digests.append(self.digest_chunk(chunk, i, len(chunks), game_title))

        notify("merge", "")
        merged = self.merge_digests(digests, game_title)

        count = question_count if question_count is not None else quiz_question_count(char_count)
        notify("quiz", f"0/{count}")
        quiz = self.generate_quiz(merged, digests, lines, game_title, count, progress=notify) if count > 0 else []

        highlights = [_highlight_from_dict(h) for h in _as_list(merged.get("highlights")) if isinstance(h, dict)]
        highlights, quiz, notes = check_consistency(highlights, quiz, lines)
        grammar = [
            g for g in (_grammar_from_dict(d) for d in _as_list(merged.get("grammar")) if isinstance(d, dict)) if g
        ]
        grammar, notes["grammar_relinked"], notes["grammar_dropped"] = anchor_quotes(grammar, lines)
        grammar = grammar[:MAX_GRAMMAR_POINTS]
        if any(notes.values()) and self.logger is not None:
            self.logger.info(f"Session review consistency pass: {notes}")

        return SessionReviewResult(
            summary_ja=str(merged.get("summary_ja") or ""),
            summary_en=str(merged.get("summary_en") or ""),
            characters=[c for c in _as_list(merged.get("characters")) if isinstance(c, dict)],
            highlights=highlights,
            may_have_missed_ja=[str(x) for x in _as_list(merged.get("may_have_missed_ja"))],
            may_have_missed_en=[str(x) for x in _as_list(merged.get("may_have_missed_en"))],
            quiz=quiz,
            digests=digests,
            line_count=len(lines),
            char_count=char_count,
            grammar=grammar,
        )


def build_generator(logger=None) -> SessionReviewGenerator:
    """Generator wired to the user's configured AI provider (NanoGPT via the OpenAI provider, etc.)."""
    from GameSentenceMiner.ai.service import AIService, snapshot_config
    from GameSentenceMiner.util.config.configuration import get_config
    from GameSentenceMiner.util.config.configuration import logger as default_logger

    config = get_config()
    log = logger or default_logger
    service = AIService(config_snapshot=snapshot_config(config.ai, config.general), logger=log)
    return SessionReviewGenerator(service, native_language=config.general.get_native_language_name(), logger=log)
