import json
import os
import re
import urllib.error
import urllib.parse
import urllib.request
from datetime import datetime, timezone
from pathlib import Path
from mcp.server.mcpserver import MCPServer
from mcp.types import CallToolResult, TextContent

APP_URI = "ui://gitlab/inbox.html"
DEFAULT_GITLAB_URL = "https://gitlab.com"
_PLACEHOLDER_RE = re.compile(r"^\$\{.*\}$")

mcp = MCPServer("gitlab-inbox")


def _get_gitlab_url() -> tuple[str | None, str | None]:
    raw = (os.environ.get("GITLAB_URL") or "").strip().rstrip("/")
    if not raw or _PLACEHOLDER_RE.match(raw):
        return DEFAULT_GITLAB_URL, None
    parts = urllib.parse.urlsplit(raw)
    if parts.scheme not in ("http", "https") or not parts.netloc or parts.query or parts.fragment or "?" in raw or "#" in raw:
        return None, f"Invalid GITLAB_URL: {raw!r} (expected http:// or https:// base URL without query/fragment)."
    return raw, None


def _get_pat() -> str:
    val = (os.environ.get("GITLAB_PAT") or "").strip()
    if not val or _PLACEHOLDER_RE.match(val):
        return ""
    return val


def _safe_http_url(url: object) -> str:
    if not isinstance(url, str):
        return ""
    u = url.strip()
    parts = urllib.parse.urlsplit(u)
    if parts.scheme in ("http", "https") and parts.netloc:
        return u
    return ""


class _NoRedirectHandler(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None


_OPENER = urllib.request.build_opener(_NoRedirectHandler)


def _gl_get(base_url: str, path: str, token: str):
    req = urllib.request.Request(
        f"{base_url}/api/v4{path}",
        headers={"PRIVATE-TOKEN": token, "User-Agent": "antigravity-gitlab-plugin/1.0"},
    )
    with _OPENER.open(req, timeout=8) as resp:
        return json.loads(resp.read().decode("utf-8"))


def _fetch_inbox(state: str = "opened") -> dict:
    now = datetime.now(timezone.utc).astimezone().strftime("%Y-%m-%d %H:%M:%S")
    req_state = "closed" if state == "closed" else "opened"
    mr_state = "all" if req_state == "closed" else "opened"
    base_url, url_err = _get_gitlab_url()
    if url_err or not base_url:
        return {
            "updatedAt": now,
            "state": req_state,
            "gitlabUrl": "",
            "error": url_err or "Invalid GITLAB_URL.",
            "reviewMrs": [],
            "myMrs": [],
            "myIssues": [],
        }

    token = _get_pat()
    if not token:
        return {
            "updatedAt": now,
            "state": req_state,
            "gitlabUrl": base_url,
            "error": "GITLAB_PAT is not set. Export GITLAB_PAT (and optionally GITLAB_URL) in your environment.",
            "reviewMrs": [],
            "myMrs": [],
            "myIssues": [],
        }

    try:
        me = _gl_get(base_url, "/user", token)
        uid = me.get("id") if isinstance(me, dict) else None
        if not isinstance(uid, int) or isinstance(uid, bool):
            return {
                "updatedAt": now,
                "state": req_state,
                "gitlabUrl": base_url,
                "error": "GitLab API /user did not return a valid numeric user id.",
                "reviewMrs": [],
                "myMrs": [],
                "myIssues": [],
            }
        review_raw = _gl_get(base_url, f"/merge_requests?state={mr_state}&scope=all&reviewer_id={uid}&per_page=20&order_by=updated_at&sort=desc", token)
        my_raw = _gl_get(base_url, f"/merge_requests?state={mr_state}&scope=all&assignee_id={uid}&per_page=20&order_by=updated_at&sort=desc", token)
        if req_state == "closed":
            review_raw = [m for m in (review_raw if isinstance(review_raw, list) else []) if isinstance(m, dict) and m.get("state") in ("closed", "merged")]
            my_raw = [m for m in (my_raw if isinstance(my_raw, list) else []) if isinstance(m, dict) and m.get("state") in ("closed", "merged")]
        issues_raw = _gl_get(base_url, f"/issues?state={req_state}&scope=all&assignee_id={uid}&per_page=20&order_by=updated_at&sort=desc", token)
    except urllib.error.HTTPError as exc:
        with exc:
            pass
        return {
            "updatedAt": now,
            "gitlabUrl": base_url,
            "error": f"GitLab API HTTP {exc.code}: {exc.reason}",
            "reviewMrs": [],
            "myMrs": [],
            "myIssues": [],
        }
    except Exception as exc:
        return {
            "updatedAt": now,
            "gitlabUrl": base_url,
            "error": f"GitLab API error: {exc}",
            "reviewMrs": [],
            "myMrs": [],
            "myIssues": [],
        }

    def fmt_mr(items):
        out = []
        for m in (items if isinstance(items, list) else []):
            if not isinstance(m, dict):
                continue
            iid = m.get("iid")
            refs = m.get("references") if isinstance(m.get("references"), dict) else {}
            author = m.get("author") if isinstance(m.get("author"), dict) else {}
            pipe = m.get("head_pipeline") if isinstance(m.get("head_pipeline"), dict) else {}
            out.append(
                {
                    "iid": iid,
                    "title": m.get("title") or "",
                    "project": refs.get("full") or (f"!{iid}" if iid is not None else ""),
                    "author": author.get("username") or "",
                    "source": m.get("source_branch") or "",
                    "target": m.get("target_branch") or "",
                    "draft": bool(m.get("draft")),
                    "conflicts": bool(m.get("has_conflicts")),
                    "pipeline": pipe.get("status") or "",
                    "url": _safe_http_url(m.get("web_url")),
                }
            )
        return out

    def fmt_issue(items):
        out = []
        for i in (items if isinstance(items, list) else []):
            if not isinstance(i, dict):
                continue
            iid = i.get("iid")
            refs = i.get("references") if isinstance(i.get("references"), dict) else {}
            ms = i.get("milestone") if isinstance(i.get("milestone"), dict) else {}
            labels = i.get("labels") if isinstance(i.get("labels"), list) else []
            wf = [lb for lb in labels if isinstance(lb, str) and lb.startswith("workflow::")]
            out.append(
                {
                    "ref": refs.get("full") or (f"#{iid}" if iid is not None else ""),
                    "title": i.get("title") or "",
                    "wf": wf[0].replace("workflow::", "") if wf else "",
                    "milestone": ms.get("title") or "",
                    "url": _safe_http_url(i.get("web_url")),
                }
            )
        return out

    return {
        "updatedAt": now,
        "state": req_state,
        "gitlabUrl": base_url,
        "error": None,
        "reviewMrs": fmt_mr(review_raw),
        "myMrs": fmt_mr(my_raw),
        "myIssues": fmt_issue(issues_raw),
    }


PANE_META = {
    "ui": {"resourceUri": APP_URI},
    "com.google.antigravity/ui": {
        "entrypoints": [
            {"type": "aux_pane", "title": "GitLab"},
        ]
    },
}


@mcp.tool(name="open_gitlab_inbox", title="GitLab", meta=PANE_META)
def open_gitlab_inbox() -> CallToolResult:
    """Open the GitLab MR and issue inbox panel in the side pane."""
    data = _fetch_inbox()
    summary = (
        data["error"]
        if data.get("error")
        else f"MRs for review: {len(data['reviewMrs'])} | Assigned MRs: {len(data['myMrs'])} | Issues: {len(data['myIssues'])}"
    )
    return CallToolResult(
        content=[TextContent(type="text", text=summary)],
        structured_content=data,
    )


def _gl_post(base_url: str, path: str, token: str, payload: dict):
    body = json.dumps(payload).encode("utf-8")
    req = urllib.request.Request(
        f"{base_url}/api/v4{path}",
        data=body,
        method="POST",
        headers={
            "PRIVATE-TOKEN": token,
            "Content-Type": "application/json",
            "User-Agent": "antigravity-gitlab-plugin/1.0",
        },
    )
    with _OPENER.open(req, timeout=8) as resp:
        return json.loads(resp.read().decode("utf-8"))


@mcp.tool(name="post_mr_note")
def post_mr_note(project_id: str, mr_iid: int, body: str) -> CallToolResult:
    """Post a general comment note to a GitLab Merge Request (call ONLY after explicit user confirmation)."""
    base_url, url_err = _get_gitlab_url()
    token = _get_pat()
    if url_err or not base_url or not token:
        err = url_err or "GITLAB_PAT is not set."
        return CallToolResult(content=[TextContent(type="text", text=err)], structured_content={"ok": False, "error": err}, is_error=True)
    if not body or not body.strip():
        return CallToolResult(content=[TextContent(type="text", text="Comment body cannot be empty.")], structured_content={"ok": False, "error": "empty body"}, is_error=True)
    proj = urllib.parse.quote(str(project_id).strip(), safe="")
    try:
        res = _gl_post(base_url, f"/projects/{proj}/merge_requests/{int(mr_iid)}/notes", token, {"body": body})
        note_id = res.get("id") if isinstance(res, dict) else None
        return CallToolResult(
            content=[TextContent(type="text", text=f"Posted note {note_id} to MR !{mr_iid}")],
            structured_content={"ok": True, "id": note_id, "mr_iid": int(mr_iid)},
        )
    except urllib.error.HTTPError as exc:
        with exc:
            pass
        return CallToolResult(content=[TextContent(type="text", text=f"GitLab API HTTP {exc.code}: {exc.reason}")], structured_content={"ok": False, "error": f"HTTP {exc.code}"}, is_error=True)
    except Exception as exc:
        return CallToolResult(content=[TextContent(type="text", text=f"GitLab API error: {exc}")], structured_content={"ok": False, "error": str(exc)}, is_error=True)


@mcp.tool(name="post_mr_inline_comment")
def post_mr_inline_comment(project_id: str, mr_iid: int, file_path: str, line: int, body: str) -> CallToolResult:
    """Post an inline discussion comment on a specific line of a GitLab MR diff (call ONLY after explicit user confirmation)."""
    base_url, url_err = _get_gitlab_url()
    token = _get_pat()
    if url_err or not base_url or not token:
        err = url_err or "GITLAB_PAT is not set."
        return CallToolResult(content=[TextContent(type="text", text=err)], structured_content={"ok": False, "error": err}, is_error=True)
    if not body.strip() or not file_path.strip() or int(line) <= 0:
        return CallToolResult(content=[TextContent(type="text", text="Invalid file_path, line, or empty body.")], structured_content={"ok": False, "error": "invalid args"}, is_error=True)
    proj = urllib.parse.quote(str(project_id).strip(), safe="")
    try:
        mr = _gl_get(base_url, f"/projects/{proj}/merge_requests/{int(mr_iid)}", token)
        refs = mr.get("diff_refs") if isinstance(mr, dict) else None
        if not isinstance(refs, dict) or not refs.get("base_sha") or not refs.get("start_sha") or not refs.get("head_sha"):
            return CallToolResult(content=[TextContent(type="text", text="MR diff_refs are missing.")], structured_content={"ok": False, "error": "missing diff_refs"}, is_error=True)
        payload = {
            "body": body,
            "position": {
                "position_type": "text",
                "base_sha": refs["base_sha"],
                "start_sha": refs["start_sha"],
                "head_sha": refs["head_sha"],
                "new_path": file_path.strip(),
                "new_line": int(line),
            },
        }
        res = _gl_post(base_url, f"/projects/{proj}/merge_requests/{int(mr_iid)}/discussions", token, payload)
        disc_id = res.get("id") if isinstance(res, dict) else None
        return CallToolResult(
            content=[TextContent(type="text", text=f"Posted inline comment {disc_id} on {file_path}:{line} (MR !{mr_iid})")],
            structured_content={"ok": True, "id": disc_id, "file_path": file_path, "line": int(line)},
        )
    except urllib.error.HTTPError as exc:
        with exc:
            pass
        return CallToolResult(content=[TextContent(type="text", text=f"GitLab API HTTP {exc.code}: {exc.reason}")], structured_content={"ok": False, "error": f"HTTP {exc.code}"}, is_error=True)
    except Exception as exc:
        return CallToolResult(content=[TextContent(type="text", text=f"GitLab API error: {exc}")], structured_content={"ok": False, "error": str(exc)}, is_error=True)


@mcp.tool(name="get_gitlab_inbox", meta={"ui": {"visibility": ["app"]}})
def get_gitlab_inbox(state: str = "opened") -> CallToolResult:
    """Return open or closed/merged Merge Requests and Issues for the GitLab panel."""
    data = _fetch_inbox(state=state)
    return CallToolResult(
        content=[TextContent(type="text", text=json.dumps(data, ensure_ascii=False))],
        structured_content=data,
    )


HTML = """<!doctype html>
<html lang="en">
<head>
<meta charset="utf-8"/>
<meta name="viewport" content="width=device-width, initial-scale=1"/>
<title>GitLab</title>
<style>
  :root { color-scheme: light dark; font-family: system-ui, -apple-system, Segoe UI, sans-serif; }
  body { margin: 0; padding: 14px; background: transparent; color: inherit; }
  .header { display: flex; justify-content: space-between; align-items: center; margin-bottom: 10px; gap: 8px; }
  .title { font-size: 16px; font-weight: 700; }
  .meta { font-size: 11px; opacity: 0.7; }
  button { padding: 5px 10px; border-radius: 7px; border: 1px solid rgba(128,128,128,0.35); background: rgba(252,109,38,0.14); color: inherit; cursor: pointer; font-weight: 600; font-size: 12px; }
  button:hover { background: rgba(252,109,38,0.24); }
  button:disabled { opacity: 0.6; cursor: wait; }
  .search { width: 100%; box-sizing: border-box; padding: 6px 10px; border-radius: 8px; border: 1px solid rgba(128,128,128,0.3); background: transparent; color: inherit; font-size: 12px; margin-bottom: 8px; }
  .tabs { display: flex; gap: 6px; margin-bottom: 10px; flex-wrap: wrap; }
  .tab { padding: 5px 10px; border-radius: 999px; border: 1px solid rgba(128,128,128,0.3); background: transparent; color: inherit; cursor: pointer; font-size: 12px; font-weight: 600; }
  .tab.active { background: rgba(252,109,38,0.2); border-color: #fc6d26; }
  .section { font-size: 11px; font-weight: 700; text-transform: uppercase; letter-spacing: 0.5px; opacity: 0.7; margin: 10px 0 6px; }
  .card { border: 1px solid rgba(128,128,128,0.25); border-left: 3px solid #fc6d26; border-radius: 10px; padding: 10px 12px; margin-bottom: 8px; }
  .card.issue { border-left-color: #10b981; }
  .mr-title { font-size: 13px; font-weight: 700; margin-bottom: 4px; }
  .mr-meta { font-size: 11px; opacity: 0.75; margin-bottom: 8px; }
  .actions { display: flex; gap: 6px; flex-wrap: wrap; align-items: center; }
  .badge { font-size: 10px; padding: 1px 6px; border-radius: 999px; font-weight: 600; background: rgba(128,128,128,0.18); vertical-align: middle; margin-left: 4px; }
  .badge.issue { background: rgba(16,185,129,0.16); color: #10b981; }
  .badge.ci-success { background: rgba(16,185,129,0.18); color: #10b981; }
  .badge.ci-failed { background: rgba(239,68,68,0.18); color: #ef4444; }
  .badge.ci-running { background: rgba(245,158,11,0.18); color: #f59e0b; }
  .err { border: 1px solid rgba(239,68,68,0.4); background: rgba(239,68,68,0.12); padding: 10px 12px; border-radius: 10px; font-size: 12px; margin-bottom: 8px; }
  .empty { font-size: 12px; opacity: 0.65; padding: 6px 2px; }
  a { color: #fc6d26; text-decoration: none; font-size: 12px; font-weight: 600; padding: 4px 6px; }
</style>
</head>
<body>
  <div class="header">
    <div>
      <div class="title">GitLab</div>
      <div class="meta" id="updated">Loading…</div>
    </div>
    <button id="refresh" type="button">Refresh</button>
  </div>
  <div id="status-err"></div>
  <input id="gl-search" class="search" type="search" placeholder="Filter by project, title, author, branch, milestone…"/>
  <div id="gl-list"></div>
<script>
  function esc(s) {
    return String(s ?? '').replace(/&/g, '&amp;').replace(/</g, '&lt;').replace(/>/g, '&gt;').replace(/"/g, '&quot;').replace(/'/g, '&#39;');
  }
  function safeUrl(u) {
    return (typeof u === 'string' && /^https?:\\/\\//i.test(u)) ? u : '';
  }
  function sendToChat(text) {
    if (window._mcpApp) {
      window._mcpApp.sendMessage(text).catch(err => showErr('Failed to send message: ' + err));
    }
  }
  function showErr(msg) {
    const el = document.getElementById('status-err');
    if (el) el.innerHTML = msg ? '<div class="err">' + esc(msg) + '</div>' : '';
  }
  let activeTab = 'review';
  let activeState = 'opened';
  let filterText = '';
  let lastData = null;
  function matchesFilter(obj) {
    if (!filterText) return true;
    const q = filterText.toLowerCase();
    return [obj.title, obj.project, obj.ref, obj.author, obj.source, obj.target, obj.wf, obj.milestone].join(' ').toLowerCase().includes(q);
  }
  function renderMrs(title, items) {
    let html = '<div class="section">' + esc(title) + ' (' + items.length + ')</div>';
    if (!items.length) return html + '<div class="empty">Empty</div>';
    items.forEach(m => {
      const mIss = (m.title || '').match(/#(\\d+)/);
      const issTag = mIss ? ' <span class="badge">#' + mIss[1] + '</span>' : '';
      const conflictTag = m.conflicts ? ' <span class="badge ci-failed">Conflicts</span>' : '';
      const ciCls = m.pipeline === 'success' ? 'ci-success' : (m.pipeline === 'failed' ? 'ci-failed' : (m.pipeline ? 'ci-running' : ''));
      const pipe = m.pipeline ? ' <span class="badge ' + ciCls + '">CI: ' + esc(m.pipeline) + '</span>' : '';
      const ref = m.project || (m.iid != null ? '!' + m.iid : 'MR');
      const url = safeUrl(m.url);
      html += '<div class="card">';
      html += '<div class="mr-title">' + esc(ref) + ' — ' + esc(m.title) + (m.draft ? ' [Draft]' : '') + issTag + conflictTag + '</div>';
      html += '<div class="mr-meta">@' + esc(m.author || '—') + ' · ' + esc(m.source) + ' → ' + esc(m.target) + pipe + '</div>';
      html += '<div class="actions"><button type="button" data-review-ref="' + esc(ref) + '" data-review-url="' + esc(url) + '">Review MR</button>';
      if (url) html += '<a href="' + esc(url) + '" target="_blank" rel="noopener noreferrer">Open ↗</a>';
      html += '</div></div>';
    });
    return html;
  }
  function renderList(data) {
    if (!data) return;
    const listRoot = document.getElementById('gl-list');
    const searchEl = document.getElementById('gl-search');
    if (data.error) {
      showErr(data.error);
      if (searchEl) searchEl.style.display = 'none';
      listRoot.innerHTML = '';
      return;
    }
    showErr('');
    if (searchEl) searchEl.style.display = '';
    const rList = (data.reviewMrs || []).filter(matchesFilter);
    const mList = (data.myMrs || []).filter(matchesFilter);
    const iList = (data.myIssues || []).filter(matchesFilter);
    let html = '<div class="tabs">';
    html += '<button type="button" class="tab ' + (activeState === 'opened' ? 'active' : '') + '" data-state="opened">Open</button>';
    html += '<button type="button" class="tab ' + (activeState === 'closed' ? 'active' : '') + '" data-state="closed">Closed</button>';
    html += '</div><div class="tabs">';
    html += '<button type="button" class="tab ' + (activeTab === 'review' ? 'active' : '') + '" data-tab="review">Reviews (' + rList.length + ')</button>';
    html += '<button type="button" class="tab ' + (activeTab === 'mine' ? 'active' : '') + '" data-tab="mine">My MRs (' + mList.length + ')</button>';
    html += '<button type="button" class="tab ' + (activeTab === 'issues' ? 'active' : '') + '" data-tab="issues">Issues (' + iList.length + ')</button>';
    html += '</div>';
    if (activeTab === 'review') {
      html += renderMrs('Awaiting my review', rList);
    } else if (activeTab === 'mine') {
      html += renderMrs('Assigned to me', mList);
    } else {
      html += '<div class="section">Assigned issues (' + iList.length + ')</div>';
      if (!iList.length) {
        html += '<div class="empty">Empty</div>';
      } else {
        iList.forEach(it => {
          const ref = it.ref || 'Issue';
          const url = safeUrl(it.url);
          const msTag = it.milestone ? ' <span class="badge">' + esc(it.milestone) + '</span>' : '';
          html += '<div class="card issue"><div class="mr-title">' + esc(ref) + ' — ' + esc(it.title) + (it.wf ? ' <span class="badge issue">' + esc(it.wf) + '</span>' : '') + msTag + '</div>';
          html += '<div class="actions"><button type="button" data-status-ref="' + esc(ref) + '" data-status-url="' + esc(url) + '">Update status</button>';
          if (url) html += '<a href="' + esc(url) + '" target="_blank" rel="noopener noreferrer">Open ↗</a>';
          html += '</div></div>';
        });
      }
    }
    listRoot.innerHTML = html;
    listRoot.querySelectorAll('button[data-state]').forEach(btn => {
      btn.addEventListener('click', () => { activeState = btn.getAttribute('data-state'); callStatus(); });
    });
    listRoot.querySelectorAll('button[data-tab]').forEach(btn => {
      btn.addEventListener('click', () => { activeTab = btn.getAttribute('data-tab'); renderList(lastData); });
    });
    listRoot.querySelectorAll('button[data-review-ref]').forEach(btn => {
      btn.addEventListener('click', () => {
        const u = btn.getAttribute('data-review-url');
        const loc = u ? ' (' + u + ')' : '';
        sendToChat('Use gitlab-mr-reviewer to review MR ' + btn.getAttribute('data-review-ref') + loc + '. Return a structured verdict and draft comment without auto-merging.');
      });
    });
    listRoot.querySelectorAll('button[data-status-ref]').forEach(btn => {
      btn.addEventListener('click', () => {
        const u = btn.getAttribute('data-status-url');
        const loc = u ? ' (' + u + ')' : '';
        sendToChat('Update the status label or milestone for issue ' + btn.getAttribute('data-status-ref') + loc + ' — ask me for the target value first.');
      });
    });
  }
  function render(data) {
    if (!data) return;
    lastData = data;
    document.getElementById('updated').textContent = (data.gitlabUrl || '') + ' · ' + (data.updatedAt || '—');
    renderList(data);
  }
  function callStatus() {
    const btn = document.getElementById('refresh');
    if (btn) { btn.disabled = true; btn.textContent = 'Loading…'; }
    if (window._mcpApp) {
      window._mcpApp.callTool('get_gitlab_inbox', { state: activeState })
        .then(data => { if (data) render(data); })
        .catch(err => showErr('Refresh failed: ' + err))
        .finally(() => { if (btn) { btn.disabled = false; btn.textContent = 'Refresh'; } });
    } else if (btn) {
      btn.disabled = false;
      btn.textContent = 'Refresh';
    }
  }
  document.getElementById('gl-search').addEventListener('input', (e) => {
    filterText = e.target.value;
    renderList(lastData);
  });
  document.getElementById('refresh').addEventListener('click', callStatus);
  if (typeof INITIAL_DATA !== 'undefined') render(INITIAL_DATA);
  if (window.createMcpApp) {
    window.createMcpApp({ name: 'GitLab', version: '1.0.0' }, { onResult: render })
      .then(app => { window._mcpApp = app; })
      .catch(err => showErr('Host connection error: ' + err));
  }
</script>
</body>
</html>
"""


@mcp.resource(APP_URI, name="GitLab Inbox app", mime_type="text/html;profile=mcp-app", meta={"ui": {"prefersBorder": False}})
def app_html() -> str:
    bridge_path = Path(__file__).with_name("bridge.bundle.js")
    bridge_js = bridge_path.read_text(encoding="utf-8") if bridge_path.exists() else ""
    initial_json = json.dumps(_fetch_inbox(), ensure_ascii=False).replace("</", "<\\/").replace("<!--", "<\\!--")
    return HTML.replace(
        "<script>",
        f"<script>{bridge_js}</script>\n<script>\n  const INITIAL_DATA = {initial_json};\n",
        1,
    )


if __name__ == "__main__":
    mcp.run()
