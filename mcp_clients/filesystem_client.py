"""
mcp_clients/filesystem_client.py

NOTE on scope: the brief frames this as "MCP client for the local
filesystem (parsing resumes)." In the actual UI built so far (app.py),
resume input arrives as pasted text from a st.text_area, not a file
upload — there's no file path to read. This module is therefore a thin
normalization layer today (validate/clean pasted text), with a clearly
separated function for the file-path case so that if/when the UI grows a
resume file uploader, ingestion.py doesn't need to change — only this
function's internals do.
"""
from pathlib import Path


class ResumeReadError(Exception):
    pass


def normalize_resume_text(resume_text: str | None) -> str | None:
    """
    Cleans pasted resume text from the Streamlit form. Returns None for
    empty/whitespace-only input so downstream nodes can treat "no resume
    provided" uniformly regardless of how the empty case was spelled.
    """
    if resume_text is None:
        return None
    cleaned = resume_text.strip()
    return cleaned or None


def read_resume_from_path(file_path: str) -> str:
    """
    Swap-in point for an actual file-based resume upload flow. Not called
    anywhere yet — ingestion.py only uses normalize_resume_text today,
    since the current UI takes pasted text, not a file. Kept here so the
    module's public surface matches what a real filesystem MCP client
    would expose, and so this is a one-function change when file upload
    support is added.
    """
    path = Path(file_path)
    if not path.exists():
        raise ResumeReadError(f"Resume file not found: {file_path}")
    if path.suffix.lower() not in (".txt", ".md"):
        raise ResumeReadError(
            f"Unsupported resume file type: {path.suffix!r}. "
            f"PDF/DOCX resume parsing isn't wired up yet — paste resume text instead, "
            f"or save it as .txt/.md."
        )
    return path.read_text(encoding="utf-8", errors="replace")
