"""
graph/nodes/ingestion.py

Step 1 of the product flow, first node: ingest_input.

Fetches the repo's file tree, pulls a representative subset of file
contents (prioritizing config/manifest files that reveal the stack, plus
the largest source files), and normalizes any pasted resume text. The
fetched content becomes `retrieved_context` — the CRAG nodes in crag.py
then grade whether this initial pull was actually sufficient before
analysis proceeds.
"""
from mcp_clients.github_client import fetch_repo_tree, fetch_file_contents, GitHubClientError
from mcp_clients.filesystem_client import normalize_resume_text
from graph.state import GraphState

# Files whose mere presence is a strong stack/architecture signal — always
# prioritize fetching these over arbitrary source files.
_PRIORITY_FILENAMES = {
    "package.json", "requirements.txt", "pyproject.toml", "Pipfile",
    "go.mod", "Cargo.toml", "pom.xml", "build.gradle", "Gemfile",
    "Dockerfile", "docker-compose.yml", "docker-compose.yaml",
    "README.md", "readme.md",
}
_MAX_PRIORITY_FILES = 8
_MAX_SOURCE_FILES = 12  # beyond priority files, sample this many source files


def _extract_repo_name(url: str) -> str:
    """Extract repo name from GitHub URL like 'owner/repo'"""
    import re
    match = re.search(r'github\.com/([^/]+/[^/]+?)(?:\.git)?$', url)
    if match:
        return match.group(1)
    return url.split("/")[-1] or "Untitled Project"

def _select_files_to_fetch(file_paths: list[str]) -> list[str]:
    """
    Picks a bounded, representative subset: known manifest/config files
    first (cheap, high-signal), then a sample of source files. This keeps
    the initial ingestion fast and within context limits — CRAG's
    broaden-and-retry loop (crag.py) is what reaches for MORE files if this
    subset turns out to be insufficient for analysis.
    """
    priority = [p for p in file_paths if p.rsplit("/", 1)[-1] in _PRIORITY_FILENAMES]
    priority = priority[:_MAX_PRIORITY_FILES]

    remaining = [p for p in file_paths if p not in priority]
    # Bias toward shallower paths (closer to repo root = usually more
    # architecturally significant than deeply nested test fixtures etc.)
    remaining_sorted = sorted(remaining, key=lambda p: p.count("/"))
    source_sample = remaining_sorted[:_MAX_SOURCE_FILES]

    return priority + source_sample


def _format_context(file_paths: list[str], files: list, truncated: bool) -> str:
    lines = [f"Repository file tree ({len(file_paths)} files{'​, truncated' if truncated else ''}):"]
    lines.extend(f"  {p}" for p in file_paths[:200])  # cap the raw listing shown in context
    if len(file_paths) > 200:
        lines.append(f"  ... and {len(file_paths) - 200} more files")

    lines.append("\n--- File contents ---\n")
    for f in files:
        lines.append(f"### {f.path}\n```\n{f.content}\n```\n")

    return "\n".join(lines)


def ingest_input(state: GraphState) -> dict:
    try:
        snapshot = fetch_repo_tree(state.repo_url)
    except GitHubClientError as e:
        # Surface a readable context string rather than crashing the graph —
        # grade_relevance will see this is unusable and CRAG's retry loop
        # will at least get a clear signal (though a repo-not-found error
        # isn't actually recoverable by broadening the query; it'll exhaust
        # MAX_CRAG_RETRIES and proceed with this explanatory context, which
        # is preferable to an unhandled exception killing the whole run).
        return {
            "retrieved_context": f"ERROR: could not read repository. {e}",
            "resume_text": normalize_resume_text(state.resume_text),
        }

    selected_paths = _select_files_to_fetch(snapshot.file_paths)
    files = fetch_file_contents(snapshot, selected_paths)

    context = _format_context(snapshot.file_paths, files, snapshot.truncated)

    repo_name = _extract_repo_name(state.repo_url)
    
    return {
        "retrieved_context": context,
        "resume_text": normalize_resume_text(state.resume_text),
        "repo_name": repo_name,  # NEW
    }
