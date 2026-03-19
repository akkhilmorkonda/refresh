# CLAUDE.md

This file provides guidance to Claude Code (claude.ai/code) when working with code in this repository.

## What this is

`git_summary.py` is a single-file CLI tool that prints a human-readable summary of "what changed since last git push." It covers both uncommitted working-tree changes and unpushed commits on the current branch.

## Running the tool

```bash
# From inside any git repository:
python /path/to/git_summary.py

# Flags
python git_summary.py --no-llm          # skip API call, print structured text
python git_summary.py --model claude-sonnet-4-6  # override model
```

Environment variables:
- `ANTHROPIC_API_KEY` — required for LLM-powered prose output
- `GIT_SUMMARY_MODEL` — override the default model (`claude-haiku-4-5-20251001`)

## Dependencies

```bash
pip install anthropic   # recommended; falls back to raw httpx if not installed
```

## Architecture

The script is structured as a pipeline of pure functions:

1. **`detect_repo()`** — validates git repo, resolves current branch and upstream tracking ref (`@{u}`)
2. **`collect_working_tree()`** — parses `git status --porcelain=v2` line-by-line into typed change entries
3. **`collect_unpushed()`** — runs `git log @{u}..HEAD --oneline` for commits not yet on the remote
4. **`build_context_block()`** — formats collected data into a structured text block for the LLM prompt
5. **`call_llm()`** — sends context to Anthropic Messages API (tries `anthropic` SDK, falls back to raw `httpx`)
6. **`heuristic_summary()`** — plain-text fallback when no API key or SDK is available
7. **`main()`** — orchestrates the pipeline, exits early if nothing to report

## Key git commands used (all read-only)

| Command | Purpose |
|---|---|
| `git rev-parse --abbrev-ref --symbolic-full-name @{u}` | Resolve upstream tracking branch |
| `git status --porcelain=v2 --branch` | Machine-readable working tree state |
| `git log @{u}..HEAD --oneline --no-decorate` | Unpushed commit subjects |
| `git rev-list --count @{u}..HEAD` | How many commits ahead |

## Degradation behavior

The tool never hard-fails due to missing optional dependencies:
- No API key → heuristic output
- `anthropic` not installed but `httpx` is → direct REST call
- Neither installed → heuristic output
- Not in git repo → clean error and `sys.exit(1)`
- No upstream tracking branch → reports uncommitted changes only
