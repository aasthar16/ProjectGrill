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
        st.info("Here is a draft resume bullet based on your repo's strongest technical decision:")
        st.success(interrupt.value.get("bullet", ""))
        
        feedback = st.text_input(
            "Want to change anything? (e.g., 'Make it shorter', 'Focus on latency')", 
            key="resume_feedback"
        )
        
        col1, col2 = st.columns(2)
        with col1:
            if st.button("Looks good, proceed", type="primary", use_container_width=True):
                _resume(config, "approved")
        with col2:
            if st.button("Revise bullet", use_container_width=True):
                if feedback.strip():
                    _resume(config, feedback.strip())
                else:
                    st.warning("Please enter feedback to revise.")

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

    elif kind == "await_answer":
        # st.markdown(f"**Question:** {interrupt.value.get('question', '')}")
        answer = st.text_area(
            "Your answer",
            key=f"answer_{interrupt.value.get('question_id', '0')}",
        )
        if st.button("Submit answer"):
            if answer.strip():
                _resume(config, answer.strip())
            else:
                st.warning("Enter an answer before submitting.")

    elif kind == "await_next":
        st.info(interrupt.value.get("message", "Ready for the next question?"))
        asked = interrupt.value.get("questions_asked", 0)
        n = interrupt.value.get("n_questions")
        col1, col2 = st.columns(2)
        with col1:
            label = "Next question" if (n is None or asked < n) else "Generate more questions"
            if st.button(label, use_container_width=True):
                _resume(config, "continue")
        with col2:
            if st.button("Wrap up interview", use_container_width=True):
                _resume(config, "end")

    else:
        st.warning(f"Unhandled interrupt kind: {kind!r}")

def _resume(config: dict, resume_value) -> None:
    try:
        run_or_resume(config, resume_value=resume_value)
    except GraphRunError as e:
        st.error(str(e))
        return
    st.rerun()