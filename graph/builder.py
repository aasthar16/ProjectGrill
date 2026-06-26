"""
Builds and compiles the ProjectGrill StateGraph with PostgresSaver as the
checkpointer, backed by an externally configured Postgres instance (Supabase,
Neon, RDS, etc. — anything reachable from the container).

Key design decision: PostgresSaver.from_conn_string(...) is a sync context
manager. Opening/closing it on every Streamlit rerun would be wasteful and
fragile (rerun happens on every keystroke-adjacent interaction). Instead we
open ONE long-lived connection via st.cache_resource, which Streamlit
guarantees is created once per process and shared across all sessions/reruns
— this is the same pattern Streamlit recommends for DB connection pooling.

We use the psycopg ConnectionPool form (not the plain context-manager form)
so concurrent users in the same deployed process don't block on a single
connection.
"""
import streamlit as st
from psycopg.rows import dict_row
from psycopg_pool import ConnectionPool
from langgraph.graph import StateGraph, START, END
from langgraph.checkpoint.postgres import PostgresSaver

from config.settings import get_db_uri
from graph.state import GraphState
from graph.chat_sessions import ensure_schema as ensure_chat_sessions_schema
from graph.nodes.ingestion import ingest_input
from graph.nodes.crag import (
    retrieve_code_context,
    grade_relevance,
    relevance_decision,
)
from graph.nodes.analysis import (
    analyze_codebase,
    generate_resume_bullet,
    render_immediate_value,
    await_resume_feedback,       # NEW
    resume_feedback_decision,
    
)
from graph.nodes.pitch import compute_pitch, await_pitch_confirmation
from graph.nodes.interview import (
    generate_question,
    self_critique_question,
    question_revision_decision,
    await_user_answer,
)
from graph.nodes.evaluation import (
    evaluate_answer,
    self_critique_evaluation,
    evaluation_revision_decision,
    render_evaluation,
    await_next_signal,
    loop_decision,
)


# autocommit=True is required by PostgresSaver's .setup() to persist DDL.
# row_factory=dict_row is required by PostgresSaver's read path — without it,
# checkpoint reads fail with "TypeError: tuple indices must be integers or
# slices, not str" (PostgresSaver expects dict-like rows, not plain tuples).
# prepare_threshold=0 avoids a known footgun with pooled providers that sit
# behind pgbouncer in transaction-pooling mode (Supabase, etc.), where
# server-side prepared statements don't survive across pooled connections.
_CONNECTION_KWARGS = {
    "autocommit": True,
    "prepare_threshold": 0,
    "row_factory": dict_row,
}



@st.cache_resource(show_spinner=False)
def get_connection_pool() -> ConnectionPool:
    """
    One pool per Streamlit process, shared by every user session. This is
    the resource st.cache_resource exists for: expensive, stateful,
    thread-safe-by-design objects (DB connections, ML models, etc.).
    """
    pool = ConnectionPool(
        conninfo=get_db_uri(),
        min_size=1,
        max_size=10,
        kwargs=_CONNECTION_KWARGS,
        open=True,
    )
    return pool


@st.cache_resource(show_spinner=False)
def get_checkpointer() -> PostgresSaver:
    """
    Wraps the pool in a PostgresSaver and runs .setup() exactly once per
    process (cache_resource guarantees this function body runs once).
    .setup() runs CREATE TABLE IF NOT EXISTS-style migrations, so it's safe
    to call repeatedly — but for a production deployment with restricted DB
    permissions or multiple replicas racing on cold start, the more robust
    pattern is to run .setup() once as a standalone migration script (e.g.
    in CI/CD) and have the app connect to an already-provisioned schema.
    Calling it here is the pragmatic MVP choice for Streamlit Community
    Cloud, where there's no separate deploy step to hook into.
    """
    pool = get_connection_pool()
    checkpointer = PostgresSaver(pool)
    checkpointer.setup()
    return checkpointer


@st.cache_resource(show_spinner=False)
def get_chat_sessions_ready() -> bool:
    """
    Ensures the app-owned chat_sessions index table exists. Runs once per
    process, same pattern as get_checkpointer(). Returns True so callers
    can do `_ = get_chat_sessions_ready()` for a readable dependency.
    """
    pool = get_connection_pool()
    with pool.connection() as conn:
        ensure_chat_sessions_schema(conn)
    return True


def build_graph():
    """
    Wires the full StateGraph. Compiled once (via the cached checkpointer)
    and reused for every invoke()/resume() call across all users — per-user
    isolation comes entirely from passing a distinct thread_id in `config`,
    not from building separate graph instances.
    """
    builder = StateGraph(GraphState)

    # --- Step 1: Ingestion + CRAG + immediate value ---
    builder.add_node("ingest_input", ingest_input)
    builder.add_node("retrieve_code_context", retrieve_code_context)
    builder.add_node("grade_relevance", grade_relevance)
    builder.add_node("analyze_codebase", analyze_codebase)
    builder.add_node("generate_resume_bullet", generate_resume_bullet)
    builder.add_node("await_resume_feedback", await_resume_feedback)  # NEW Node
    builder.add_node("render_immediate_value", render_immediate_value)
    
    # --- Step 2: Dynamic pitch ---
    builder.add_node("compute_pitch", compute_pitch)
    builder.add_node("await_pitch_confirmation", await_pitch_confirmation)

    # --- Step 3: Interview loop ---
    builder.add_node("generate_question", generate_question)
    builder.add_node("self_critique_question", self_critique_question)
    builder.add_node("await_user_answer", await_user_answer)
    builder.add_node("evaluate_answer", evaluate_answer)
    builder.add_node("self_critique_evaluation", self_critique_evaluation)
    builder.add_node("render_evaluation", render_evaluation)
    builder.add_node("await_next_signal", await_next_signal)

    
   
    # NEW Conditional Edge: Loop back to rewrite, or proceed forward
   
    
    # --- Edges: ingestion -> CRAG loop ---
    builder.add_edge(START, "ingest_input")
    builder.add_edge("ingest_input", "retrieve_code_context")
    builder.add_edge("retrieve_code_context", "grade_relevance")
    builder.add_conditional_edges(
        "grade_relevance",
        relevance_decision,
        {
            "weak": "retrieve_code_context",   # CRAG fallback retry (capped inside the node)
            "strong": "analyze_codebase",
        },
    )

    # --- Edges: analysis -> immediate value (Step 1 ends here, no interrupt) ---
    builder.add_edge("analyze_codebase", "generate_resume_bullet")
    builder.add_edge("generate_resume_bullet", "await_resume_feedback")
    builder.add_edge("render_immediate_value", "compute_pitch")

    # --- Edges: pitch -> interrupt #1 ---
    builder.add_edge("compute_pitch", "await_pitch_confirmation")
    builder.add_edge("await_pitch_confirmation", "generate_question")

    # --- Edges: question generation + Self-RAG critique loop ---
    builder.add_edge("generate_question", "self_critique_question")
    builder.add_conditional_edges(
        "await_resume_feedback",
        resume_feedback_decision,
        {
            "revise": "generate_resume_bullet",
            "approved": "render_immediate_value",
        },
    )
    builder.add_edge("render_immediate_value", "compute_pitch")

    builder.add_conditional_edges(
        "self_critique_question",
        question_revision_decision,
        {
            "revise": "generate_question",     # capped inside the node
            "approved": "await_user_answer",   # interrupt #2
        },
    )

    # --- Edges: answer -> evaluation + Self-RAG critique loop ---
    builder.add_edge("await_user_answer", "evaluate_answer")
    builder.add_edge("evaluate_answer", "self_critique_evaluation")
    builder.add_conditional_edges(
        "self_critique_evaluation",
        evaluation_revision_decision,
        {
            "revise": "evaluate_answer",       # capped inside the node
            "approved": "render_evaluation",
        },
    )

    # --- Edges: render -> interrupt #3 -> loop or end ---
    builder.add_edge("render_evaluation", "await_next_signal")
    builder.add_conditional_edges(
        "await_next_signal",
        loop_decision,
        {
            "continue": "generate_question",
            "end": END,
        },
    )

    return builder.compile(checkpointer=get_checkpointer())


@st.cache_resource(show_spinner=False)
def get_compiled_graph():
    """Single compiled graph object, shared process-wide. Cheap to call repeatedly
    thanks to cache_resource — this is what ui/graph_runner.py imports.
    Also guarantees the chat_sessions index table exists, so app.py only
    needs to call this one function to fully initialize storage."""
    _ = get_chat_sessions_ready()
    return build_graph()
