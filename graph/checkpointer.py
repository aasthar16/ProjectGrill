# graph/checkpointer.py
import streamlit as st
from psycopg_pool import ConnectionPool
from psycopg.rows import dict_row
from langgraph.checkpoint.postgres import PostgresSaver

@st.cache_resource
def get_connection_pool():
    """
    Creates a long-lived connection pool for Postgres.
    Uses st.cache_resource so it survives Streamlit reruns.
    """
    db_url = st.secrets.get("DATABASE_URL")
    if not db_url:
        raise ValueError("DATABASE_URL is missing from .streamlit/secrets.toml")
        
    # row_factory=dict_row is critical for chat_sessions to parse data correctly
    return ConnectionPool(
        conninfo=db_url,
        kwargs={
            "row_factory": dict_row,
            "autocommit": True,
            "prepare_threshold": 0
        }
    )

def get_checkpointer() -> PostgresSaver:
    """Returns the LangGraph Postgres checkpointer using the shared pool."""
    pool = get_connection_pool()
    saver = PostgresSaver(pool)
    # saver.setup() # Uncomment and run once manually to run migrations, then comment out
    return saver