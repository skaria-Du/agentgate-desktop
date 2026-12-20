# AgentGate Desktop

Review an agent's proposed action before it runs. This Windows-first demo uses one action: creating a mock GitHub issue in a local SQLite database.

![AgentGate review window showing a duplicate mock request](docs/approval-demo.png)

## Run

Use Python 3.10+ and run commands from the folder containing this README.

- **Try it in a terminal:** Run `py -3 -m agentgate --demo` on Windows or `python3 -m agentgate --demo` on Linux or macOS. No desktop or Tk is needed. Look for `"mock_only": true` and `"pass": true` for each scenario. The temporary requests will not appear in the desktop queue.
- **Review a request yourself:** With Tcl/Tk installed, double-click `START_WINDOWS.bat` on Windows, or run `py -3 -m agentgate`. On Linux or macOS, run `python3 -m agentgate` in a graphical session.

The interface is in Simplified Chinese. Click **新建演示请求** to add a request, then review the target, title and body. Approve it once or reject it. Requests expire after 90 seconds. **执行记录与审计** lists requests from recent audit events. Select a row to see the full request ID, its timeline and outcome. Use **复制请求 ID** to copy the selected ID for a bug report. Only an executed request with a matching mock issue shows its issue number. Use **复制为新请求** on an expired mock request to reuse its title and body without reopening the original. Submit the same content again to see the duplicate warning. For a revised body with the same agent, title and target, **查看正文改动** opens a read-only comparison. **查看所选请求的审计** opens that request’s complete timeline directly from the queue.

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
