"""
graph/nodes/analysis.py

Step 1 of the product flow, final stretch:
  analyze_codebase -> generate_resume_bullet -> await_resume_feedback -> render_immediate_value -> compute_pitch
"""
from pydantic import BaseModel, Field
from langgraph.types import interrupt

from graph.llm import get_grader_llm, get_interviewer_llm, structured
from graph.state import GraphState, Loophole


class CodebaseAnalysis(BaseModel):
    tech_stack: list[str] = Field(description="Languages, frameworks, and major libraries actually evidenced in the code.")
    loopholes: list[Loophole] = Field(
        description="3-4 specific architectural weaknesses or trade-offs, each grounded in actual file references.",
        min_length=3,
        max_length=4,
    )
    strongest_decision: str = Field(
        description="The single most impressive, well-reasoned technical decision visible in the code — the basis for a resume bullet."
    )


class ResumeBullet(BaseModel):
    bullet: str = Field(description="One polished, metric-driven resume bullet, ready to paste into a resume.")


def analyze_codebase(state: GraphState) -> dict:
    llm = get_grader_llm(temperature=0.2)  
    structured_llm = structured(llm, CodebaseAnalysis)

    context = state.retrieved_context or ""
    if context.startswith("ERROR:") or not context.strip():
        return {
            "tech_stack": [],
            "loopholes": [
                Loophole(
                    summary="Repository content could not be retrieved — analysis is unavailable until a readable public repo URL is provided.",
                    file_refs=[],
                    severity="major",
                )
            ],
            "strongest_decision": "N/A — repository content was not accessible.",
        }

    resume_hint = (
        f"\n\nCandidate's resume (for context only, do not let it override what the code shows):\n{state.resume_text}"
        if state.resume_text else ""
    )

    prompt = (
        "You are a Principal Engineer reviewing this repository's code. Identify the actual "
        "tech stack from what's evidenced in the files, 3-4 specific architectural loopholes "
        "or trade-offs (each must reference real file paths from the context — no generic "
        "observations that could apply to any codebase), and the single strongest, most "
        "well-reasoned technical decision visible in the code.\n\n"
        f"--- Repository context ---\n{context[:30000]}"  
        f"{resume_hint}"
    )
    result: CodebaseAnalysis = structured_llm.invoke(prompt)

    return {
        "tech_stack": result.tech_stack,
        "loopholes": result.loopholes,
        "strongest_decision": result.strongest_decision,
    }


def generate_resume_bullet(state: GraphState) -> dict:
    if not state.strongest_decision or state.strongest_decision.startswith("N/A"):
        return {"resume_bullet": None}

    llm = get_interviewer_llm(temperature=0.4)
    structured_llm = structured(llm, ResumeBullet)
    
    tech_str = ', '.join(state.tech_stack) if state.tech_stack else 'unspecified'

    # If feedback exists, use a STRICT revision prompt.
    if state.resume_feedback and state.resume_bullet:
        prompt = (
            f"You previously drafted this resume bullet:\n\"{state.resume_bullet}\"\n\n"
            f"The user REJECTED it with this specific instruction:\n\"{state.resume_feedback}\"\n\n"
            f"Rewrite the bullet to STRICTLY satisfy their instruction. "
            f"Do not ignore their feedback. Keep it a single, professional resume bullet."
        )
    else:
        # First-time generation prompt
        prompt = (
            "Write ONE polished, metric-driven resume bullet point based on this technical "
            "decision. Follow standard resume bullet conventions: start with a strong action verb, "
            "be specific about the technique/technology used, and include a plausible quantified "
            "impact where the code reasonably supports one. "
            "Do not invent specific numbers that aren't supportable from context.\n\n"
            f"Technical decision: {state.strongest_decision}\n"
            f"Tech stack: {tech_str}"
        )
        
    result: ResumeBullet = structured_llm.invoke(prompt)

    return {"resume_bullet": result.bullet}
def await_resume_feedback(state: GraphState) -> dict:
    """
    Interrupt to ask the user if they like the resume bullet or want changes.
    """
    raw_resume = interrupt({
        "kind": "await_resume_feedback",
        "bullet": state.resume_bullet,
    })

    if raw_resume == "approved":
        return {"resume_approved": True, "resume_feedback": None}
    else:
        return {"resume_approved": False, "resume_feedback": str(raw_resume)}


def resume_feedback_decision(state: GraphState) -> str:
    """Conditional edge: loops back to generate_resume_bullet or proceeds."""
    if state.resume_approved:
        return "approved"
    return "revise"


def render_immediate_value(state: GraphState) -> dict:
    """No-op pass-through node."""
    return {}