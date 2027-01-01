---
name: gitlab-mr-reviewer
description: Project-agnostic strict GitLab MR reviewer: fetches MR and linked issue via GITLAB_PAT env var or browser, checks issue-vs-diff alignment, runs multi-model code review (if available), and outputs a structured verdict without auto-merging.
---

# GitLab Strict MR Reviewer

Never auto-merge, auto-approve, or push without explicit user confirmation.

## 1. Fetch MR & Linked Issue Context
- Retrieve MR metadata (title, description, `source_branch`, `target_branch`, author, linked `#<issue>`) and issue description + comments via `$GITLAB_URL/api/v4` using `$GITLAB_PAT` (or via a browser tool if available).
- Extract a checklist of requirements and acceptance criteria from the issue.

## 2. Inspect Full Branch Diff
```bash
git log --oneline <target>..HEAD
git diff <target>..HEAD
```
- Flag **missing** requirements and **out-of-scope** changes (config files, generated code, unrelated formatting, secrets).
- Verify tests cover new or changed logic.

## 3. Independent Review (If Available)
- Run a clean-context review subagent or CLI reviewer (e.g. `codex exec --sandbox read-only -`) on the full branch diff.
- Focus on logic bugs, edge cases, null safety, N+1 queries, concurrency, and security.

## 4. Verdict
- Mark every check strictly as `PASS`, `FAIL`, or `SKIP`.
- Return: **Blockers**, **Risks / Edge Cases**, **Issue vs Code Alignment**, **Ready to Merge?** (`Yes` / `No` + plain-language draft MR comment).
