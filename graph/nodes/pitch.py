"""
graph/nodes/pitch.py

Step 2 of the product flow:
  compute_pitch -> await_pitch_confirmation [interrupt #1] -> generate_question (interview.py)

compute_pitch sizes the project (file count + loophole count + severity)
into n in [MIN_QUESTIONS, MAX_QUESTIONS], per the brief's "dynamically set
between 5 and 30" requirement. The sizing function is intentionally simple
and legible rather than another LLM call — n is a scoping decision, not a
judgment call that benefits from generation, and keeping it deterministic
means the same repo always gets a consistent pitch.
"""
from langgraph.types import interrupt

from config.settings import MIN_QUESTIONS, MAX_QUESTIONS
from graph.state import GraphState
from graph.llm import get_grader_llm
from pydantic import BaseModel

_SEVERITY_WEIGHT = {"minor": 1, "moderate": 2, "major": 3}


def _compute_n(state: GraphState) -> int:
    """
    Sizing heuristic: starts from loophole count/severity (the actual
    substance available to ask about — more directly meaningful than raw
    file count, since a 500-file repo with 3 trivial loopholes shouldn't
    pitch 30 questions it can't ground). File tree size is a secondary,
    smaller-weight signal for overall project scope.
    """
    if not state.loopholes:
        return MIN_QUESTIONS

    severity_score = sum(_SEVERITY_WEIGHT.get(l.severity, 2) for l in state.loopholes)
    # Each loophole can sustain ~2-4 distinct angles of questioning
    # depending on severity; this maps severity_score into a raw count
    # before clamping to the allowed range.
    raw_n = severity_score * 2

    file_count = len(state.retrieved_context.split("\n")) if state.retrieved_context else 0
    if file_count > 150:
        raw_n += 4
    elif file_count > 50:
        raw_n += 2

    return max(MIN_QUESTIONS, min(MAX_QUESTIONS, raw_n))


def compute_pitch(state: GraphState) -> dict:
    n = _compute_n(state)
    message = (
        f"Based on the scope of this project, I can generate up to {n} valuable, "
        f"hard-hitting questions. Shall we proceed with the Q&A interview?"
    )
    return {"n_questions": n, "pitch_message": message}

class PitchAdjustment(BaseModel):
    new_n: int

def await_pitch_confirmation(state: GraphState) -> dict:
    raw_resume = interrupt({
        "kind": "confirm_pitch",
        "message": state.pitch_message,
        "n": state.n_questions,
    })
    
    if raw_resume == "approved":
        return {"pitch_confirmed": True, "pitch_feedback": None}
    
    # Now the function is cleaner!
    llm = get_grader_llm(temperature=0.0)
    structured_llm = llm.with_structured_output(PitchAdjustment)
    
    prompt = f"The user originally pitched {state.n_questions} questions. They replied: '{raw_resume}'. How many questions do they want now? Reply with just the integer between 1 and 30."
    try:
        adjustment = structured_llm.invoke(prompt)
        new_n = max(1, min(30, adjustment.new_n))
    except:
        new_n = state.n_questions 
        
    return {
        "pitch_confirmed": True, 
        "n_questions": new_n,
        "pitch_feedback": str(raw_resume)
    }
   