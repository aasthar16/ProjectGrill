"""
config/langsmith_setup.py

Wires up LangSmith tracing by setting the environment variables LangChain
and LangGraph read automatically -- there's no explicit "tracer" object to
construct or pass around; once these env vars are set, every ChatAnthropic
call and every graph node execution gets traced without further code
changes anywhere else in the app.

Sets BOTH the current (LANGSMITH_*) and legacy (LANGCHAIN_*) variable
names. As of this writing LANGSMITH_TRACING / LANGSMITH_API_KEY /
LANGSMITH_PROJECT are the documented current names, with LANGCHAIN_*
versions kept as aliases for backward compatibility across
langchain/langgraph versions -- setting both costs nothing and avoids a
silent no-trace failure if the installed package version only recognizes
one pair.

Tracing is OPTIONAL: if no LangSmith config is present in secrets, this
module is a no-op and the app runs completely normally without tracing.
"""
import os

from config.settings import get_langsmith_config


def setup_langsmith() -> bool:
    """
    Call once near app startup (see ui/session.py: warm_graph()). Returns
    True if tracing was actually enabled, False if skipped because no
    LangSmith config was found -- callers can use this to log/display
    whether tracing is active, but should never treat False as an error.
    """
    config = get_langsmith_config()
    if not config:
        return False

    api_key = config["api_key"]
    project = config["project"]

    # Current names
    os.environ["LANGSMITH_TRACING"] = "true"
    os.environ["LANGSMITH_API_KEY"] = api_key
    os.environ["LANGSMITH_PROJECT"] = project

    # Legacy aliases, kept for compatibility with older langchain/langgraph
    # versions that only check LANGCHAIN_TRACING_V2 / LANGCHAIN_API_KEY /
    # LANGCHAIN_PROJECT.
    os.environ["LANGCHAIN_TRACING_V2"] = "true"
    os.environ["LANGCHAIN_API_KEY"] = api_key
    os.environ["LANGCHAIN_PROJECT"] = project

    return True
