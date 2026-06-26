"""
Centralized configuration. Nothing here touches Streamlit or LangGraph directly —
just constants and env/secrets loading, so nodes and UI code share one source of truth.
"""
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

# --- Database ---
def get_db_uri() -> str:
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
    try:
        return {
            "api_key": st.secrets["langsmith"]["api_key"],
            "project": st.secrets["langsmith"].get("project", "projectgrill"),
        }
    except (KeyError, FileNotFoundError):
        return {}  # tracing is optional; app must not crash without it
