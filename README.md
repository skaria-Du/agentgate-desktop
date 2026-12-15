# AgentGate Desktop

Review an agent's proposed action before it runs. This Windows-first demo uses one action: creating a mock GitHub issue in a local SQLite database.

![AgentGate review window showing a duplicate mock request](docs/approval-demo.png)

## Run

Install Python 3.10+ with Tcl/Tk. On Windows, double-click `START_WINDOWS.bat` or run `py -3 -m agentgate` from this folder. On Linux or macOS, use `python3 -m agentgate` with Tk installed.

The interface is in Simplified Chinese. Click **新建演示请求** to add a request, then review the target, title and body. Approve it once or reject it. Requests expire after 90 seconds. **执行记录与审计** lists requests from recent audit events. Select a row to see the full request ID, its timeline and outcome. Only an executed request with a matching mock issue shows its issue number. Use **复制为新请求** on an expired mock request to reuse its title and body without reopening the original. Submit the same content again to see the duplicate warning. For a revised body with the same agent, title and target, **查看正文改动** opens a read-only comparison. **查看所选请求的审计** opens that request’s complete timeline directly from the queue.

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

Use `python3` instead of `py -3` on Linux or macOS. The CLI demo uses a temporary database. [CI](.github/workflows/desktop-checks.yml) runs unit tests and mock scenarios on Windows and Linux, checks the Windows launcher in `--demo` mode, and exercises Tk widgets on Linux. The screenshot is from Linux. None of these checks substitutes for opening the desktop window on Windows.

For a Windows desktop check, extract a fresh copy and double-click `START_WINDOWS.bat` from File Explorer at your usual display scale. Use synthetic requests only:

1. Submit a request and approve it. Open **执行记录与审计** and check that only the executed request has a mock Issue number.
2. Submit a request with the same title and target with a different body. Open **查看正文改动**, then select another request and check the comparison closes.
3. Let a request expire. Open **查看所选请求的审计** and check that submission precedes expiry. Use **复制为新请求** and check that the copy starts pending while the original stays expired.

If you report a UI problem, include the Windows version, Python version, display scale, and the first step that failed.

Design references: [OWASP transaction authorization](https://cheatsheetseries.owasp.org/cheatsheets/Transaction_Authorization_Cheat_Sheet.html), [Clawvisor](https://github.com/clawvisor/clawvisor), [Infisical Agent Vault](https://github.com/infisical/agent-vault), and [Apple HIG](https://developer.apple.com/design/human-interface-guidelines/).
