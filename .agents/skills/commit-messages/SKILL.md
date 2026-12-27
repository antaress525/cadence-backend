---
name: commit-messages
description: Name and write git commit messages following this repository's conventions. Use when creating or reviewing a commit message, staging changes, or when the user asks to commit work.
---

# Commit Messages

Write commit messages in English, matching the style already used in this
repository.

## Conventions

- Write the subject in the imperative mood, as if completing "This commit
  will ...": `Add`, `Fix`, `Update`, `Remove`, `Refine`, `Expose`, `Document`.
- Start the subject with a capital letter.
- Use sentence case: capitalize only the first word, proper nouns, acronyms and
  identifiers (`FastAPI`, `Playwright`, `DeepSeek`, `README.md`).
- Do not use Conventional Commits prefixes (`feat:`, `fix:`, `chore:`), emoji
  or tags unless the user explicitly asks for them.
- Do not end the subject with a period.
- Keep the subject at 72 characters or fewer; aim for 50 when possible.
- Describe the behavior or outcome of the commit, not a list of touched files.
- Add a body only when the reason, scope or trade-off is not obvious from the
  subject. Leave a blank line after the subject, wrap around 72 characters and
  use `- ` bullets for several points.
- Mention code identifiers and commands verbatim, for example
  `CADENCE_HEADLESS` or `uv run pytest`.

## Choosing the subject

1. Inspect the actual changes first: `git status --short`, `git diff --stat`,
   `git diff` or `git diff --cached`.
2. Summarize the main behavior change in one sentence.
3. Compress that sentence into an imperative subject.
4. Pick a precise verb:
   - new capability: `Add ...`
   - bug fix: `Fix ...`
   - required behavior: `Require ...`, `Return ...`, `Use ...`
   - new interface: `Expose ...`
   - cleanup: `Remove ...`
   - improvement: `Refine ...`, `Improve ...`
   - documentation/tests: `Document ...`, `Cover ... with tests`
5. Re-read the subject and check length, mood, capitalization and punctuation.
6. If the changes contain several unrelated logical changes, prefer separate
   commits with focused subjects instead of one vague umbrella message.

## Examples

Good:

```text
Add batch Markdown download endpoint
Use a normal browser for login and return API errors in English
Require prompt marker when creating a batch
Refine batch names, English dates, and response word counts
Remove user-agent setting
```

Avoid:

```text
feat(batches): add markdown download
added endpoint for downloading markdown.
changes
fix stuff
Update README.md and batches.py and tests
```

## Body example

```text
Add user-agent option and failed task retry endpoint
- Read CADENCE_USER_AGENT and pass it to Playwright only when set
- Expose POST /batches/{id}/tasks/{task_id}/retry while no batch runs
- Document both features and cover them with tests
```
