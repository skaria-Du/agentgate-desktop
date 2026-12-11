"""Explainable advisory only; cannot approve, reject or carry credentials."""
from .core import ACTION, REPO


def recommend(item, history, now):
    if item["state"] != "pending" or item["expires"] <= now:
        return "closed", "无需决定", "这张授权单已经关闭或过期，不会再次执行。"
    if (item["op"], item["repo"]) != (ACTION, REPO):
        return "reject", "建议拒绝", "动作或目标不在模拟工具的固定范围内。"
    # Compare only this agent's older requests in the same scope. Nonces are intentionally excluded.
    scope = ("agent", "op", "repo")
    older = [p for p in history if p["id"] != item["id"]
             and p["expires"] <= item["expires"] and all(p[k] == item[k] for k in scope)]
    closed = [p for p in older if p["state"] in {"executed", "denied"}]
    for p in closed:
        if (p["title"], p["body"]) == (item["title"], item["body"]):
            if p["state"] == "executed":
                return "reject", "建议拒绝", f"同样的标题和正文此前已执行（{p['id'][:8]}）。再批准会重复写入。"
            return "reject", "建议拒绝", f"同样的标题和正文此前已被拒绝（{p['id'][:8]}）。理由未变前，不建议重批。"
    for p in closed:
        if p["title"] == item["title"] and p["body"] != item["body"]:
            return "review", "建议仔细核对", f"与请求 {p['id'][:8]} 同标题，但正文变了。不要沿用上一单的判断。"
    return "review", "需要人工确认", "近期记录未发现重复，但规则无法判断这是不是你的本意。请核对目标、标题和正文。"
