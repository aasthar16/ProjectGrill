"""
The GraphState schema. Every node reads/writes a subset of these fields.
Pydantic with extra="forbid" so a typo'd key in a node's return dict raises
immediately instead of silently vanishing into an ignored field — exactly
the failure mode the LangGraph community has flagged as the most common
state-management bug (see Phase 1 research notes).
"""
from typing import Literal, Optional

from pydantic import BaseModel, Field


class Loophole(BaseModel):
    """One identified architectural weakness/trade-off, grounded in actual
    file references so later nodes (question generation, evaluation) can
    point back to specific code."""
    summary: str
    file_refs: list[str] = Field(default_factory=list)
    severity: Literal["minor", "moderate", "major"] = "moderate"


class QuestionRecord(BaseModel):
    """One interview question plus its full lifecycle: asked, answered,
    evaluated. Kept as a single record so the transcript can render history
    without re-deriving anything."""
    question_id: str
    loophole_summary: str          # which loophole this question targets
    question_text: str
    trend_context: Optional[str] = None   # what web search surfaced, if anything
    self_critique_notes: Optional[str] = None
    revision_count: int = 0

    user_answer: Optional[str] = None

    eval_technical_depth: Optional[str] = None
    eval_clarity_delivery: Optional[str] = None
    eval_vulnerability_analysis: Optional[str] = None
    eval_flaws_in_answer: Optional[str] = None
    expected_answer: Optional[str] = None
    eval_revision_count: int = 0


class GraphState(BaseModel):
    model_config = {"extra": "forbid"}

    # --- Step 1 inputs ---
    repo_url: str
    resume_text: Optional[str] = None

    # --- Step 1: CRAG retrieval ---
    retrieved_context: Optional[str] = None
    retrieval_relevance: Optional[Literal["weak", "strong"]] = None
    crag_retry_count: int = 0
    crag_broadened_query: Optional[str] = None
    role: str = "Senior Engineer"
    # --- Step 1: analysis + immediate value ---
    tech_stack: list[str] = Field(default_factory=list)
    loopholes: list[Loophole] = Field(default_factory=list)
    strongest_decision: Optional[str] = None   # basis for the resume bullet
    # resume_bullet: Optional[str] = None
    resume_bullets: list[str] = Field(default_factory=list) 

    # --- Step 2: dynamic pitch ---
    n_questions: Optional[int] = None
    pitch_message: Optional[str] = None
    pitch_confirmed: bool = False
    # NEW: Memory for pitch feedback
    pitch_feedback: Optional[str] = None
    repo_name: str = "" 

    # --- Step 3: interview loop ---
    questions: list[QuestionRecord] = Field(default_factory=list)
    questions_asked: int = 0                   # len(questions) once each is generated
    current_question_id: Optional[str] = None
    next_signal_message: Optional[str] = None  # varies once n is exhausted

    # --- loop control (Self-RAG / CRAG guards live in node closures, but the
    # last critique verdict is kept here for the conditional edge to read) ---
    last_question_critique_verdict: Optional[Literal["revise", "approved"]] = None
    last_evaluation_critique_verdict: Optional[Literal["revise", "approved"]] = None
    last_next_signal_response: Optional[Literal["continue", "end"]] = None
    
    # NEW: Memory for resume feedback

    resume_feedback: Optional[str] = None
    resume_approved: bool = False
    resume_revision_history: list[str] = Field(default_factory=list)  # NEW: track all feedback
    resume_bullet_versions: list[str] = Field(default_factory=list)   # NEW: track all versions

    
    