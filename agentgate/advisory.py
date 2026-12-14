"""Explainable advisory only; cannot approve, reject or carry credentials."""
from difflib import unified_diff

from .core import ACTION, REPO


def matching_request(item, history):
    """Find the request behind a duplicate or changed-body warning."""
    changed = None
    seen_current = False
    scope = ("agent", "op", "repo", "title")
    for prior in history:
        if prior["id"] == item["id"]:
            seen_current = True
            continue
        # Inbox order is newest first; only rows after this request can win a tie.
        if (prior["expires"] > item["expires"]
                or (prior["expires"] == item["expires"] and not seen_current)
                or prior["state"] not in {"executed", "denied"}
                or any(prior[key] != item[key] for key in scope)):
            continue
        if prior["body"] == item["body"]:
            return prior
        if changed is None:
            changed = prior
    return changed


def assessment(item, history, now):
    if item["state"] != "pending" or item["expires"] <= now:
        return "closed", "无需决定", "这张授权单已经关闭或过期，不会再次执行。", None
    if (item["op"], item["repo"]) != (ACTION, REPO):
        return "reject", "建议拒绝", "动作或目标不在模拟工具的固定范围内。", None
    prior = matching_request(item, history)
    if prior is None:
        return "review", "需要人工确认", "近期记录未发现重复，但规则无法判断这是不是你的本意。请核对目标、标题和正文。", None
    short = prior["id"][:8]
    if prior["body"] != item["body"]:
        return "review", "建议仔细核对", f"与请求 {short} 同标题，但正文变了。不要沿用上一单的判断。", prior
    if prior["state"] == "executed":
        return "reject", "建议拒绝", f"同样的标题和正文此前已执行（{short}）。再批准会重复写入。", None
    return "reject", "建议拒绝", f"同样的标题和正文此前已被拒绝（{short}）。理由未变前，不建议重批。", None


def recommend(item, history, now):
    return assessment(item, history, now)[:3]


def body_diff(old, new):
    """Render differences without normalizing whitespace or Unicode."""
    def describe(text, index):
        return f"{text[index]!r} (U+{ord(text[index]):04X})" if index < len(text) else "正文结束"

    def visible_lines(text):
        return [repr(line) for line in text.splitlines(keepends=True)]

    if old == new:
        return "正文相同。"
    offset = next((i for i, (a, b) in enumerate(zip(old, new)) if a != b), min(len(old), len(new)))
    first = f"第 {offset + 1} 个字符起有差异：{describe(old, offset)} → {describe(new, offset)}"
    lines = unified_diff(visible_lines(old), visible_lines(new), "旧正文", "新正文", n=2, lineterm="")
    return "\n".join([first, "", *lines])
