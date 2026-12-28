---
name: commit-messages
description: Name and write git commit messages following the Conventional Commits specification. Use when creating or reviewing a commit message, staging changes, or when the user asks to commit work.
---

# Commit Messages

Write commit messages in English using the
[Conventional Commits](https://www.conventionalcommits.org/) format:

```text
<type>[optional scope][!]: <description>
```

## Header conventions

- Pick a type from the standard set:
  - `feat`: a new feature
  - `fix`: a bug fix
  - `docs`: documentation only
  - `style`: formatting or whitespace changes with no behavior change
  - `refactor`: code restructuring with no behavior change
  - `perf`: performance improvement
  - `test`: adding or updating tests
  - `build`: build system, dependencies or packaging changes
  - `ci`: continuous integration configuration
  - `chore`: maintenance work that does not fit the other types
  - `revert`: reverting a previous commit
- Add an optional scope in parentheses to indicate the affected area, in
  lowercase: `feat(api): ...`, `fix(worker): ...`, `test(batches): ...`.
- Write the description in the imperative mood, lowercase after the colon, with
  no final period: `add`, `fix`, `update`, `remove`, `refactor`.
- Do not capitalize the description or use past tense.
- Keep the full header at 72 characters or fewer; aim for 50 when possible.
- Describe the behavior or outcome of the commit, not a list of touched files.
- Mark a breaking change with `!` before the colon and explain the migration in
  a `BREAKING CHANGE:` footer:

  ```text
  feat(api)!: move endpoints under /api/v1
  ```

- Mention code identifiers and commands verbatim, for example
  `CADENCE_HEADLESS` or `uv run pytest`.

## Body and footers

- Add a body only when the reason, scope or trade-off is not obvious from the
  header.
- Leave one blank line after the header, wrap the body around 72 characters and
  use `- ` bullets for several points.
- Put footers one per line after a blank line. Common footers include
  `BREAKING CHANGE: <migration details>`, `Closes: #123` and `Refs: #456`.

## Choosing the message

1. Inspect the actual changes first: `git status --short`, `git diff --stat`,
   `git diff` or `git diff --cached`.
2. Summarize the main behavior change in one sentence.
3. Choose the type and, when useful, the scope.
4. Compress the summary into a lowercase imperative description.
5. Add `!` and/or a `BREAKING CHANGE:` footer if the change breaks
   compatibility.
6. Re-read the header and check format, length, mood and punctuation.
7. If the changes contain several unrelated logical changes, prefer separate
   commits with focused messages instead of one vague umbrella message.

## Examples

Good:

```text
feat(batches): add Markdown download endpoint
fix(worker): handle login when the session expires
feat(api): require prompt marker when creating a batch
refactor(api)!: move endpoints under /api/v1
docs: document environment variables
test(batches): cover prompt marker validation
chore(deps): bump uv dependencies
```

Breaking change with a footer:

```text
refactor(api)!: move endpoints under /api/v1

BREAKING CHANGE: clients must update paths from /batches to
/api/v1/batches. The root health endpoint remains unchanged.
```

Avoid:

```text
Add batch Markdown download endpoint
feat: Added endpoint.
fix stuff
changes
Update README.md and batches.py and tests
```
