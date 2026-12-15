# AgentGate Desktop

Review an agent's proposed action before it runs. This Windows-first demo uses one action: creating a mock GitHub issue in a local SQLite database.

![AgentGate review window showing a duplicate mock request](docs/approval-demo.png)

## Run

Install Python 3.10+ with Tcl/Tk. On Windows, double-click `START_WINDOWS.bat` or run `py -3 -m agentgate` from this folder. On Linux or macOS, use `python3 -m agentgate` with Tk installed.

The interface is in Simplified Chinese. Click **新建演示请求** to add a request, then review the target, title and body. Approve it once or reject it. Requests expire after 90 seconds. **执行记录与审计** lists distinct requests, 25 per page; use **载入最新** to restart from the newest requests. Select a row to see the full request ID, its timeline and outcome. Only an executed request with a matching mock issue shows its issue number. Use **复制为新请求** on an expired mock request to reuse its title and body without reopening the original. Submit the same content again to see the duplicate warning. For a revised body with the same agent, title and target, **查看正文改动** opens a read-only comparison. **查看所选请求的审计** opens that request’s complete timeline directly from the queue.

Search the recent queue by title or request ID (**Ctrl+F**), filter by state, and choose newest, oldest, or upcoming deadline order. **最早到期** selects the first visible live request without approving it. Use **F5** to refresh the queue and **F6** to move between the queue and the review text. The queue shows up to 100 recent requests; the pending count is for those loaded requests, not the filtered view.

The composer shows character limits and can preview the exact title and body locally before you submit. Open **模拟 Issue 库** to inspect the latest 50 mock issues by title or exact number (such as `#2`).

The demo saves the database and theme in the current directory. Pass `--db test.sqlite` to keep a separate run.

## What approval covers

The loopback interface lets the mock agent submit a request and check its status. It has no approval endpoint. The desktop app checks the reviewed request's digest, expiry and status, then writes the mock issue and consumes the approval in one transaction. Warnings never approve or reject on your behalf.

This demo never writes to GitHub or stores real credentials. It does not isolate an agent that can access the same desktop, user files or processes. Use synthetic data only.

## Tests

From the repository root:

```powershell
py -3 -m unittest discover -s tests -v
py -3 -m agentgate --demo
```

Use `python3` instead of `py -3` on Linux or macOS. The CLI demo uses a temporary database. Automated tests were run on Linux; the screenshot is from a Linux/Tk smoke test, not a Windows run.

Design references: [OWASP transaction authorization](https://cheatsheetseries.owasp.org/cheatsheets/Transaction_Authorization_Cheat_Sheet.html), [Clawvisor](https://github.com/clawvisor/clawvisor), [Infisical Agent Vault](https://github.com/infisical/agent-vault), and [Apple HIG](https://developer.apple.com/design/human-interface-guidelines/).
