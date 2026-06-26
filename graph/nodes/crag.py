"""
graph/nodes/crag.py

Step 1 of the product flow, CRAG loop:
  retrieve_code_context -> grade_relevance -> relevance_decision -> (weak: retry | strong: proceed)

On the FIRST pass, retrieve_code_context is a no-op — ingest_input already
populated retrieved_context. On RETRY passes (crag_retry_count > 0), it
fetches additional files beyond what ingestion originally pulled, which is
the actual "fallback loop: fetching deeper files" the brief calls for.

grade_relevance asks an LLM judge whether the retrieved context is
sufficient to do a real architectural analysis (not just "is there any
text here" — sufficient specifically for identifying loopholes and a
strongest technical decision). Capped at MAX_CRAG_RETRIES; past the cap,
relevance_decision force-proceeds with whatever context exists rather than
looping forever, same hard-limit pattern used in interview.py/evaluation.py.
"""
from pydantic import BaseModel, Field

from config.settings import MAX_CRAG_RETRIES
from graph.llm import get_grader_llm, structured
from graph.state import GraphState
from mcp_clients.github_client import fetch_repo_tree, fetch_file_contents, GitHubClientError
from graph.nodes.ingestion import _MAX_SOURCE_FILES


class RelevanceGrade(BaseModel):
    verdict: str = Field(description='Either "weak" or "strong".')
    reasoning: str = Field(description="1-2 sentences explaining the verdict.")
    missing_signal: str = Field(
        default="",
        description="If weak: what kind of file/info is missing (e.g. 'no entrypoint or API routes visible'). Empty if strong.",
    )


def retrieve_code_context(state: GraphState) -> dict:
    """
    First pass: no-op, ingest_input already did the retrieval.
    Retry pass (crag_retry_count > 0, reached via the relevance_decision
    'weak' edge): fetches an additional batch of files beyond the original
    selection, appending to retrieved_context rather than replacing it, so
    earlier signal isn't discarded.
    """
    if state.crag_retry_count == 0:
        return {}  # ingest_input already populated retrieved_context

    try:
        snapshot = fetch_repo_tree(state.repo_url)
    except GitHubClientError as e:
        return {"retrieved_context": (state.retrieved_context or "") + f"\n\n[Retry failed: {e}]"}

    # Broaden: pull the NEXT batch of source files beyond what was already
    # fetched, biased differently from the original pass (deeper paths this
    # time, since the shallow ones were already covered) — a real broadened
    # query, not a repeat of the same selection.
    already_fetched_paths = set(
        line.strip().lstrip("### ").split("\n")[0]
        for line in (state.retrieved_context or "").split("### ")[1:]
    )
    remaining_paths = [p for p in snapshot.file_paths if p not in already_fetched_paths]
    remaining_sorted = sorted(remaining_paths, key=lambda p: p.count("/"), reverse=True)
    next_batch = remaining_sorted[:_MAX_SOURCE_FILES]

    new_files = fetch_file_contents(snapshot, next_batch)
    if not new_files:
        return {}  # nothing new to add; grade_relevance will likely force-proceed at the cap

    addendum = "\n\n--- Additional files (CRAG retry) ---\n"
    addendum += "\n".join(f"### {f.path}\n```\n{f.content}\n```\n" for f in new_files)

    return {"retrieved_context": (state.retrieved_context or "") + addendum}


def grade_relevance(state: GraphState) -> dict:
    llm = get_grader_llm()
    structured_llm = structured(llm, RelevanceGrade)

    context_preview = (state.retrieved_context or "")[:8000]  # keep the grading call cheap
    prompt = (
        "You are grading whether retrieved repository context is sufficient to perform "
        "a real architectural analysis: identifying the tech stack, specific design "
        "trade-offs, and 3-4 concrete vulnerabilities or loopholes grounded in actual files.\n\n"
        "Mark 'weak' if the context is an error message, is mostly empty, lacks any "
        "actual source code (only a file listing with no content), or is too narrow to "
        "reason about architecture (e.g. only config files, no entrypoint/logic visible).\n"
        "Mark 'strong' if there's enough real source code here to identify specific, "
        "grounded trade-offs.\n\n"
        f"--- Retrieved context ---\n{context_preview}"
    )
    grade: RelevanceGrade = structured_llm.invoke(prompt)

    verdict = grade.verdict if grade.verdict in ("weak", "strong") else "strong"

    return {
        "retrieval_relevance": verdict,
        "crag_retry_count": state.crag_retry_count + (1 if verdict == "weak" else 0),
        "crag_broadened_query": grade.missing_signal or state.crag_broadened_query,
    }


def relevance_decision(state: GraphState) -> str:
    """
    Conditional edge function. Force-proceeds past MAX_CRAG_RETRIES even if
    still graded 'weak' — analyze_codebase is written to degrade gracefully
    (it can produce a best-effort analysis from sparse context), so
    proceeding with imperfect context beats looping indefinitely against a
    repo that's just genuinely hard to retrieve from (rate-limited, mostly
    binary assets, etc.).
    """
    if state.retrieval_relevance == "weak" and state.crag_retry_count <= MAX_CRAG_RETRIES:
        return "weak"
    return "strong"
