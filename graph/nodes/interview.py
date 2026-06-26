"""
graph/nodes/interview.py

Step 3 of the product flow — the "Ask" half of the per-question loop:
  generate_question -> self_critique_question -> (revise loop | approved) -> await_user_answer [interrupt]

Each question is grounded in one of the loopholes identified in Step 1
(graph/nodes/analysis.py) and sharpened with a live web search for current
production trends relevant to that loophole's tech.

Self-RAG loop guard: capped at MAX_SELF_CRITIQUE_REVISIONS (config/settings.py).
If the critique still says "revise" after the cap, the node force-approves
rather than looping forever — this mirrors the standard "hard limits +
conditional edges" guard against runaway self-correction described in the
Phase 1 research notes.
"""
import uuid
from pathlib import Path

from langgraph.types import interrupt
from pydantic import BaseModel, Field

from config.settings import MAX_SELF_CRITIQUE_REVISIONS
from graph.llm import get_interviewer_llm, get_grader_llm, structured
from graph.state import GraphState, QuestionRecord, Loophole


PROMPTS_DIR = Path(__file__).resolve().parent.parent.parent / "prompts"


def _load_prompt(filename: str) -> str:
    return (PROMPTS_DIR / filename).read_text()


_PERSONA_PROMPT = _load_prompt("interviewer_persona.md")
_QUESTION_CRITIQUE_PROMPT = _load_prompt("self_critique_question.md")


# --- Structured output schemas for this file's LLM calls ---

class GeneratedQuestion(BaseModel):
    """What generate_question asks the interviewer LLM to produce."""
    question_text: str = Field(description="The single interview question, as the interviewer would say it aloud.")


class QuestionCritique(BaseModel):
    verdict: str = Field(description='Either "revise" or "approved".')
    notes: str = Field(description="1-3 sentences explaining the verdict — what's wrong, or why it's strong.")


def _pick_target_loophole(state: GraphState) -> "Loophole | None":
    """
    Picks a loophole that hasn't been used yet if possible, 
    falling back to round-robin only if all have been used.
    """
    if not state.loopholes:
        return None
        
    # Get loopholes already targeted by questions
    used_summaries = {q.loophole_summary for q in state.questions}
    available = [l for l in state.loopholes if l.summary not in used_summaries]
    
    # If all loopholes used, reset to round-robin
    if not available:
        idx = state.questions_asked % len(state.loopholes)
        return state.loopholes[idx]
        
    return available[0]

def _search_current_trends(topic_hint: str) -> str:
    """
    Placeholder for the bound web-search tool call. In the full
    implementation this invokes the LLM with a web_search tool bound and
    captures a short synthesis of current production trends relevant to
    topic_hint (e.g. "FastAPI background tasks vs Celery in 2026",
    "deprecated requests patterns"). Kept as an isolated function so the
    actual search-tool wiring can be swapped in without touching the nodes
    that call it.
    """
    llm = get_interviewer_llm(temperature=0.3)
    # NOTE: tool binding for live web search is wired in a later pass —
    # this currently asks the model to reason from its own knowledge as a
    # placeholder, clearly distinct from a true grounded search result.
    response = llm.invoke(
        f"In 1-2 sentences, what's a current (2026) production engineering "
        f"consideration relevant to: {topic_hint}? "
        f"Be specific — name a real pattern, deprecation, or standard, not generic advice."
    )
    return response.content if hasattr(response, "content") else str(response)


def generate_question(state: GraphState) -> dict:
    target_loophole = _pick_target_loophole(state)
    if target_loophole is None:
        # Defensive fallback — should not happen if analyze_codebase ran
        # correctly, but a node must never crash the graph on bad upstream data.
        target_loophole = type(
            "Fallback", (), {"summary": "general architectural judgment", "file_refs": []}
        )()

    trend_context = _search_current_trends(target_loophole.summary)

    llm = get_interviewer_llm()
    structured_llm = structured(llm, GeneratedQuestion)

    file_refs_str = ", ".join(target_loophole.file_refs) if target_loophole.file_refs else "the relevant code"
    prompt = (
        f"{_PERSONA_PROMPT}\n\n"
        f"---\n"
        f"Loophole to ground this question in: {target_loophole.summary}\n"
        f"Relevant files: {file_refs_str}\n"
        f"Current production trend context: {trend_context}\n\n"
        f"Write ONE hyper-specific interview question that tests why the candidate "
        f"made this decision versus current industry standards. Tie it explicitly "
        f"to the file context and the trend context above."
    )
    result: GeneratedQuestion = structured_llm.invoke(prompt)

    question_id = str(uuid.uuid4())[:8]
    new_record = QuestionRecord(
        question_id=question_id,
        loophole_summary=target_loophole.summary,
        question_text=result.question_text,
        trend_context=trend_context,
        revision_count=0,
    )

    return {
        "questions": state.questions + [new_record],
        "current_question_id": question_id,
    }


def self_critique_question(state: GraphState) -> dict:
    current = next(q for q in state.questions if q.question_id == state.current_question_id)

    llm = get_grader_llm()
    structured_llm = structured(llm, QuestionCritique)

    prompt = (
        f"{_QUESTION_CRITIQUE_PROMPT}\n\n"
        f"---\n"
        f"Loophole this question targets: {current.loophole_summary}\n"
        f"Trend context it should incorporate: {current.trend_context}\n"
        f"The question as written: {current.question_text}"
    )
    critique: QuestionCritique = structured_llm.invoke(prompt)

    verdict = critique.verdict if critique.verdict in ("revise", "approved") else "approved"

    # Force-approve once the revision cap is hit, regardless of verdict —
    # the hard loop guard described above.
    if verdict == "revise" and current.revision_count >= MAX_SELF_CRITIQUE_REVISIONS:
        verdict = "approved"

    updated_questions = [
        q.model_copy(update={
            "self_critique_notes": critique.notes,
            "revision_count": q.revision_count + (1 if verdict == "revise" else 0),
        }) if q.question_id == state.current_question_id else q
        for q in state.questions
    ]

    return {
        "questions": updated_questions,
        "last_question_critique_verdict": verdict,
    }


def question_revision_decision(state: GraphState) -> str:
    """Conditional edge function — routes back to generate_question on
    'revise', or forward to await_user_answer on 'approved'."""
    return state.last_question_critique_verdict or "approved"


def await_user_answer(state: GraphState) -> dict:
    """
    Interrupt #2. Pauses with a payload the UI can render directly:
    the question text, which loophole it targets (useful for a UI badge),
    and a stable question_id for keying the Streamlit text_area widget.

    Resumes with the user's free-text answer (a plain string), which is
    written onto the matching QuestionRecord.
    """
    current = next(q for q in state.questions if q.question_id == state.current_question_id)

    user_answer = interrupt({
        "kind": "await_answer",
        "question_id": current.question_id,
        "question": current.question_text,
        "loophole": current.loophole_summary,
    })

    updated_questions = [
        q.model_copy(update={"user_answer": user_answer})
        if q.question_id == state.current_question_id else q
        for q in state.questions
    ]

    return {
        "questions": updated_questions,
        "questions_asked": state.questions_asked + 1,
    }
