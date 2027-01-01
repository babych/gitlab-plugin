---
name: gitlab-issues
description: Manage GitLab issues, workflow labels, and milestones using GITLAB_URL and GITLAB_PAT environment variables. Never mutates labels, milestones, or comments without explicit user confirmation.
---

# GitLab Issues & Workflow Helper

Use `$GITLAB_URL` (default `https://gitlab.com`) and `$GITLAB_PAT` from environment variables.

## Rules
- Reuse existing project labels (especially scoped `workflow::*` labels) instead of inventing new flat status labels.
- Write issue descriptions and MR notes in plain language without leaking secrets, tokens, or personal paths.
- Always confirm with the user before creating/editing issues, changing labels/milestones, or posting comments.
