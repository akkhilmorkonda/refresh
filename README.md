# git-summary

One command that prints a human-readable overview of everything you haven't pushed yet — uncommitted work **and** unpushed commits — as prose, not a diff.

## Example output

```
You've been working on a new data pipeline: three modules were added under
pipeline/ (ingest.py, transform.py, load.py), the database schema was updated,
and existing tests were expanded to cover the new flow. config.yaml and
requirements.txt were updated to wire everything together. These changes are
uncommitted and sitting in your working tree.

• Staged added: pipeline/ingest.py, pipeline/transform.py, pipeline/load.py
• Staged modified: db/schema.sql, requirements.txt, config.yaml
• Tests added: tests/test_pipeline.py
• Untracked: scratch/notes.md
```

## What it covers

| Scope | How |
|---|---|
| Uncommitted work | Working tree + index vs HEAD (`git status --porcelain=v2`) |
| Unpushed commits | Commits on current branch not on remote tracking branch (`@{u}..HEAD`) |

## Setup

Install the SDK for whichever provider you want to use:

```bash
pip install anthropic   # for Anthropic/Claude
pip install openai      # for OpenAI/GPT
```

Set your API key:

```powershell
# Windows (PowerShell) — note: use $env: not set
$env:ANTHROPIC_API_KEY = "sk-ant-..."
$env:OPENAI_API_KEY = "sk-..."
```

```bash
# Unix/macOS
export ANTHROPIC_API_KEY="sk-ant-..."
export OPENAI_API_KEY="sk-..."
```

If both keys are set, **Anthropic is used by default.** Override with:

```powershell
$env:GIT_SUMMARY_PROVIDER = "openai"    # force OpenAI
$env:GIT_SUMMARY_PROVIDER = "anthropic" # force Anthropic
```

## Usage

Run from inside any git repository:

```bash
python /path/to/git_summary.py
```

**Options:**

```
--no-llm          Skip the API call; print structured plain-text output instead
--model MODEL     Override the model (default: claude-haiku-4-5-20251001 for Anthropic,
                  gpt-4o-mini for OpenAI). Also settable via GIT_SUMMARY_MODEL env var.
```

## Optional: make it feel like a git command

**PowerShell (Windows):**

Open your profile:
```powershell
notepad $PROFILE
```

Add both the API key and the function — the key must be in the profile or it won't be set in new sessions:
```powershell
$env:OPENAI_API_KEY = "sk-..."
function git-summary { python C:\Users\akkhil.morkonda\Documents\refresh\git_summary.py @args }
```

Reload the profile in your current session:
```powershell
. $PROFILE
```

Now run from any git repo:
```powershell
git-summary
```

> **Note:** `set VAR=value` is a cmd.exe command. In PowerShell it silently does nothing useful — always use `$env:VAR = "value"` instead.

**Unix/macOS — add to `~/.bashrc` or `~/.zshrc`:**

```bash
export OPENAI_API_KEY="sk-..."
alias git-summary="python /path/to/git_summary.py"
```

**On Unix — make it a real `git summary` subcommand:**

```bash
cp git_summary.py ~/.local/bin/git-summary
chmod +x ~/.local/bin/git-summary
# Now works as: git summary
```

## Troubleshooting

**Tool prints `[git-summary — no LLM ...]` instead of prose**

The API key isn't visible to Python. Verify what Python actually sees:
```powershell
python -c "import os; print(os.environ.get('OPENAI_API_KEY', 'NOT SET'))"
```

If it prints `NOT SET`:
- Check your profile has the `$env:OPENAI_API_KEY = "..."` line: `cat $PROFILE`
- Reload the profile: `. $PROFILE`
- If you only set the key in a different terminal window, it won't carry over — it must be in the profile

**Check which provider the tool will use:**
```powershell
python -c "import os; print('anthropic:', bool(os.environ.get('ANTHROPIC_API_KEY')), '| openai:', bool(os.environ.get('OPENAI_API_KEY')))"
```

**Force a specific provider** (when both keys are set):
```powershell
$env:GIT_SUMMARY_PROVIDER = "openai"
```

## Fallback behavior

The tool degrades gracefully:

| Condition | Behavior |
|---|---|
| Neither `ANTHROPIC_API_KEY` nor `OPENAI_API_KEY` set | Prints structured plain-text output (same as `--no-llm`) |
| SDK not installed but `httpx` is | Calls the API directly via httpx (works for both providers) |
| Neither SDK nor `httpx` available | Prints structured plain-text output |
| Not in a git repository | Exits with a clear error message |
| No remote tracking branch | Reports uncommitted changes only; notes no upstream |
| Already clean and synced | Prints a short "nothing to report" message |

## Dependencies

| Package | Required? | Purpose |
|---|---|---|
| `anthropic` | Recommended (pick one) | Anthropic/Claude API calls |
| `openai` | Recommended (pick one) | OpenAI/GPT API calls |
| `httpx` | Optional fallback | Raw API calls if neither SDK is installed |
| Python stdlib only | Always works | `--no-llm` mode needs nothing extra |
