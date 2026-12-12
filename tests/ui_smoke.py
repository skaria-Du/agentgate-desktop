"""Exercise actual Tk widgets on an available display, outside headless unittest."""
import argparse
import tempfile
import time
import tkinter as tk
from tkinter import ttk
from pathlib import Path
from unittest.mock import patch

from agentgate.appearance import STYLES, get_theme
from agentgate.api import call, start
from agentgate.core import Gate, TTL
from agentgate.fixtures import payload
from agentgate.ui import Desk


def children(widget):
    for child in widget.winfo_children():
        yield child
        yield from children(child)


def button(widget, label):
    return next(x for x in children(widget) if isinstance(x, ttk.Button) and x.cget("text") == label)


def smoke(screenshots=None, scale=None):
    root = tk.Tk()
    if scale:
        root.tk.call("tk", "scaling", scale)
    errors = []

    def record_callback_error(_exc_type, error, _traceback):
        errors.append(str(error))

    root.report_callback_exception = record_callback_error

    def capture(name):
        if screenshots:
            from PIL import ImageGrab
            screenshots.mkdir(exist_ok=True, parents=True)
            root.update_idletasks()
            root.update()
            x, y = root.winfo_rootx(), root.winfo_rooty()
            size = root.winfo_width(), root.winfo_height()
            ImageGrab.grab(bbox=(x, y, x + size[0], y + size[1])).save(screenshots / name)

    with tempfile.TemporaryDirectory() as d:
        now = [time.time()]
        gate = Gate(Path(d) / "ui.sqlite", clock=lambda: now[0])
        server, keys = start(gate)
        try:
            def send(path, data=None):
                return call(server.server_port, keys["mock-agent"], path, data)

            prefs = Path(d) / "appearance.json"
            desk = Desk(root, gate, send, prefs)
            root.update()
            root.geometry("900x620+0+0")
            root.update()
            expected_onscreen = [desk.summary_title, desk.badge, desk.details, desk.allow, desk.deny]
            hidden = [(str(w), w.winfo_width(), w.winfo_height(), w.winfo_ismapped())
                      for w in expected_onscreen if w.winfo_width() <= 30 or not w.winfo_ismapped()]
            assert not hidden, hidden
            assert desk.allow.instate(["disabled"])
            button(root, "＋ 新建演示请求").invoke()
            root.update()
            button(desk.compose_window, "提交待审").invoke()
            root.update()
            first_request = desk.snapshot
            first = first_request["id"]
            assert "这条 Issue" in desk.details.get("1.0", "end") and gate.issues() == []
            rid = send("/v1/requests", payload("第二份", "其他请求不能把第一份挤走。"))[1]["id"]
            desk.refresh()
            root.update()
            assert desk.snapshot["id"] == first and first != rid
            root.geometry("1120x750+0+0")
            root.update()
            capture("approval.png")
            with patch("agentgate.ui.messagebox.askyesno", return_value=True) as confirm:
                desk.allow.invoke()
            assert confirm.call_args.kwargs["default"] == "no"
            root.update()
            assert desk.snapshot["state"] == "executed" and len(gate.issues()) == 1
            desk.queue.selection_set(rid)
            root.update()
            assert desk.details.get("1.0", "end").strip().endswith("其他请求不能把第一份挤走。")
            now[0] += TTL
            desk.tick()
            root.update()
            assert desk.snapshot["id"] == rid and desk.snapshot["state"] == "expired"
            assert desk.allow.instate(["disabled"]) and desk.deny.instate(["disabled"])
            long_body = ("用于验证滚动和最后一行不会被省略。\n" * 84) + "完整正文终点"
            third = send("/v1/requests", payload("长正文审阅", long_body))[1]["id"]
            desk.refresh(third)
            root.geometry("900x620+0+0")
            root.update()
            assert desk.details.get("1.0", "end-1c").endswith("完整正文终点")
            desk.details.yview_moveto(1.0)
            root.update()
            assert desk.details.yview()[0] > 0 and desk.allow.winfo_ismapped()
            duplicate = send("/v1/requests", payload(first_request["title"], first_request["body"]))[1]["id"]
            desk.refresh(duplicate)
            root.update()
            assert desk.advice_heading.cget("text") == "建议拒绝"
            assert desk.allow.cget("text") == "仍允许一次" and desk.deny.cget("style") == "Allow.TButton"
            assert desk.snapshot["state"] == "pending" and len(gate.issues()) == 1
            for theme in ("graphite", "paper-green", "paper"):
                button(root, "设置 · 外观").invoke()
                root.update()
                settings = next(w for w in root.winfo_children() if isinstance(w, tk.Toplevel))
                picker = next(w for w in children(settings) if isinstance(w, ttk.Combobox))
                picker.set(STYLES[theme])
                button(settings, "应用外观").invoke()
                root.update()
                assert desk.theme == get_theme(prefs) == theme
                assert desk.snapshot["id"] == duplicate and desk.advice_heading.cget("text") == "建议拒绝"
                assert len(gate.issues()) == 1
                root.geometry("1120x750+0+0")
                root.update()
                capture(f"{theme}-advice.png")
            desk.queue.selection_set(duplicate)
            desk.deny.invoke()
            root.update()
            assert desk.snapshot["state"] == "denied" and not errors, errors
            revised = send("/v1/requests", payload(first_request["title"], first_request["body"] + "\n"))[1]["id"]
            desk.refresh(revised)
            root.update()
            before = gate.audit()
            expected_digest = desk.snapshot["digest"]
            assert desk.compare.winfo_ismapped()
            desk.compare.invoke()
            root.update()
            compare = next(w for w in root.winfo_children()
                           if isinstance(w, tk.Toplevel) and w.title() == "正文改动")
            view = next(w for w in children(compare) if isinstance(w, tk.Text))
            diff = view.get("1.0", "end")
            assert all(part in diff for part in (duplicate, revised, "U+000A")), diff
            assert view.cget("state") == "disabled"
            button(compare, "关闭").invoke()
            root.update()
            assert desk.snapshot["id"] == revised and desk.snapshot["digest"] == expected_digest
            assert gate.audit() == before and len(gate.issues()) == 1
            desk.compare.invoke()
            root.update()
            still_open = desk.compare_window
            desk.compare.invoke()
            assert desk.compare_window is still_open
            desk.queue.selection_set(first)
            root.update()
            assert not still_open.winfo_exists() and desk.snapshot["id"] == first
            desk.queue.selection_set(revised)
            root.update()
            desk.compare.invoke()
            root.update()
            before_expiry = desk.compare_window
            assert before_expiry.winfo_exists()
            now[0] += TTL
            desk.tick()
            root.update()
            assert not before_expiry.winfo_exists()
            assert not desk.compare.winfo_ismapped() and desk.allow.instate(["disabled"])
            assert not errors, errors
        finally:
            root.destroy()
            server.shutdown()
            server.server_close()
            gate.close()
    print("Tk widgets: compose, stable selection, approval, no-default confirm, expiry, narrow layout, advice, three themes and settings persistence passed.")


if __name__ == "__main__":
    p = argparse.ArgumentParser()
    p.add_argument("--screenshots", type=Path)
    p.add_argument("--tk-scaling", type=float)
    opts = p.parse_args()
    smoke(opts.screenshots, opts.tk_scaling)
