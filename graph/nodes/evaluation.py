"""
graph/nodes/evaluation.py

Step 3 of the product flow — the "Evaluate -> Prompt Next" half of the
per-question loop:
  await_user_answer [interrupt, in interview.py]
    -> evaluate_answer -> self_critique_evaluation -> (revise | approved)
    -> render_evaluation -> await_next_signal [interrupt]
    -> loop_decision -> (continue: back to generate_question | end)

Per the brief: evaluation must explicitly include (a) a structured
breakdown across Technical Depth / Clarity & Delivery / Vulnerability
Analysis, (b) the Expected Senior-Level Answer, and (c) an explicit
explanation of the flaws in the candidate's current answer. All three are
produced by ONE structured LLM call in evaluate_answer — they're facets of
a single judgment, not separable steps, so splitting them into multiple
nodes would just add interrupt-irrelevant graph complexity without
buying anything.

Self-RAG loop guard: same pattern as interview.py, capped at
MAX_SELF_CRITIQUE_REVISIONS, force-approves past the cap.

The elastic "ask for more past n" behavior from the brief is implemented
entirely as a copy variant on the await_next_signal interrupt payload —
see loop_decision's docstring for why this isn't a separate graph node.
"""
from pathlib import Path

from langgraph.types import interrupt
from pydantic import BaseModel, Field

from config.settings import MAX_SELF_CRITIQUE_REVISIONS
from graph.llm import get_grader_llm, structured
from graph.state import GraphState

PROMPTS_DIR = Path(__file__).resolve().parent.parent.parent / "prompts"


def _load_prompt(filename: str) -> str:
    return (PROMPTS_DIR / filename).read_text()


_EVALUATION_RUBRIC_PROMPT = _load_prompt("evaluation_rubric.md")
_EVALUATION_CRITIQUE_PROMPT = _load_prompt("self_critique_evaluation.md")


# --- Structured output schemas for this file's LLM calls ---

class AnswerEvaluation(BaseModel):
    technical_depth: str = Field(description="2-4 sentence assessment of technical depth.")
    clarity_delivery: str = Field(description="2-4 sentence assessment of clarity and delivery.")
    vulnerability_analysis: str = Field(description="2-4 sentence assessment of whether the loophole was addressed.")
    flaws_in_answer: str = Field(description="Direct explanation of what's wrong or missing in the candidate's answer.")
    expected_answer: str = Field(description="The comprehensive senior-level answer itself.")


class EvaluationCritique(BaseModel):
    verdict: str = Field(description='Either "revise" or "approved".')
    notes: str = Field(description="1-3 sentences explaining the verdict.")


def evaluate_answer(state: GraphState) -> dict:
    current = next(q for q in state.questions if q.question_id == state.current_question_id)

    llm = get_grader_llm()
    structured_llm = structured(llm, AnswerEvaluation)

    prompt = (
        f"{_EVALUATION_RUBRIC_PROMPT}\n\n"
        f"---\n"
        f"Question asked: {current.question_text}\n"
        f"Loophole this question targets: {current.loophole_summary}\n"
        f"Candidate's answer: {current.user_answer}"
    )
    result: AnswerEvaluation = structured_llm.invoke(prompt)

    updated_questions = [
        q.model_copy(update={
            "eval_technical_depth": result.technical_depth,
            "eval_clarity_delivery": result.clarity_delivery,
            "eval_vulnerability_analysis": result.vulnerability_analysis,
            "eval_flaws_in_answer": result.flaws_in_answer,
            "expected_answer": result.expected_answer,
        }) if q.question_id == state.current_question_id else q
        for q in state.questions
    ]

    return {"questions": updated_questions}


def self_critique_evaluation(state: GraphState) -> dict:
    current = next(q for q in state.questions if q.question_id == state.current_question_id)

    llm = get_grader_llm()
    structured_llm = structured(llm, EvaluationCritique)

    prompt = (
        f"{_EVALUATION_CRITIQUE_PROMPT}\n\n"
        f"---\n"
        f"Question: {current.question_text}\n"
        f"Candidate's answer: {current.user_answer}\n\n"
        f"Technical Depth: {current.eval_technical_depth}\n"
        f"Clarity & Delivery: {current.eval_clarity_delivery}\n"
        f"Vulnerability Analysis: {current.eval_vulnerability_analysis}\n"
        f"Flaws in answer: {current.eval_flaws_in_answer}\n"
        f"Expected answer: {current.expected_answer}"
    )
    critique: EvaluationCritique = structured_llm.invoke(prompt)

    verdict = critique.verdict if critique.verdict in ("revise", "approved") else "approved"

    if verdict == "revise" and current.eval_revision_count >= MAX_SELF_CRITIQUE_REVISIONS:
        verdict = "approved"

    updated_questions = [
        q.model_copy(update={
            "eval_revision_count": q.eval_revision_count + (1 if verdict == "revise" else 0),
        }) if q.question_id == state.current_question_id else q
        for q in state.questions
    ]

    return {
        "questions": updated_questions,
        "last_evaluation_critique_verdict": verdict,
    }


def evaluation_revision_decision(state: GraphState) -> str:
    """Conditional edge function — routes back to evaluate_answer on
    'revise', or forward to render_evaluation on 'approved'."""
    return state.last_evaluation_critique_verdict or "approved"


def render_evaluation(state: GraphState) -> dict:
    """
    No-op pass-through node by design: the actual rendering happens in
    ui/components.py, reading the QuestionRecord straight from state. This
    node exists as a distinct graph step (rather than folding render logic
    into self_critique_evaluation) purely so the graph's shape stays
    legible — "evaluation is approved" and "evaluation is now visible to
    the user" are conceptually different moments, even though no state
    mutation happens between them today.
    """
    return {}


def _build_next_signal_message(state: GraphState) -> str:
    """
    Implements the brief's elastic n behavior as message copy rather than
    graph structure: once questions_asked >= n_questions, the interrupt's
    prompt changes from "ready for the next question?" to offering the
    choice to wrap up or keep going. Both paths resume through the SAME
    interrupt node — loop_decision below reads the resume value, not a
    different node, to decide whether to continue.
    """
    asked = state.questions_asked
    n = state.n_questions or asked
    if asked < n:
        return "Let me know when you're ready for the next question."
    return (
        f"That's all {n} questions I originally pitched. "
        f"Want me to generate more, or shall we wrap up here?"
    )


def await_next_signal(state: GraphState) -> dict:
    """
    Interrupt #3. Resume value is expected to be one of:
      "continue" -> generate another question (whether within original n
                    or past it on explicit request — loop_decision doesn't
                    care which, it just checks the resume signal)
      "end"      -> finish the interview
    The UI layer (ui/interrupt_router.py) is responsible for presenting the
    right buttons based on next_signal_message context, but the graph only
    ever sees the resolved "continue"/"end" string.
    """
    message = _build_next_signal_message(state)

    raw_resume = interrupt({
        "kind": "await_next",
        "message": message,
        "questions_asked": state.questions_asked,
        "n_questions": state.n_questions,
    })

    # Normalize whatever the UI sends back into exactly "continue" or "end" —
    # the UI layer may send True/False, "more"/"done", etc. depending on
    # which button variant was shown; this is the one place that ambiguity
    # gets resolved so loop_decision can do a trivial string match.
    resolved = "continue" if raw_resume in ("continue", "more", True) else "end"

    return {
        "next_signal_message": message,
        "last_next_signal_response": resolved,
    }


def loop_decision(state: GraphState) -> str:
    """
    Conditional edge function after await_next_signal. Reads
    last_next_signal_response, which await_next_signal just normalized to
    exactly "continue" or "end" regardless of what raw value the UI sent
    back via Command(resume=...). This intentionally ignores n_questions
    here — the brief's elastic-n behavior means "have we hit n" only
    changes the INTERRUPT MESSAGE (see _build_next_signal_message above),
    never the routing decision itself, which is always driven by what the
    user actually chose.
    """
    return state.last_next_signal_response or "end"
