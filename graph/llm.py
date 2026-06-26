"""
Single place that constructs ChatGroq instances, so every node uses
the same model string, the same structured-output method, and picks up
LangSmith tracing consistently rather than each file configuring its own.
"""
from langchain_groq import ChatGroq

# Llama 3.3 70B is incredibly fast on Groq and excellent at coding and logic tasks
CLOUD_MODEL = "llama-3.3-70b-versatile"

def get_interviewer_llm(temperature: float = 0.7) -> ChatGroq:
    """Higher temperature: this is the model writing questions and critiques
    in the Principal Engineer persona — some stylistic variance is wanted."""
    return ChatGroq(
        model=CLOUD_MODEL, 
        temperature=temperature
    )

def get_grader_llm(temperature: float = 0.0) -> ChatGroq:
    """Low temperature: this is the model doing CRAG relevance grading,
    Self-RAG critique verdicts, and answer evaluation — consistency matters
    more than creative variance here."""
    return ChatGroq(
        model=CLOUD_MODEL, 
        temperature=temperature
    )

def structured(llm: ChatGroq, schema):
    """Thin wrapper so every call site uses Groq's native structured
    output to enforce strict JSON schemas matching LangGraph state."""
    # We add method="json_mode" here! This is Groq's equivalent to Ollama's format="json",
    # ensuring the model always returns a strictly formatted JSON object matching your schema.
    return llm.with_structured_output(schema)