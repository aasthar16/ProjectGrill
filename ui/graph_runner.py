"""
ui/graph_runner.py

The single chokepoint for talking to the compiled LangGraph: every
graph.invoke() / Command(resume=...) / graph.get_state() call in the whole
app goes through this module. app.py and ui/session.py never import
langgraph.types directly -- that boundary is deliberate (see Phase 1
design notes) so the rest of the UI layer stays ignorant of LangGraph's
invoke/resume contract and just deals in plain dicts and interrupt
payloads.

Why this needs care in a Streamlit context specifically: every user
interaction (button click, text submit) triggers a FULL top-to-bottom
script rerun. That means run_or_resume() can be called multiple times in
situations that aren't "the user did something new" -- e.g. a transient
Streamlit widget re-render, a race between two browser tabs on the same
thread_id, or simply re-running this module's import. None of those
should silently re-submit a stale answer or duplicate a node's side
effects (LLM calls cost money). The defenses here:

  1. run_or_resume() should only ever be called from an explicit
     button/form submit handler in app.py / interrupt_router.py -- never
     at module import time or unconditionally. That discipline lives in
     the calling code, but this module makes it cheap to do right: every
     call is synchronous, returns, and the caller is expected to
     st.rerun() immediately after, rather than holding results across
     reruns in ad-hoc session_state.
  2. get_current_interrupt() always reads fresh from the checkpointer
     (graph.get_state()) rather than trusting anything cached in
     st.session_state, so the UI never renders a stale "waiting on X"
     prompt after the graph has actually moved past it.
  3. All graph.invoke() calls are wrapped so a failure (LLM error, GitHub
     API error that somehow escaped a node's own try/except, DB hiccup)
     surfaces as a GraphRunError with a message safe to show the user,
     rather than an unhandled exception taking down the whole Streamlit
     page.
"""
import logging

from langgraph.types import Command

from graph.builder import get_compiled_graph

logger = logging.getLogger("projectgrill.graph_runner")


class GraphRunError(Exception):
    """Raised when graph.invoke()/resume fails in a way the UI should
    surface to the user as a readable message, rather than crashing the
    Streamlit script."""
    pass


def get_state_snapshot(config: dict):
    """
    Returns the raw LangGraph StateSnapshot for this thread (or None if the
    thread has never been invoked -- brand new chat, nothing in Postgres
    yet). Exposed separately from get_graph_state_values() because some
    callers (e.g. a future "delete this thread" admin action) may want the
    snapshot itself, not just its .values.
    """
    graph = get_compiled_graph()
    try:
        snapshot = graph.get_state(config)
    except Exception as e:
        logger.exception("graph.get_state failed for config=%s", config)
        raise GraphRunError(
            "Couldn't load this interview's saved progress. "
            "This is usually transient -- try refreshing."
        ) from e

    if not snapshot or not snapshot.values:
        return None
    return snapshot


def get_graph_state_values(config: dict) -> dict | None:
    """
    Returns the current state values for this thread as a plain dict, or
    None if the thread has never been invoked. The returned dict also
    carries a synthetic "__pending_interrupt__" key -- the first pending
    Interrupt object if the graph is currently paused, else None -- so
    app.py can render the transcript AND decide what to do next from one
    call, without a second round-trip to the checkpointer.
    """
    snapshot = get_state_snapshot(config)
    if snapshot is None:
        return None

    values = dict(snapshot.values)
    values["__pending_interrupt__"] = snapshot.interrupts[0] if snapshot.interrupts else None
    return values


def get_current_interrupt(config: dict):
    """
    Convenience accessor used by app.py's render loop: just the pending
    Interrupt object (or None), without needing the full state dict.
    Always reads fresh from the checkpointer -- see module docstring,
    defense #2.
    """
    snapshot = get_state_snapshot(config)
    if snapshot is None or not snapshot.interrupts:
        return None
    return snapshot.interrupts[0]


def run_or_resume(config: dict, initial_input: dict | None = None, resume_value=None) -> dict:
    """
    Either starts a brand new thread (pass initial_input, a dict matching
    GraphState's required fields) or resumes a paused one (pass
    resume_value, whatever the waiting interrupt() call expects back).
    Exactly one of the two should be provided -- passing both or neither is
    a caller bug, and we fail loudly rather than guess which was intended.

    Returns the raw dict graph.invoke() produces (LangGraph returns plain
    dicts from invoke() regardless of whether state is typed as Pydantic
    or TypedDict). Callers generally don't need this return value directly
    -- they should st.rerun() and let get_graph_state_values() read the
    freshly-committed state from the checkpointer on the next pass, which
    is the only way to see the __pending_interrupt__ the run just stopped
    at. The return value exists mainly for callers that want to fail fast
    on a synchronous error rather than discover it on rerun.
    """
    if (initial_input is None) == (resume_value is None):
        raise GraphRunError(
            "run_or_resume requires exactly one of initial_input or resume_value."
        )

    graph = get_compiled_graph()

    try:
        if resume_value is not None:
            result = graph.invoke(Command(resume=resume_value), config)
        else:
            result = graph.invoke(initial_input, config)
    except Exception as e:
        logger.exception(
            "graph.invoke failed for config=%s (resuming=%s)",
            config, resume_value is not None,
        )
        raise GraphRunError(
            "Something went wrong while processing that step. "
            "Your progress up to this point is saved -- try again."
        ) from e

    return result


def is_thread_complete(config: dict) -> bool:
    """
    True if the thread has run to completion (reached END with no pending
    interrupt) and has at least started. False for both 'never started'
    and 'currently paused mid-interview' -- callers needing to distinguish
    those should use get_graph_state_values() directly.
    """
    snapshot = get_state_snapshot(config)
    if snapshot is None:
        return False
    return not snapshot.interrupts and not snapshot.next


