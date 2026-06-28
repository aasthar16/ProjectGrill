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


class ResumeBullets(BaseModel):
    """Schema for multiple resume bullets."""
    bullets: list[str] = Field(
        description="1-5 polished, metric-driven resume bullets. Each bullet should be a complete sentence.",
        min_length=1,
        max_length=6,
    )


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
        return {"resume_bullets": []}

    tech_str = ', '.join(state.tech_stack) if state.tech_stack else 'unspecified'

    # Determine how many bullets the user wants (default 1 for first generation)
    num_bullets = 1
    if state.resume_feedback:
        # Parse user feedback for number requests like "give me 3" or "make it 2 bullets"
        feedback_lower = state.resume_feedback.lower()
        import re
        number_match = re.search(r'(\d+)\s*(?:bullet|point|line)', feedback_lower)
        if number_match:
            num_bullets = int(number_match.group(1))
            num_bullets = max(1, min(5, num_bullets))  # Clamp between 1-5

    # If feedback exists, use revision prompt
    if state.resume_feedback and state.resume_bullets:
        llm = get_interviewer_llm(temperature=0.2)
        structured_llm = structured(llm, ResumeBullets)
        
        # Build history context
        history_context = ""
        if state.resume_revision_history and len(state.resume_revision_history) > 1:
            history_context = "Previous rejected versions:\n"
            for i, (feedback, version) in enumerate(zip(
                state.resume_revision_history[:-1],
                state.resume_bullet_versions  # Already strings now
            )):
                history_context += f"Version {i+1}: \"{version}\"\nRejected because: \"{feedback}\"\n\n"
            history_context += "Do NOT repeat these patterns.\n\n"
        
        prompt = (
            f"Rewrite the resume bullets based on user feedback.\n\n"
            f"{history_context}"
            f"Previous bullets (rejected):\n" + 
            "\n".join(f"- {b}" for b in state.resume_bullets) + "\n\n"
            f"User feedback: \"{state.resume_feedback}\"\n\n"
            f"Generate exactly {num_bullets} resume bullet(s). "
            f"Each bullet must be a single continuous sentence starting with an action verb. "
            f"Be specific about technologies and include quantified impact where supported.\n\n"
            f"Technical context: {state.strongest_decision}\n"
            f"Tech stack: {tech_str}"
        )
    else:
        # First-time generation
        llm = get_interviewer_llm(temperature=0.4)
        structured_llm = structured(llm, ResumeBullets)
        
        prompt = (
            f"Write {num_bullets} polished, metric-driven resume bullet point(s) based on this technical decision. "
            f"Each bullet must be a single continuous sentence. "
            f"Start each with a strong action verb, be specific about the technique/technology used, "
            f"and include a plausible quantified impact where the code reasonably supports one. "
            f"Do not invent specific numbers that aren't supportable from context.\n\n"
            f"Generate exactly {num_bullets} bullet(s).\n\n"
            f"Technical decision: {state.strongest_decision}\n"
            f"Tech stack: {tech_str}"
        )
    
    # Try structured output, fallback to plain text
    try:
        result: ResumeBullets = structured_llm.invoke(prompt)
        bullets = result.bullets
    except Exception:
        # Fallback: plain LLM call
        fallback_llm = get_interviewer_llm(temperature=0.2)
        response = fallback_llm.invoke(
            prompt + "\n\nOutput each bullet on a new line, prefixed with '- '."
        )
        text = response.content if hasattr(response, "content") else str(response)
        # Parse bullets from text
        bullets = []
        for line in text.strip().split("\n"):
            line = line.strip()
            if line.startswith(("- ", "* ", "• ", "1. ", "2. ", "3. ", "4. ", "5. ")):
                line = line.split(". ", 1)[-1] if ". " in line else line.lstrip("- *•12345. ")
                bullets.append(line.strip())
        if not bullets:
            bullets = [text.strip()]

    return {"resume_bullets": bullets[:5]}  # Max 5 bullets


def await_resume_feedback(state: GraphState) -> dict:
    """
    Interrupt to ask the user if they like the resume bullets or want changes.
    """
    # Format bullets for display
    bullets_display = "\n".join(f"• {b}" for b in state.resume_bullets)
    
    raw_resume = interrupt({
        "kind": "await_resume_feedback",
        "bullet": bullets_display,
        "bullets": state.resume_bullets,
    })

    if raw_resume == "approved":
        return {"resume_approved": True, "resume_feedback": None}
    else:
        feedback_history = state.resume_revision_history + [str(raw_resume)]
        bullet_versions = state.resume_bullet_versions + [state.resume_bullets]  # ✅ Fixed
        
        return {
            "resume_approved": False,
            "resume_feedback": str(raw_resume),
            "resume_revision_history": feedback_history,
            "resume_bullet_versions": bullet_versions,
        }

def resume_feedback_decision(state: GraphState) -> str:
    """Conditional edge: loops back to generate_resume_bullet or proceeds."""
    if state.resume_approved:
        return "approved"
    return "revise"


def render_immediate_value(state: GraphState) -> dict:
    """No-op pass-through node."""
    return {}

def await_resume_feedback(state: GraphState) -> dict:
    """
    Interrupt to ask the user if they like the resume bullets or want changes.
    """
    # Format bullets for display
    bullets_display = "\n".join(f"• {b}" for b in state.resume_bullets)
    
    raw_resume = interrupt({
        "kind": "await_resume_feedback",
        "bullet": bullets_display,
        "bullets": state.resume_bullets,
    })

    if raw_resume == "approved":
        return {"resume_approved": True, "resume_feedback": None}
    else:
        feedback_history = state.resume_revision_history + [str(raw_resume)]
        # FIX: Convert bullets list to a single string for version tracking
        bullet_versions = state.resume_bullet_versions + [" | ".join(state.resume_bullets)]
        
        return {
            "resume_approved": False,
            "resume_feedback": str(raw_resume),
            "resume_revision_history": feedback_history,
            "resume_bullet_versions": bullet_versions,
        }

