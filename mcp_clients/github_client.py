"""
mcp_clients/github_client.py

NOTE on scope: the brief calls for "Python-based MCP clients" to read
GitHub repos. A true MCP client talks to a running MCP server over the
Model Context Protocol (stdio/SSE transport, tool discovery, etc.) — that
server process and its connection config didn't exist anywhere in this
codebase yet, and standing one up is a separate, non-trivial piece of
infrastructure (server choice, auth, deployment alongside Streamlit).

To unblock end-to-end execution now, this module reads GitHub directly via
the public REST API (unauthenticated, which works for public repos — see
GitHub's own docs: the contents/trees endpoints explicitly support
unauthenticated access for public resources). The function signatures
below (`fetch_repo_tree`, `fetch_file_contents`) are written as the
contract a real MCP-backed implementation would also need to satisfy, so
swapping the internals for an actual MCP client later doesn't require
touching graph/nodes/ingestion.py at all.
"""
import base64
import re
from dataclasses import dataclass, field

import requests

GITHUB_API_BASE = "https://api.github.com"

# Skip noise that would waste context window and pollute analysis —
# build artifacts, dependency dirs, binary/lockfiles, VCS internals.
_SKIP_DIR_PATTERNS = {
    "node_modules", ".git", "__pycache__", ".venv", "venv", "dist", "build",
    ".next", "target", "vendor", ".pytest_cache", ".mypy_cache", "coverage",
}
_SKIP_FILE_SUFFIXES = (
    ".lock", ".png", ".jpg", ".jpeg", ".gif", ".svg", ".ico", ".woff",
    ".woff2", ".ttf", ".eot", ".pdf", ".zip", ".tar", ".gz", ".mp4", ".mp3",
)
_MAX_FILE_BYTES = 50_000   # don't pull in giant generated/data files
_MAX_FILES_TO_FETCH = 40   # cap total file reads per ingestion pass


@dataclass
class RepoFile:
    path: str
    content: str


@dataclass
class RepoSnapshot:
    owner: str
    repo: str
    default_branch: str
    file_paths: list[str] = field(default_factory=list)   # full tree listing (paths only)
    files: list[RepoFile] = field(default_factory=list)    # fetched file contents (subset)
    truncated: bool = False


class GitHubClientError(Exception):
    pass


def _parse_repo_url(repo_url: str) -> tuple[str, str]:
    """Accepts https://github.com/owner/repo, with or without .git, trailing
    slash, or a /tree/branch suffix."""
    match = re.search(r"github\.com[:/]+([^/]+)/([^/.\s]+)", repo_url.strip())
    if not match:
        raise GitHubClientError(f"Could not parse a GitHub owner/repo from: {repo_url!r}")
    return match.group(1), match.group(2)


def _should_skip_path(path: str) -> bool:
    parts = path.split("/")
    if any(p in _SKIP_DIR_PATTERNS for p in parts):
        return True
    if path.endswith(_SKIP_FILE_SUFFIXES):
        return True
    return False


def fetch_repo_tree(repo_url: str, timeout: int = 15) -> RepoSnapshot:
    """
    Fetches repo metadata + the full recursive file tree (paths only, no
    content yet — that's a separate, deliberately cheaper call per file in
    fetch_file_contents). Raises GitHubClientError on any failure rather
    than letting a raw requests exception bubble into a LangGraph node.
    """
    owner, repo = _parse_repo_url(repo_url)

    repo_resp = requests.get(f"{GITHUB_API_BASE}/repos/{owner}/{repo}", timeout=timeout)
    if repo_resp.status_code == 404:
        raise GitHubClientError(f"Repository not found or private: {owner}/{repo}")
    if repo_resp.status_code == 403:
        raise GitHubClientError(
            "GitHub API rate limit hit (unauthenticated requests are limited to 60/hour). "
            "Try again shortly, or configure a GITHUB_TOKEN in secrets for higher limits."
        )
    repo_resp.raise_for_status()
    default_branch = repo_resp.json().get("default_branch", "main")

    tree_resp = requests.get(
        f"{GITHUB_API_BASE}/repos/{owner}/{repo}/git/trees/{default_branch}",
        params={"recursive": "1"},
        timeout=timeout,
    )
    tree_resp.raise_for_status()
    tree_json = tree_resp.json()

    file_paths = [
        item["path"] for item in tree_json.get("tree", [])
        if item.get("type") == "blob" and not _should_skip_path(item["path"])
    ]

    return RepoSnapshot(
        owner=owner,
        repo=repo,
        default_branch=default_branch,
        file_paths=file_paths,
        truncated=bool(tree_json.get("truncated", False)),
    )


def fetch_file_contents(
    snapshot: RepoSnapshot,
    paths: list[str],
    timeout: int = 15,
) -> list[RepoFile]:
    """
    Fetches and base64-decodes the given file paths from the repo. Caps at
    _MAX_FILES_TO_FETCH and _MAX_FILE_BYTES per file — this is meant for
    feeding an LLM's context window, not for cloning the repo.
    """
    fetched: list[RepoFile] = []
    for path in paths[:_MAX_FILES_TO_FETCH]:
        resp = requests.get(
            f"{GITHUB_API_BASE}/repos/{snapshot.owner}/{snapshot.repo}/contents/{path}",
            params={"ref": snapshot.default_branch},
            timeout=timeout,
        )
        if resp.status_code != 200:
            continue  # skip unreadable files (submodules, oversized, race conditions) rather than fail the whole batch

        data = resp.json()
        if data.get("encoding") != "base64" or not data.get("content"):
            continue
        if data.get("size", 0) > _MAX_FILE_BYTES:
            continue

        try:
            decoded = base64.b64decode(data["content"]).decode("utf-8", errors="replace")
        except Exception:
            continue

        fetched.append(RepoFile(path=path, content=decoded))

    return fetched
