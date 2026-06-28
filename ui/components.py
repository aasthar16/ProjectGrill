# ui/components.py
from dataclasses import Field

import streamlit as st
from ui.graph_runner import run_or_resume
from pydantic import BaseModel, Field

def render_immediate_value(loopholes, resume_bullets):
    st.subheader("Architectural Analysis Complete")
    
    st.markdown("### Optimized Resume Bullets")
    if isinstance(resume_bullets, list):
        for i, bullet in enumerate(resume_bullets, 1):
            st.markdown(f'<div class="resume-bullet">{i}. {bullet}</div>', unsafe_allow_html=True)
    else:
        st.markdown(f'<div class="resume-bullet">{resume_bullets}</div>', unsafe_allow_html=True)
    
    st.markdown("### Identified System Loopholes")
    for flaw in loopholes:
        st.write(f"- {flaw}")
    st.divider()

    
def render_pitch_confirmation(n_questions: int):
    st.info(f"Based on the complexity of your repository, I have prepared **{n_questions}** technical questions for this interview.")
    if st.button("Start the Interview"):
        run_or_resume(user_input=True)
        st.rerun()

def render_question(question: str):
    st.markdown(f'<div class="interviewer-msg"><b>Principal Engineer:</b><br><br>{question}</div>', unsafe_allow_html=True)
    
    with st.form(key="answer_form", clear_on_submit=True):
        user_answer = st.text_area("Your Response", height=150)
        submitted = st.form_submit_button("Submit Answer")
        
        if submitted and user_answer.strip():
            run_or_resume(user_input=user_answer.strip())
            st.rerun()

class ResumeBullet(BaseModel):
    bullet: str = Field(description="One polished, metric-driven resume bullet, ready to paste into a resume.")

def render_evaluation_and_next(evaluation_dict: dict, expected_answer: str,state_values: dict | None, is_final: bool = False):
    
    st.markdown("### Feedback & Breakdown")
    # ... (keep your existing evaluation render logic) ...
    st.markdown(f"""
    <div class="evaluation-card">
        <b>Technical Depth:</b> {evaluation_dict.get('eval_technical_depth', 'N/A')}<br><br>
        <b>Clarity:</b> {evaluation_dict.get('eval_clarity_delivery', 'N/A')}<br><br>
        <b>Vulnerability Analysis:</b> {evaluation_dict.get('eval_vulnerability_analysis', 'N/A')}
    </div>
    """, unsafe_allow_html=True)
    role = state_values.get("role", "Senior Engineer")if state_values else "Senior Engineer"
    st.markdown(f"### 🎯 Expected {role} Answer")
    st.success(expected_answer)
    if st.button("Next Question" if not is_final else "Wrap Up", type="primary"):
        run_or_resume(user_input=True)
        st.rerun()

def render_transcript(state_values: dict | None):
    """Renders the historical transcript using native Streamlit components."""
    if not state_values:
        return

    loopholes = state_values.get("loopholes", [])
    resume_bullet = state_values.get("resume_bullet", "")

    # 1. Distinct Section: Resume Enhancement
    if resume_bullet:
        st.markdown("### 📄 Resume Enhancement")
        st.info(resume_bullet, icon="✨")

    # 2. Distinct Section: Architecture Improvements
    if loopholes:
        st.markdown("### 🛠️ Architecture Improvements Identified")
        for flaw in loopholes:
            files_text = ', '.join(flaw.file_refs) if flaw.file_refs else 'N/A'
            if flaw.severity == "major":
                st.error(f"**MAJOR:** {flaw.summary}\n\n*Files: {files_text}*", icon="🚨")
            elif flaw.severity == "moderate":
                st.warning(f"**MODERATE:** {flaw.summary}\n\n*Files: {files_text}*", icon="⚠️")
            else:
                st.success(f"**MINOR:** {flaw.summary}\n\n*Files: {files_text}*", icon="💡")

    # 3. Extract and Render Q&A History
    questions = state_values.get("questions", [])
    
    if questions:
        st.divider()
        st.markdown("### 💬 Interview Transcript")

        for q_record in questions:
            # Render the Principal Engineer's Question natively
            with st.chat_message("assistant"):
                st.markdown(f"**Principal Engineer:**\n\n{q_record.question_text}")
            
            # Render the User's Answer natively
            if q_record.user_answer:
                with st.chat_message("user"):
                    st.markdown(f"**You:**\n\n{q_record.user_answer}")
            
            # Render the Feedback & Expected Answer in a clean expander
            if q_record.eval_technical_depth:
                with st.expander("📝 Feedback & Breakdown", expanded=True):
                    st.markdown(f"**Technical Depth:** {q_record.eval_technical_depth}")
                    st.markdown(f"**Clarity:** {q_record.eval_clarity_delivery}")
                    st.markdown(f"**Vulnerability Analysis:** {q_record.eval_vulnerability_analysis}")
                    
                    st.divider()
                    
                    # st.markdown("### 🎯 Expected Senior-Level Answer")
                    role = state_values.get("role", "Senior Engineer")if state_values else "Senior Engineer"
                    st.markdown(f"### 🎯 Expected {role} Answer")
                    st.success(q_record.expected_answer or 'N/A')