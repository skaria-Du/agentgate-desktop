# AgentGate Desktop

Review an agent's proposed action before it runs. This Windows-first demo uses one action: creating a mock GitHub issue in a local SQLite database.

![AgentGate review window showing a duplicate mock request](docs/approval-demo.png)

## Run

Install Python 3.10+ with Tcl/Tk. On Windows, double-click `START_WINDOWS.bat` or run `py -3 -m agentgate` from this folder. On Linux or macOS, use `python3 -m agentgate` with Tk installed.

The interface is in Simplified Chinese. Click **新建演示请求** to add a request, then review the target, title and body. Approve it once or reject it. Requests expire after 90 seconds. **执行记录与审计** lists requests from recent audit events. Select a row to see the full request ID, its timeline and outcome. Only an executed request with a matching mock issue shows its issue number. Use **复制为新请求** on an expired mock request to reuse its title and body without reopening the original. Submit the same content again to see the duplicate warning. For a revised body with the same agent, title and target, **查看正文改动** opens a read-only comparison. **查看所选请求的审计** opens that request’s complete timeline directly from the queue.

The demo saves the database and theme in the current directory. Pass `--db test.sqlite` to keep a separate run.

## Blind review

Open **盲审复盘** to reconsider up to 12 closed mock requests from the latest 100, in submission order. Choose what you would do, skip, or revisit a card using the selector. The same local check used by the audit window filters both cards and earlier examples. Excluded records are counted separately from cards you skip. The comparison uses only the most recent eligible human decision recorded **before submission** for the same agent, action, repository and title. The earlier outcome stays hidden.

**揭晓本轮** compares your choices with the original decisions and shows elapsed audit times, not how long someone spent reading. Expired cases are separate, never refusals. **只练分歧** starts another round with only opposite human decisions. Agreement is not a correctness score. Practice reads a snapshot and forgets answers on exit. The regular queue still expires on its own clock.

### Windows check: retry without changing the decision

In PowerShell, run these commands from the repository root. The new file name keeps both the database and theme settings separate from your usual session.

```powershell
$db = Join-Path $env:TEMP "agentgate-$([guid]::NewGuid()).sqlite"
.\START_WINDOWS.bat --db "$db"
```

1. Click **新建演示请求**, then **提交待审**. Click **拒绝** before the request expires.
2. Maximize the main window and open **盲审复盘**. The queue should disappear. Check that the card shows neither the request ID nor the original decision.
3. Choose **倾向允许**, then **揭晓本轮**. Look for **本次更宽 1**. Click **只练分歧 (1)** and check that the original decision is hidden again.
4. Press Esc. The main window should return maximized. Open **执行记录与审计** and confirm the request still shows **已拒绝 · 未执行** with no mock issue number.

## What approval covers

The loopback interface lets the mock agent submit a request and check its status. It has no approval endpoint. The desktop app checks the reviewed request's digest, expiry and status, then writes the mock issue and consumes the approval in one transaction. Warnings never approve or reject on your behalf.

**查看所选请求的审计** compares the stored request digest, audit events, and any linked mock issue without changing the request. A match means those local records agree. It does not authenticate the operator or prove that the database is unchanged.

This demo never writes to GitHub or stores real credentials. It does not isolate an agent that can access the same desktop, user files or processes. Use synthetic data only.

## Next design questions

- **Risk preview:** Explain why an action needs review without changing enforcement. Reading sensitive data can require review, and undoing a write does not recall notifications.
- **Rule changes:** Show an exact policy diff for independent review under the old rules. A proposed rule must not approve itself.

Neither feature grants permissions today. The demo continues to support only the local mock issue action.

## Tests

From the repository root:

```powershell
py -3 -m unittest discover -s tests -v
py -3 -m agentgate --demo
```

Use `python3` instead of `py -3` on Linux or macOS. The CLI demo uses a temporary database. Automated tests were run on Linux; the screenshot is from a Linux/Tk smoke test, not a Windows run.

Design references: [OWASP transaction authorization](https://cheatsheetseries.owasp.org/cheatsheets/Transaction_Authorization_Cheat_Sheet.html), [Clawvisor](https://github.com/clawvisor/clawvisor), [Infisical Agent Vault](https://github.com/infisical/agent-vault), and [Apple HIG](https://developer.apple.com/design/human-interface-guidelines/).
