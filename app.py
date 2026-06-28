"""
ProjectGrill — Streamlit entrypoint.

Refactored for:
 - Branding moved to sidebar for clean main-area focus.
 - "Let's begin" hook for empty states.
 - Dynamic repo name in sidebar title.
 - User name collection instead of email display.
"""
import re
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
from ui.graph_runner import run_or_resume, get_graph_state_values, get_current_interrupt
from ui.interrupt_router import render_interrupt
from ui.components import render_transcript

st.set_page_config(page_title="ProjectGrill", layout="wide")

# --- Boot: identity gate + warm the graph/db connections ---
user_id = ensure_user_id()
warm_graph()

# --- Initialize user name in session state ---
if "user_name" not in st.session_state:
    st.session_state.user_name = None

# --- Helper to extract repo name from URL ---
def _extract_repo_name(url: str) -> str:
    """Extract 'owner/repo' from a GitHub URL."""
    if not url:
        return ""
    match = re.search(r'github\.com/([^/]+/[^/]+?)(?:\.git)?(?:/.*)?$', url)
    if match:
        return match.group(1)
    return ""

# --- Resolve active thread ---
thread_id = ensure_active_thread(user_id)
config = get_thread_config(thread_id)

# --- Get current state and check for interrupts ---
state_values = get_graph_state_values(config)
current_interrupt = get_current_interrupt(config)

# --- Determine repo name for sidebar title ---
repo_name = ""
if state_values:
    repo_name = state_values.get("repo_name", "")
if not repo_name and "pending_repo_url" in st.session_state:
    repo_name = _extract_repo_name(st.session_state.pending_repo_url)

# --- Sidebar: Branding + History ---
with st.sidebar:
    # Dynamic title based on repo name
    st.title(repo_name or "ProjectGrill")
    
    # Show user's name if collected, otherwise email
    display_name = st.session_state.get("user_name") or user_id
    st.markdown(f"**Welcome,** {display_name}")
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

# --- Name Collection Modal (only on fresh start, no state yet) ---
if st.session_state.user_name is None and state_values is None:
    st.title("👋 Welcome to ProjectGrill")
    st.caption("Your AI-powered technical interview simulator for resume enhancement.")
    
    with st.form("name_form"):
        name = st.text_input(
            "Username : ",
            placeholder="Enter your name",
        )
        submitted = st.form_submit_button("Get Started", type="primary")
        if submitted and name.strip():
            st.session_state.user_name = name.strip()
            st.rerun()
    st.stop()

# --- UI Hook: Only show when fresh start ---
if state_values is None:
    st.subheader("Let's begin with your project preparation.")
    st.caption("Paste your GitHub repository URL and resume to get started with an architectural analysis.")
    
    
    with st.form("repo_input_form"):
        repo_url = st.text_input(
            "GitHub repo URL",
            placeholder="https://github.com/you/your-repo",
        )
        resume_text = st.text_area(
            "Resume text (optional)",
            placeholder="Paste resume content for extra context...",
        )

        role_options = [
            "Junior Developer",
            "Mid-Level Engineer", 
            "Senior Engineer",
            "Staff Engineer",
            "Principal Engineer",
            "Engineering Manager",
            "ML Engineer",
            "Data Engineer",
            "DevOps Engineer",
            "Other (specify)"
        ]

        selected_role = st.selectbox("Target role for this interview", role_options)

        if selected_role == "Other (specify)":
            custom_role = st.text_input("Enter the role", placeholder="e.g., Solutions Architect")
            role = custom_role.strip() if custom_role.strip() else "Senior Engineer"
        else:
            role = selected_role
        
        
        
        submitted = st.form_submit_button("Analyze repo")
    
    if submitted and repo_url.strip():
        # Store repo URL for sidebar title during analysis
        st.session_state.pending_repo_url = repo_url.strip()
        with st.spinner("Analyzing your repository..."):
            run_or_resume(
                config,
                initial_input={
                    "repo_url": repo_url.strip(),
                    "resume_text": resume_text.strip() or None,
                    "role": role,
                },
            )
        # Clear pending URL after successful run
        st.session_state.pop("pending_repo_url", None)
        st.rerun()
    st.stop()

# --- Always render the transcript so user can see history ---
if state_values:
    render_transcript(state_values)

# --- Handle the current interrupt if graph is paused ---
if current_interrupt:
    # Graph is waiting for user input - show the appropriate widget
    render_interrupt(current_interrupt, config)
else:
    # No interrupt = graph ran to completion
    if state_values:
        st.success("Interview complete. Start a new chat from the sidebar for another repo.")