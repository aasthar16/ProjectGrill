"""
ui/interrupt_router.py

Dispatches the graph's current pending interrupt to the right Streamlit widget, 
and resumes the graph with whatever the user submits.
"""
import streamlit as st
from ui.graph_runner import run_or_resume, GraphRunError

def render_interrupt(interrupt, config: dict) -> None:
    kind = getattr(interrupt, "value", {}).get("kind") if interrupt else None

    if kind == "await_resume_feedback":
        bullets = interrupt.value.get("bullets", [])
        bullet_display = interrupt.value.get("bullet", "")
        
        st.markdown("### Your Resume Bullets")
        
        # Handle both list and string formats
        if isinstance(bullets, list) and len(bullets) > 0:
            for i, bullet in enumerate(bullets, 1):
                st.success(f"**{i}.** {bullet}")
        elif isinstance(bullet_display, list):
            for i, bullet in enumerate(bullet_display, 1):
                st.success(f"**{i}.** {bullet}")
        elif bullet_display:
            st.success(bullet_display)
        
        feedback = st.text_input(
            "Want to change anything? (e.g., 'Make it shorter', 'Give me 4 bullets', 'Focus on performance')", 
            key="resume_feedback"
        )
        
        col1, col2 = st.columns(2)
        with col1:
            if st.button("Looks good, proceed", type="primary", use_container_width=True):
                _resume(config, "approved")
        with col2:
            if st.button("Revise bullets", use_container_width=True):
                if feedback.strip():
                    _resume(config, feedback.strip())
                else:
                    st.warning("Please enter feedback to revise.")
    elif kind == "await_answer":
        answer = st.text_area(
            "Your answer",
            key=f"answer_{interrupt.value.get('question_id', '0')}",
        )
        if st.button("Submit answer"):
            if answer.strip():
                _resume(config, answer.strip())
            else:
                st.warning("Enter an answer before submitting.")

    elif kind == "confirm_pitch":
        st.info(interrupt.value.get("message", "Ready to proceed?"))
        
        feedback = st.text_input(
            "Adjust the plan? (e.g., 'Just ask me 3 questions', 'Make it 15')", 
            key="pitch_feedback"
        )
        
        col1, col2 = st.columns(2)
        with col1:
            if st.button("Let's go!", type="primary", use_container_width=True):
                _resume(config, "approved")
        with col2:
            if st.button("Update plan", use_container_width=True):
                if feedback.strip():
                    _resume(config, feedback.strip())
                else:
                    st.warning("Please enter an adjustment to update the plan.")

    elif kind == "await_next":
        asked = interrupt.value.get("questions_asked", 0)
        n = interrupt.value.get("n_questions")
        
        # Determine if minimum questions have been met
        min_met = n is not None and asked >= n
        
        if min_met:
            # After minimum questions, show choice to continue or end
            st.info(interrupt.value.get("message", "Ready for the next question?"))
            col1, col2 = st.columns(2)
            with col1:
                if st.button("Generate more questions", type="primary", use_container_width=True):
                    _resume(config, "continue")
            with col2:
                if st.button("Wrap up interview", use_container_width=True):
                    _resume(config, "end")
        else:
            # Before minimum met, only allow continuing
            remaining = n - asked if n else 0
            st.info(f"Question {asked} of {n} complete. {remaining} remaining.")
            if st.button("Ready for next question", type="primary", use_container_width=True):
                _resume(config, "continue")

    else:
        st.warning(f"Unhandled interrupt kind: {kind!r}")

def _resume(config: dict, resume_value) -> None:
    try:
        run_or_resume(config, resume_value=resume_value)
    except GraphRunError as e:
        st.error(str(e))
        return
    st.rerun()