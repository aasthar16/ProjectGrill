"""
Centralized configuration. Nothing here touches LangGraph or node logic
directly -- just constants and env/secrets loading, so every node and UI
module shares one source of truth instead of reading st.secrets ad hoc.

IMPORTANT secrets.toml layout note (see .streamlit/secrets.toml.example):
Streamlit auto-populates ROOT-LEVEL secrets.toml keys into os.environ, but
NOT keys nested under a [section] table. langchain-anthropic's
ChatAnthropic() reads its API key from os.environ["ANTHROPIC_API_KEY"]
automatically -- it never calls st.secrets. That means ANTHROPIC_API_KEY
MUST be a root-level key in secrets.toml, not nested under e.g.
[anthropic]. Postgres/LangSmith config, by contrast, are read explicitly
via st.secrets in this file, so nesting those under [postgres] / 
[langsmith] sections is fine (and clearer) -- they don't rely on the
auto-env-var behavior.
"""
import os

import streamlit as st

# --- Interview sizing ---
MIN_QUESTIONS = 5
MAX_QUESTIONS = 30

# --- Loop guards (CRAG / Self-RAG) ---
MAX_CRAG_RETRIES = 2
MAX_SELF_CRITIQUE_REVISIONS = 2

# --- Models ---
INTERVIEWER_MODEL = "claude-sonnet-4-6"
GRADER_MODEL = "claude-sonnet-4-6"  # cheaper/faster model is fine for CRAG grading + Self-RAG critique


def ensure_anthropic_api_key() -> None:
    """
    Defensive check, not a fetch -- ChatAnthropic() reads ANTHROPIC_API_KEY
    from os.environ itself. This just fails fast with a clear message if
    it's missing, instead of letting the first LLM call in some node deep
    in the graph raise an opaque authentication error.

    Call once near app startup (see ui/session.py: warm_graph()).
    """
    if os.environ.get("ANTHROPIC_API_KEY"):
        return

    # Root-level secrets.toml keys are auto-mirrored into os.environ by
    # Streamlit, so under normal setup this branch shouldn't be reached --
    # but Streamlit only does that mirroring once secrets are loaded, and
    # local `streamlit run` without a secrets.toml at all won't populate
    # os.environ either. Try st.secrets directly as a fallback, and set
    # os.environ explicitly so ChatAnthropic() (and anything else reading
    # the env var directly) picks it up regardless of Streamlit's own
    # mirroring timing.
    try:
        key = st.secrets["ANTHROPIC_API_KEY"]
    except (KeyError, FileNotFoundError):
        key = None

    if not key:
        raise RuntimeError(
            "ANTHROPIC_API_KEY is not set. Add it as a ROOT-LEVEL key "
            "(not nested under a [section]) in .streamlit/secrets.toml, "
            "or set it as a real environment variable. "
            "See .streamlit/secrets.toml.example."
        )
    os.environ["ANTHROPIC_API_KEY"] = key


def get_github_token() -> str | None:
    """
    Optional. mcp_clients/github_client.py works fine unauthenticated for
    public repos (60 requests/hour). Providing a token raises that limit
    substantially and is the documented fast-follow if rate limiting
    becomes a real problem -- see github_client.py's module docstring.
    Returns None (not an exception) when absent, since this is optional.
    """
    try:
        return st.secrets["GITHUB_TOKEN"]
    except (KeyError, FileNotFoundError):
        return os.environ.get("GITHUB_TOKEN")


# --- Database ---
def get_db_uri() -> str:
    """
    Pulled from Streamlit secrets, never hardcoded or read from a local .env in prod.
    Expected in .streamlit/secrets.toml as a root-level key:
        DATABASE_URL = "postgresql://user:pass@host:5432/dbname?sslmode=require"
    """
    # 1. First, check for your flat root-level key
    if "DATABASE_URL" in st.secrets:
        return st.secrets["DATABASE_URL"]
        
    # 2. Fallback to nested table format [postgres] if present
    try:
        return st.secrets["postgres"]["uri"]
    except (KeyError, FileNotFoundError) as e:
        raise RuntimeError(
            "Postgres connection string not found in st.secrets. "
            "Add DATABASE_URL = 'postgresql://user:pass@host...' to .streamlit/secrets.toml "
            "(or the Streamlit Community Cloud secrets manager)."
        ) from e
    """
    Pulled from Streamlit secrets, never hardcoded or read from a local .env in prod.
    Expected in .streamlit/secrets.toml as:
        [postgres]
        uri = "postgresql://user:pass@host:5432/dbname?sslmode=require"
    """
    try:
        return st.secrets["postgres"]["uri"]
    except (KeyError, FileNotFoundError) as e:
        raise RuntimeError(
            "Postgres connection string not found in st.secrets. "
            "Add a [postgres] uri = '...' block to .streamlit/secrets.toml "
            "(or the Streamlit Community Cloud secrets manager)."
        ) from e


def get_langsmith_config() -> dict:
    """
    Returns a dictionary with LangSmith config keys.
    Checks both flat root-level keys and nested [langsmith] tables 
    to prevent configuration parsing failures.
    """
    # 1. First check for your flat root-level keys (LANGSMITH_API_KEY)
    if "LANGSMITH_API_KEY" in st.secrets:
        return {
            "api_key": st.secrets["LANGSMITH_API_KEY"],
            "project": st.secrets.get("LANGSMITH_PROJECT", "ProjectGrill"),
        }
        
    # 2. Fallback to nested table format [langsmith] if present
    try:
        return {
            "api_key": st.secrets["langsmith"]["api_key"],
            "project": st.secrets["langsmith"].get("project", "ProjectGrill"),
        }
    except (KeyError, FileNotFoundError):
        return {}