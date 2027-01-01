# GitLab Plugin for Antigravity

Generic, self-contained GitLab plugin with a live **MCP App** side-pane panel (`GitLab`) and project-agnostic MR review & issue skills.

## Features
- **Live MR & Issue Inbox panel** (`Reviews`, `My MRs`, `Issues` tabs) powered by `@modelcontextprotocol/ext-apps`
- Colored **CI pipeline badges**, **Conflicts** indicator, linked **`#<issue>`** badges, **workflow label** & **milestone** tags
- Real-time search/filter by project, title, author, or milestone
- One-click **Review MR** and **Update status** actions (send prompts to chat; never auto-merge or auto-mutate)
- Automatic light/dark host theming

## Setup
1. Copy or clone this directory to `~/.gemini/config/plugins/gitlab/`
2. Install Python dependency: `pip install "mcp>=2"`
3. Set environment variables:
   - `GITLAB_PAT` — Personal Access Token (`read_api` / `api`)
   - `GITLAB_URL` — optional, defaults to `https://gitlab.com`
4. Restart/reload Antigravity and open **GitLab** from the side pane (`+` → **GitLab**).
