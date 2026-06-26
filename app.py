"""
ProjectGrill — Streamlit entrypoint.

Refactored for:
 - Branding moved to sidebar for clean main-area focus.
 - "Let's begin" hook for empty states.
"""
import streamlit as st

from ui.session import (
    ensure_user_id,
    ensure_active_thread,
    get_thread_config,
    start_new_chat,
    switch_to_thread,
    get_user_sessions,
    warm_graph,
)
from ui.graph_runner import run_or_resume, get_graph_state_values
from ui.interrupt_router import render_interrupt
from ui.components import render_transcript

st.set_page_config(page_title="ProjectGrill", layout="wide")

# --- Boot: identity gate + warm the graph/db connections ---
user_id = ensure_user_id()
warm_graph()

# --- Sidebar: Branding + History ---
with st.sidebar:
    st.title("ProjectGrill")  # Branding moved here
    st.markdown(f"**Welcome,** {user_id}")
    st.divider()

    if st.button("＋ New chat", use_container_width=True, type="primary"):
        start_new_chat(user_id)

    st.divider()
    st.caption("Past interviews")

    sessions = get_user_sessions(user_id)
    active_thread_id = st.session_state.get("thread_id")

    if not sessions:
        st.caption("No previous sessions yet.")
    else:
        for s in sessions:
            label = s.get("title") or "Untitled interview"
            is_active = str(s["thread_id"]) == str(active_thread_id)
            button_type = "primary" if is_active else "secondary"
            if st.button(
                label,
                key=f"session_{s['thread_id']}",
                use_container_width=True,
                type=button_type,
            ):
                if not is_active:
                    switch_to_thread(str(s["thread_id"]))

# --- Resolve active thread ---
thread_id = ensure_active_thread(user_id)
config = get_thread_config(thread_id)

# --- Render active transcript ---
state_values = get_graph_state_values(config)

# --- UI Hook: Only show when fresh start ---
if state_values is None:
    st.subheader("Let's begin with your project prep.")
    st.caption("Paste your GitHub repository URL and resume to get started with an architectural analysis.")
    
    with st.form("repo_input_form"):
        repo_url = st.text_input("GitHub repo URL", placeholder="https://github.com/you/your-repo")
        resume_text = st.text_area("Resume text (optional)", placeholder="Paste resume content for extra context...")
        submitted = st.form_submit_button("Analyze repo")
    
    if submitted and repo_url.strip():
        with st.spinner("Analyzing your repository..."):
            run_or_resume(
                config,
                initial_input={"repo_url": repo_url.strip(), "resume_text": resume_text.strip() or None},
            )
        st.rerun()
    st.stop()

# --- Otherwise, render the interview flow ---
render_transcript(state_values)

pending_interrupt = state_values.get("__pending_interrupt__")
if pending_interrupt:
    render_interrupt(pending_interrupt, config)
else:
    if state_values: 
        st.success("Interview complete. Start a new chat from the sidebar for another repo.")