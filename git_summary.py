#!/usr/bin/env python3
"""
git-summary: Human-readable summary of changes since last git push.

USAGE:
    python git_summary.py           # run from inside any git repo
    python git_summary.py --no-llm  # heuristic output, no API call
    python git_summary.py --model gpt-4o-mini  # override model

REQUIRES (pick one):
    pip install anthropic   +   set ANTHROPIC_API_KEY=sk-ant-...
    pip install openai      +   set OPENAI_API_KEY=sk-...

PROVIDER SELECTION:
    If both keys are set, Anthropic is used by default.
    Override with: set GIT_SUMMARY_PROVIDER=openai   (or anthropic)

The tool works without any SDK/key — falls back to structured plain-text output.
"""

import argparse
import os
import subprocess
import sys
from typing import Optional

# Ensure UTF-8 output on Windows consoles
if sys.platform == "win32":
    try:
        sys.stdout.reconfigure(encoding="utf-8")  # type: ignore[union-attr]
    except AttributeError:
        pass

# ---------------------------------------------------------------------------
# Git helpers
# ---------------------------------------------------------------------------

def run_git(*args: str) -> tuple[str, int]:
    """Run a git command in cwd. Returns (stdout, returncode). Never raises."""
    try:
        result = subprocess.run(
            ["git", *args],
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
        )
        return result.stdout.strip(), result.returncode
    except FileNotFoundError:
        return "", 127  # git not found


def detect_repo() -> dict:
    """Validate we're in a git repo and collect branch/upstream state."""
    out, rc = run_git("rev-parse", "--git-dir")
    if rc != 0:
        sys.exit("git-summary: not inside a git repository.")

    branch, _ = run_git("rev-parse", "--abbrev-ref", "HEAD")
    detached = branch == "HEAD"

    upstream = None
    ahead = 0
    if not detached:
        upstream, rc = run_git(
            "rev-parse", "--abbrev-ref", "--symbolic-full-name", "@{u}"
        )
        if rc != 0:
            upstream = None
        else:
            count_str, rc = run_git("rev-list", "--count", "@{u}..HEAD")
            if rc == 0:
                try:
                    ahead = int(count_str)
                except ValueError:
                    ahead = 0

    return {
        "branch": branch,
        "detached": detached,
        "upstream": upstream,
        "ahead": ahead,
    }


def collect_working_tree() -> list[dict]:
    """
    Parse `git status --porcelain=v2` to get per-file change info.
    Returns list of {path, change_type, staged}.
    """
    out, rc = run_git("status", "--porcelain=v2", "--branch")
    if rc != 0:
        return []

    changes = []
    for line in out.splitlines():
        if not line or line.startswith("#"):
            continue

        kind = line[0]

        if kind == "1":
            # Ordinary changed entry: "1 XY sub m1 m2 m3 m4 path"
            xy = line[2:4]
            path = line.split("\t")[-1] if "\t" in line else line[5:].split(" ")[-1]
            _parse_xy(xy, path, changes)

        elif kind == "2":
            # Renamed/copied: "2 XY sub m1 m2 m3 m4 X score path\torigPath"
            parts = line.split("\t")
            path = parts[0].split(" ")[-1]
            orig = parts[1] if len(parts) > 1 else path
            changes.append({"path": path, "orig": orig, "change_type": "renamed", "staged": True})

        elif kind == "?":
            # Untracked: "? path"
            path = line[2:]
            changes.append({"path": path, "change_type": "untracked", "staged": False})

        elif kind == "!":
            # Ignored — skip
            pass

    return changes


def _parse_xy(xy: str, path: str, changes: list) -> None:
    """Expand a two-char XY status code into one or two change entries."""
    x, y = xy[0], xy[1]
    type_map = {"A": "added", "M": "modified", "D": "deleted", "C": "copied",
                "R": "renamed", "T": "type-changed"}

    if x != "." and x != " ":
        changes.append({
            "path": path,
            "change_type": type_map.get(x, "changed"),
            "staged": True,
        })
    if y != "." and y != " ":
        changes.append({
            "path": path,
            "change_type": type_map.get(y, "changed"),
            "staged": False,
        })


def collect_unpushed(upstream: Optional[str], ahead: int) -> list[str]:
    """Return list of commit subject lines not yet on upstream (capped at 30)."""
    if not upstream or ahead == 0:
        return []
    out, rc = run_git("log", "@{u}..HEAD", "--oneline", "--no-decorate")
    if rc != 0:
        return []
    lines = out.splitlines()
    return lines[:30]


# ---------------------------------------------------------------------------
# Context block for LLM
# ---------------------------------------------------------------------------

def build_context_block(repo: dict, commits: list[str], wt: list[dict]) -> str:
    """Format collected git data into a clean text block for the LLM prompt."""
    lines = []

    # Header
    if repo["detached"]:
        lines.append("Branch: (detached HEAD)")
    else:
        lines.append(f"Branch: {repo['branch']}")

    if repo["upstream"]:
        lines.append(f"Upstream: {repo['upstream']} ({repo['ahead']} commit(s) ahead)")
    else:
        lines.append("Upstream: none (no remote tracking branch)")

    # Unpushed commits
    if commits:
        lines.append(f"\nUNPUSHED COMMITS ({len(commits)}):")
        for c in commits:
            lines.append(f"  {c}")
        if repo["ahead"] > len(commits):
            lines.append(f"  ... and {repo['ahead'] - len(commits)} more")
    else:
        lines.append("\nUnpushed commits: none")

    # Working tree
    if wt:
        staged = [c for c in wt if c.get("staged")]
        unstaged = [c for c in wt if not c.get("staged")]
        untracked = [c for c in wt if c["change_type"] == "untracked"]
        # staged (excl. untracked)
        staged_proper = [c for c in staged]

        lines.append(f"\nWORKING TREE CHANGES ({len(wt)} entries):")
        for change_type in ("added", "modified", "deleted", "renamed", "copied", "type-changed", "changed"):
            matched = [c for c in staged if c["change_type"] == change_type]
            if matched:
                paths = ", ".join(c["path"] for c in matched[:15])
                suffix = f" (+ {len(matched)-15} more)" if len(matched) > 15 else ""
                lines.append(f"  Staged {change_type}: {paths}{suffix}")
        for change_type in ("modified", "deleted", "renamed"):
            matched = [c for c in unstaged if c["change_type"] == change_type and not c.get("staged")]
            if matched:
                paths = ", ".join(c["path"] for c in matched[:15])
                lines.append(f"  Unstaged {change_type}: {paths}")
        if untracked:
            paths = ", ".join(c["path"] for c in untracked[:15])
            suffix = f" (+ {len(untracked)-15} more)" if len(untracked) > 15 else ""
            lines.append(f"  Untracked: {paths}{suffix}")
    else:
        lines.append("\nWorking tree: clean")

    return "\n".join(lines)


# ---------------------------------------------------------------------------
# LLM call
# ---------------------------------------------------------------------------

ANTHROPIC_DEFAULT_MODEL = "claude-haiku-4-5-20251001"
OPENAI_DEFAULT_MODEL = "gpt-4o-mini"

SYSTEM_PROMPT = """\
You are a developer tool that summarizes git changes concisely. Given structured \
git status information, write exactly two sections:

1. A paragraph of 2-4 sentences that infers the developer's intent and describes \
what they have been working on at a high level. Use language like "restructured \
the project", "added a test suite", "fixed bugs in the auth module", "introduced \
a new data pipeline". Do NOT start with "Here is" or "This is a summary of" or \
similar preamble. End the paragraph by noting whether these changes are uncommitted, \
unpushed, or both.

2. A blank line, then a short bullet list (3-7 items, prefix each with "•") of the \
most important specific changes (e.g., "• 5 commits ahead of origin/main", \
"• Tests added under tests/", "• requirements.txt updated").

Respond with ONLY those two sections. No headers, no markdown, no explanation."""


def detect_provider() -> tuple[Optional[str], Optional[str], str]:
    """
    Determine which LLM provider to use based on available API keys.
    Returns (provider, api_key, default_model).
    Priority: GIT_SUMMARY_PROVIDER env var > Anthropic > OpenAI.
    """
    anthropic_key = os.environ.get("ANTHROPIC_API_KEY", "")
    openai_key = os.environ.get("OPENAI_API_KEY", "")
    preferred = os.environ.get("GIT_SUMMARY_PROVIDER", "").lower()

    if preferred == "openai":
        if openai_key:
            return "openai", openai_key, OPENAI_DEFAULT_MODEL
        print("git-summary: GIT_SUMMARY_PROVIDER=openai but OPENAI_API_KEY is not set.", file=sys.stderr)
        return None, None, OPENAI_DEFAULT_MODEL

    if preferred == "anthropic":
        if anthropic_key:
            return "anthropic", anthropic_key, ANTHROPIC_DEFAULT_MODEL
        print("git-summary: GIT_SUMMARY_PROVIDER=anthropic but ANTHROPIC_API_KEY is not set.", file=sys.stderr)
        return None, None, ANTHROPIC_DEFAULT_MODEL

    # Auto-detect: Anthropic wins if both are present
    if anthropic_key:
        return "anthropic", anthropic_key, ANTHROPIC_DEFAULT_MODEL
    if openai_key:
        return "openai", openai_key, OPENAI_DEFAULT_MODEL

    return None, None, ANTHROPIC_DEFAULT_MODEL


def call_anthropic(context: str, model: str, api_key: str) -> Optional[str]:
    """Call Anthropic Messages API. Tries SDK first, falls back to raw httpx."""
    messages_payload = [{"role": "user", "content": context}]

    try:
        import anthropic  # type: ignore
        client = anthropic.Anthropic(api_key=api_key)
        response = client.messages.create(
            model=model,
            max_tokens=400,
            system=SYSTEM_PROMPT,
            messages=messages_payload,
        )
        return response.content[0].text
    except ImportError:
        pass
    except Exception as exc:
        print(f"git-summary: Anthropic error — {exc}", file=sys.stderr)
        return None

    # Raw httpx fallback
    try:
        import httpx  # type: ignore
        resp = httpx.post(
            "https://api.anthropic.com/v1/messages",
            json={"model": model, "max_tokens": 400, "system": SYSTEM_PROMPT, "messages": messages_payload},
            headers={"x-api-key": api_key, "anthropic-version": "2023-06-01", "content-type": "application/json"},
            timeout=30,
        )
        resp.raise_for_status()
        return resp.json()["content"][0]["text"]
    except ImportError:
        print("git-summary: install 'anthropic' or 'httpx':  pip install anthropic", file=sys.stderr)
        return None
    except Exception as exc:
        print(f"git-summary: Anthropic API error — {exc}", file=sys.stderr)
        return None


def call_openai(context: str, model: str, api_key: str) -> Optional[str]:
    """Call OpenAI Chat Completions API. Tries SDK first, falls back to raw httpx."""
    messages_payload = [
        {"role": "system", "content": SYSTEM_PROMPT},
        {"role": "user", "content": context},
    ]

    try:
        import openai  # type: ignore
        client = openai.OpenAI(api_key=api_key)
        response = client.chat.completions.create(
            model=model,
            max_tokens=400,
            messages=messages_payload,
        )
        return response.choices[0].message.content
    except ImportError:
        pass
    except Exception as exc:
        print(f"git-summary: OpenAI error — {exc}", file=sys.stderr)
        return None

    # Raw httpx fallback
    try:
        import httpx  # type: ignore
        resp = httpx.post(
            "https://api.openai.com/v1/chat/completions",
            json={"model": model, "max_tokens": 400, "messages": messages_payload},
            headers={"Authorization": f"Bearer {api_key}", "Content-Type": "application/json"},
            timeout=30,
        )
        resp.raise_for_status()
        return resp.json()["choices"][0]["message"]["content"]
    except ImportError:
        print("git-summary: install 'openai' or 'httpx':  pip install openai", file=sys.stderr)
        return None
    except Exception as exc:
        print(f"git-summary: OpenAI API error — {exc}", file=sys.stderr)
        return None


def call_llm(context: str, model: str) -> Optional[str]:
    """Dispatch to the appropriate LLM provider based on configured API keys."""
    provider, api_key, _ = detect_provider()
    if not provider or not api_key:
        return None
    if provider == "anthropic":
        return call_anthropic(context, model, api_key)
    return call_openai(context, model, api_key)


# ---------------------------------------------------------------------------
# Heuristic fallback
# ---------------------------------------------------------------------------

def heuristic_summary(repo: dict, commits: list[str], wt: list[dict]) -> str:
    """Plain-text structured output when no LLM is available."""
    lines = ["[git-summary — no LLM (set ANTHROPIC_API_KEY or OPENAI_API_KEY for prose summaries)]\n"]

    branch_line = f"Branch: {repo['branch']}"
    if repo["upstream"] and repo["ahead"]:
        branch_line += f"  |  {repo['ahead']} commit(s) ahead of {repo['upstream']}"
    elif not repo["upstream"]:
        branch_line += "  |  no remote tracking branch"
    lines.append(branch_line)

    if commits:
        lines.append(f"\n• {repo['ahead']} unpushed commit(s):")
        for c in commits[:10]:
            lines.append(f"    {c}")
        if repo["ahead"] > 10:
            lines.append(f"    ... and {repo['ahead'] - 10} more")

    if wt:
        by_type: dict[str, list[str]] = {}
        for c in wt:
            by_type.setdefault(c["change_type"], []).append(c["path"])
        lines.append("\n• Working tree changes:")
        for ct, paths in by_type.items():
            sample = ", ".join(paths[:5])
            more = f" (+ {len(paths)-5} more)" if len(paths) > 5 else ""
            lines.append(f"    {ct}: {sample}{more}")

    return "\n".join(lines)


# ---------------------------------------------------------------------------
# Main
# ---------------------------------------------------------------------------

def main() -> None:
    parser = argparse.ArgumentParser(
        description="Print a human-readable summary of changes since last git push.",
        formatter_class=argparse.RawDescriptionHelpFormatter,
        epilog=__doc__,
    )
    parser.add_argument(
        "--no-llm",
        action="store_true",
        help="Skip LLM call; print structured plain-text output instead.",
    )
    _, _, provider_default_model = detect_provider()
    parser.add_argument(
        "--model",
        default=os.environ.get("GIT_SUMMARY_MODEL", provider_default_model),
        metavar="MODEL",
        help=(
            f"Model to use (default depends on provider: "
            f"Anthropic → {ANTHROPIC_DEFAULT_MODEL}, OpenAI → {OPENAI_DEFAULT_MODEL}). "
            "Override with GIT_SUMMARY_MODEL env var."
        ),
    )
    args = parser.parse_args()

    repo = detect_repo()
    commits = collect_unpushed(repo["upstream"], repo["ahead"])
    wt = collect_working_tree()

    has_changes = bool(commits or wt)
    if not has_changes:
        print("Working tree is clean and all commits are pushed. Nothing to report.")
        return

    context = build_context_block(repo, commits, wt)

    if args.no_llm:
        print(heuristic_summary(repo, commits, wt))
        return

    summary = call_llm(context, args.model)
    if summary:
        print(summary)
    else:
        # LLM unavailable — fall back gracefully
        print(heuristic_summary(repo, commits, wt))


if __name__ == "__main__":
    main()
