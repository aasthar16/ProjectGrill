"""
Handles two concerns that are easy to tangle together but should stay separate:

1. WHO is using the app (user_id) — a lightweight username gate for the MVP.
   Not real auth. Swap this module's `_prompt_for_user_id` for an OAuth/SSO
   flow later without touching anything downstream, since everything else
   only depends on `st.session_state["user_id"]` being a stable string.

2. WHICH thread is active (thread_id) — synced to a `?thread=` query param
   so that clicking a sidebar item is a real navigation (shareable URL,
   survives a manual page refresh) rather than being lost the moment
   Streamlit reruns for an unrelated reason.

Nothing in here touches the LangGraph checkpointer directly — it only reads/
writes the chat_sessions index table via graph.chat_sessions.
"""
import streamlit as st

from graph.builder import get_connection_pool, get_compiled_graph
from graph.chat_sessions import create_session, list_sessions, touch_session


def _prompt_for_user_id() -> None:
    """
    MVP identity gate: ask for a username/email once, persist it in
    st.session_state for the rest of the browser session. This is NOT
    authentication — anyone can type any name. It exists purely to give
    each visitor a stable user_id to scope their chat_sessions rows by.

    Swap point for real auth: replace this whole function body with
    e.g. st.experimental_user (Streamlit's built-in OIDC) or a custom
    OAuth flow, and keep setting st.session_state["user_id"] at the end.
    """
    st.title("Welcome to ProjectGrill")
    st.markdown(
        "Turn your GitHub repo into your toughest interviewer and best resume writer."
    )
    with st.form("identity_form", clear_on_submit=False):
        email = st.text_input(
            "Enter your email or username to continue",
            placeholder="you@example.com",
        )
        submitted = st.form_submit_button("Continue")
    if submitted:
        cleaned = email.strip().lower()
        if not cleaned:
            st.error("Please enter a username or email.")
            return
        st.session_state["user_id"] = cleaned
        st.rerun()
    st.stop()  # halts this rerun here; nothing below executes until user_id is set


def ensure_user_id() -> str:
    """
    Call this first, at the very top of app.py. Blocks (via st.stop) until
    a user_id exists in session_state. Returns the user_id once available.
    """
    if "user_id" not in st.session_state:
        _prompt_for_user_id()
    return st.session_state["user_id"]


def _get_thread_from_query_params() -> str | None:
    """Reads ?thread=<uuid> from the URL, if present."""
    params = st.query_params
    return params.get("thread")


def _set_thread_query_param(thread_id: str) -> None:
    st.query_params["thread"] = thread_id


def start_new_chat(user_id: str) -> str:
    """
    Creates a fresh chat_sessions row + thread_id, makes it the active
    thread, and reruns so the rest of the app picks it up. This is what
    the sidebar's "New chat" button calls.
    """
    pool = get_connection_pool()
    with pool.connection() as conn:
        thread_id = create_session(conn, user_id=user_id, title="New interview")
    st.session_state["thread_id"] = thread_id
    _set_thread_query_param(thread_id)
    st.rerun()


def switch_to_thread(thread_id: str) -> None:
    """Called when the user clicks an existing chat in the sidebar."""
    st.session_state["thread_id"] = thread_id
    _set_thread_query_param(thread_id)
    st.rerun()


def ensure_active_thread(user_id: str) -> str:
    """
    Resolves the active thread_id for this rerun, in priority order:
      1. Already resolved this session (st.session_state) -> use it.
      2. Present in the URL (?thread=...) -> adopt it (handles page refresh
         and shared/bookmarked links to a specific interview).
      3. Neither -> this user has no active chat yet. If they have prior
         sessions, default to the most recent one; otherwise create a new
         one. Either way, this never leaves the user stuck on a blank state.
    """
    if "thread_id" in st.session_state:
        return st.session_state["thread_id"]

    from_url = _get_thread_from_query_params()
    if from_url:
        st.session_state["thread_id"] = from_url
        return from_url

    pool = get_connection_pool()
    with pool.connection() as conn:
        sessions = list_sessions(conn, user_id=user_id, limit=1)
        if sessions:
            thread_id = sessions[0]["thread_id"]
        else:
            thread_id = create_session(conn, user_id=user_id, title="New interview")

    st.session_state["thread_id"] = str(thread_id)
    _set_thread_query_param(str(thread_id))
    return str(thread_id)


def get_thread_config(thread_id: str) -> dict:
    """The `config` dict every graph.invoke()/graph.get_state() call needs."""
    return {"configurable": {"thread_id": thread_id}}


def touch_active_thread(thread_id: str, title: str | None = None, repo_url: str | None = None) -> None:
    """
    Call after meaningful activity on a thread (e.g. ingestion completes and
    we now know a real title, or a question/answer cycle finishes) so the
    sidebar re-sorts to show it near the top.
    """
    pool = get_connection_pool()
    with pool.connection() as conn:
        touch_session(conn, thread_id=thread_id, title=title, repo_url=repo_url)


def get_user_sessions(user_id: str) -> list[dict]:
    """What the sidebar iterates over to render the chat history list."""
    pool = get_connection_pool()
    with pool.connection() as conn:
        return list_sessions(conn, user_id=user_id)


def warm_graph() -> None:
    """
    Call once near the top of app.py so the compiled graph + checkpointer +
    chat_sessions table are all initialized before any UI tries to use them.
    Cheap on every rerun after the first thanks to st.cache_resource.
    """
    get_compiled_graph()
