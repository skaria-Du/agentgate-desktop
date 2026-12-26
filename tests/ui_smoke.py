"""Exercise actual Tk widgets on an available display, outside headless unittest."""
import argparse
import sqlite3
import tempfile
import time
import tkinter as tk
from tkinter import ttk
from pathlib import Path
from unittest.mock import patch

from agentgate.appearance import STYLES, get_theme
from agentgate.api import call, start
from agentgate.core import Gate, GateError, TTL
from agentgate.fixtures import payload
from agentgate.ui import Desk


def children(widget):
    for child in widget.winfo_children():
        yield child
        yield from children(child)


def button(widget, label):
    return next(x for x in children(widget) if isinstance(x, ttk.Button) and x.cget("text") == label)


def check_similar_titles(root, desk, gate, send):
    # The sidebar may elide the suffix; review must follow the request ID, not the label.
    prefix = "同一份项目的交付说明：" + "相同的标题开头" * 9
    requests = {}
    for suffix in ("甲", "乙"):
        title, body = prefix + suffix, f"第一行。\n仅用于版本{suffix}。\n"
        code, result = send("/v1/requests", payload(title, body))
        assert code == 202, result
        requests[result["id"]] = (title, body)

    def expect_details(rid):
        title, body = requests[rid]
        rendered = desk.details.get("1.0", "end-1c")
        assert title in rendered and body in rendered, rendered
        assert all(t not in rendered and b not in rendered
                   for other, (t, b) in requests.items() if other != rid), rendered

    first, second = requests
    desk.refresh(first)
    root.update()
    assert desk.queue.item(first, 'text') == desk.queue.item(second, 'text')
    for rid in (second, first, second):
        desk.queue.selection_set(rid)
        root.update()
        expect_details(rid)

    # A new arrival rebuilds the queue. Keep the same selection and full detail text.
    code, result = send("/v1/requests", payload("另一份请求", "不应替换选中的版本。"))
    assert code == 202, result
    before = gate.audit()
    desk.refresh()
    root.update()
    assert desk.queue.selection() == (second,)
    expect_details(second)
    assert desk.details.cget("state") == "disabled"
    assert gate.audit() == before
    assert all(gate.status("mock-agent", rid)["state"] == "pending" for rid in requests)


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
            expected_onscreen = [desk.summary_title, desk.badge, desk.details, desk.allow, desk.deny,
                                 desk.search_entry, desk.next_due, desk.queue, desk.clear_button]
            hidden = [(str(w), w.winfo_width(), w.winfo_height(), w.winfo_ismapped())
                      for w in expected_onscreen if w.winfo_width() <= 30 or not w.winfo_ismapped()]
            assert not hidden, hidden
            assert desk.queue.winfo_height() >= 68, (desk.queue.winfo_height(), root.winfo_geometry(), root.tk.call("tk", "scaling"))
            assert desk.clear_button.winfo_width() >= desk.clear_button.winfo_reqwidth()
            assert desk.search_entry.winfo_width() >= 80
            root.focus_force()
            desk._focus_search()
            root.update()
            assert root.focus_get() is desk.search_entry
            desk._switch_review_focus()
            root.update()
            assert root.focus_get() is desk.queue
            desk._switch_review_focus()
            root.update()
            assert root.focus_get() is desk.details
            assert desk.allow.instate(["disabled"])
            assert desk.request_audit_btn.instate(["disabled"])
            button(root, "执行记录与审计").invoke()
            root.update()
            empty_audit = next(w for w in root.winfo_children() if isinstance(w, tk.Toplevel))
            assert button(empty_audit, "复制请求 ID").instate(["disabled"])
            empty_audit.destroy()
            button(root, "＋ 新建演示请求").invoke()
            root.update()
            composer = desk.compose_window
            entry = next(w for w in children(composer) if isinstance(w, ttk.Entry))
            editor = next(w for w in children(composer) if isinstance(w, tk.Text))
            labels = [w for w in children(composer) if isinstance(w, tk.Label)]
            original_title = entry.get()
            entry.delete(0, "end")
            entry.insert(0, "长" * 101)
            assert any(w.cget("text") == "101/100" for w in labels)
            button(composer, "提交待审").invoke()
            assert not gate.audit()
            entry.delete(0, "end")
            entry.insert(0, original_title)
            assert any(w.cget("text") == f"{len(original_title)}/100" for w in labels)
            button(composer, "本地预览").invoke()
            root.update()
            preview = next(w for w in root.winfo_children() if isinstance(w, tk.Toplevel) and w.title() == "本地预览")
            preview_text = next(w for w in children(preview) if isinstance(w, tk.Text))
            assert preview_text.cget("state") == "disabled"
            assert preview_text.get("1.0", "end-1c").endswith(editor.get("1.0", "end-1c"))
            assert not gate.audit() and not gate.issues()
            button(preview, "关闭").invoke()
            root.update()
            assert root.grab_current() is composer
            desk.queue_query.set("无匹配")
            button(desk.compose_window, "提交待审").invoke()
            root.update()
            first_request = desk.snapshot
            first = first_request["id"]
            assert desk.queue_query.get() == "" and desk.queue.selection() == (first,)
            assert "这条 Issue" in desk.details.get("1.0", "end") and gate.issues() == []
            rid = send("/v1/requests", payload("第二份", "其他请求不能把第一份挤走。\n第二行。\n"))[1]["id"]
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

            status = desk.status.get()
            assert desk.items[rid]["state"] == "pending" and desk.counter.cget("text") == "1 待审"
            desk.queue_filter.set("已执行")
            desk._queue_controls_changed()
            assert rid not in desk.ids and desk.snapshot["id"] == first
            deadline = desk.items[rid]["expires"]
            with patch.object(gate, "inbox", wraps=gate.inbox) as read_queue, patch.object(root, "after"):
                now[0] = deadline - 0.01
                desk.tick()
                read_queue.assert_not_called()
                now[0] = deadline
                desk.tick()
                desk.tick()
                read_queue.assert_called_once()
            assert desk.queue.selection() == (first,) and desk.snapshot["state"] == "executed"
            assert desk.status.get() == status and desk.counter.cget("text") == "0 待审"
            assert rid not in desk.ids and desk.items[rid]["state"] == "expired"
            desk.queue_filter.set("全部状态")
            desk._queue_controls_changed()
            assert desk.queue.item(rid, "text").startswith("已过期")
            receipt = gate.receipt(rid)
            assert receipt["state"] == "expired"
            assert [event["event"] for event in receipt["events"]] == ["requested", "expired"]
            assert len(gate.issues()) == 1

            desk.queue.selection_set(rid)
            root.update()
            assert "其他请求不能把第一份挤走。\n第二行。\n" in desk.details.get("1.0", "end-1c")
            assert desk.snapshot["id"] == rid and desk.snapshot["state"] == "expired"
            assert desk.allow.instate(["disabled"]) and desk.deny.instate(["disabled"])
            before_audit_check = gate.audit()
            desk.request_audit_btn.invoke()
            root.update()
            audit_window = next(w for w in root.winfo_children() if isinstance(w, tk.Toplevel))
            audit_reader = next(w for w in children(audit_window) if isinstance(w, tk.Text))
            audit_text = audit_reader.get("1.0", "end")
            audit_reader.focus_force()
            root.update()
            previous = audit_reader.tk_focusPrev()
            assert previous != audit_reader
            audit_reader.event_generate("<Shift-Tab>")
            root.update()
            assert root.focus_get() == previous, "Shift+Tab must leave a read-only view"
            assert audit_reader.get("1.0", "end") == audit_text
            assert rid in audit_text and first not in audit_text
            assert "本地核对：记录一致" in audit_text and gate.audit() == before_audit_check
            assert 0 <= audit_text.find("提交了请求") < audit_text.find("请求已过期")
            assert "创建模拟 Issue" not in audit_text
            button(audit_window, "关闭").invoke()
            # A blind round must not expose previous decisions or alter the real queue.
            changes = gate.db.total_changes
            button(root, "盲审复盘").invoke()
            root.update()
            lab = next(w for w in root.winfo_children() if isinstance(w, tk.Toplevel) and w.title() == "盲审复盘")
            card = next(w for w in children(lab) if isinstance(w, tk.Text))
            assert root.state() == "withdrawn" and card.cget("state") == "disabled"
            assert first_request["body"] in card.get("1.0", "end")
            assert first not in card.get("1.0", "end") and "原判" not in card.get("1.0", "end")
            button(lab, "倾向拒绝").invoke()
            assert "其他请求不能把第一份挤走" in card.get("1.0", "end") and "原判" not in card.get("1.0", "end")
            button(lab, "跳过").invoke()
            picker = next(w for w in children(lab) if isinstance(w, ttk.Combobox))
            assert "跳过" in picker.get()
            picker.current(0)
            picker.event_generate("<<ComboboxSelected>>")
            root.update()
            button(lab, "揭晓本轮").invoke()
            report = card.get("1.0", "end")
            assert first in report and "本次更严 1" in report and "到期未决 1" in report
            assert card.tag_ranges("result")
            assert card.tag_cget("result", "foreground") == desk.colors["ink"]
            assert card.cget("background") == desk.colors["tint"]
            button(lab, "只练分歧 (1)").invoke()
            assert first_request["body"] in card.get("1.0", "end") and "原判" not in card.get("1.0", "end")
            button(lab, "退出练习").invoke()
            root.update()
            assert root.state() != "withdrawn" and gate.db.total_changes == changes
            old = desk.snapshot
            assert desk.copy_retry.winfo_ismapped()
            audit_before_copy = gate.audit()
            desk.copy_retry.invoke()
            root.update()
            button(desk.compose_window, "取消").invoke()
            root.update()
            assert gate.audit() == audit_before_copy
            desk.copy_retry.invoke()
            root.update()
            composer = desk.compose_window
            title = next(w for w in children(composer) if isinstance(w, ttk.Entry))
            body = next(w for w in children(composer) if isinstance(w, tk.Text))
            assert title.get() == old["title"]
            assert body.get("1.0", "end-1c") == old["body"] and old["body"].endswith("\n")
            button(composer, "提交待审").invoke()
            root.update()
            copied = desk.snapshot
            assert copied["state"] == "pending" and copied["body"] == old["body"]
            assert all(copied[k] != old[k] for k in ("id", "nonce", "digest", "expires"))
            assert gate.status("mock-agent", rid)["state"] == "expired"
            assert not desk.copy_retry.winfo_ismapped() and len(gate.issues()) == 1
            desk.refresh(rid)
            desk.copy_retry.invoke()
            root.update()
            composer = desk.compose_window
            title = next(w for w in children(composer) if isinstance(w, ttk.Entry))
            body = next(w for w in children(composer) if isinstance(w, tk.Text))
            revised_title = "重新送审：更新标题"
            revised_body = "保留第一行。\n补写的一行。\n"
            title.delete(0, "end")
            title.insert(0, revised_title)
            body.delete("1.0", "end")
            body.insert("1.0", revised_body)
            button(composer, "提交待审").invoke()
            root.update()
            revised = desk.snapshot
            assert revised["state"] == "pending"
            assert (revised["title"], revised["body"]) == (revised_title, revised_body)
            assert len(gate.issues()) == 1
            original = next(i for i in gate.inbox() if i["id"] == rid)
            assert original == old, original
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
            before_filters = gate.audit()
            desk.queue_filter.set("待审")
            desk._queue_controls_changed()
            assert first not in desk.ids and desk.snapshot["id"] == duplicate
            assert desk.advice_heading.cget("text") == "建议拒绝"
            desk.queue_query.set("不存在的词")
            assert not desk.ids and desk.snapshot is None
            assert all(w.instate(["disabled"]) for w in (desk.allow, desk.deny, desk.metadata_btn, desk.request_audit_btn))
            desk.queue_query.set(duplicate.upper())
            assert desk.ids == (duplicate,) and desk.snapshot is None
            desk.next_due.invoke()
            assert desk.snapshot["id"] == duplicate
            with patch.object(desk.queue, "delete", wraps=desk.queue.delete) as delete:
                desk.manual_refresh()
                delete.assert_not_called()
            desk.queue_order.set("最早提交优先")
            desk._queue_controls_changed()
            assert desk.snapshot["id"] == duplicate
            desk.manual_refresh()
            assert desk.snapshot["id"] == duplicate and gate.audit() == before_filters and len(gate.issues()) == 1
            desk.queue_filter.set("全部状态")
            desk.queue_order.set("最新优先")
            desk.queue_query.set(duplicate)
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
                assert desk.queue_query.get() == duplicate and desk.clear_button.winfo_ismapped()
                assert desk.clear_button.winfo_width() >= desk.clear_button.winfo_reqwidth()
                assert desk.queue.winfo_height() >= 68, (desk.queue.winfo_height(), root.winfo_geometry(), root.tk.call("tk", "scaling"))
                assert len(gate.issues()) == 1
                root.geometry("1120x750+0+0")
                root.update()
                capture(f"{theme}-advice.png")
            desk.queue_query.set("")
            desk.queue.selection_set(duplicate)
            desk.deny.invoke()
            root.update()
            assert desk.snapshot["state"] == "denied" and not errors, errors
            assert not desk.copy_retry.winfo_ismapped()
            button(root, "执行记录与审计").invoke()
            root.update()
            audit = next(w for w in root.winfo_children()
                         if isinstance(w, tk.Toplevel) and w.title() == "执行记录与审计")
            listing = next(w for w in children(audit) if isinstance(w, ttk.Treeview))
            details = next(w for w in children(audit) if isinstance(w, tk.Text))
            for request, result, issue in ((first, "已模拟执行", True),
                                           (rid, "已过期", False),
                                           (duplicate, "已拒绝", False)):
                listing.selection_set(request)
                root.update()
                report = details.get("1.0", "end")
                assert request in report and result in report, report
                assert ("模拟 Issue #1" in report) == issue, report
                assert "发起者：mock-agent" in report and "目标：demo/agentgate" in report, report
                assert details.cget("state") == "disabled"
                copy_id = button(audit, "复制请求 ID")
                with patch.object(root, "clipboard_clear") as clear, patch.object(root, "clipboard_append") as put:
                    copy_id.invoke()
                    clear.assert_called_once_with()
                    put.assert_called_once_with(request)
                    assert copy_id.cget("text") == "已复制请求 ID"
            # A read error must not leave the previous request's outcome beside the new ID.
            before_failed_read = gate.audit()
            before_failed_changes = gate.db.total_changes
            for read_error in (sqlite3.OperationalError("database is locked"), GateError(404, "not_found")):
                listing.selection_set(first)
                root.update()
                assert "模拟 Issue #1" in details.get("1.0", "end")
                with patch.object(gate, "receipt", side_effect=read_error):
                    listing.selection_set(rid)
                    root.update()
                    report = details.get("1.0", "end")
                    assert rid in report and "暂无法读取回执" in report, report
                    assert first not in report and "模拟 Issue" not in report and "已模拟执行" not in report, report
                    assert details.cget("state") == "disabled" and not errors, errors
                    copy_id = button(audit, "复制请求 ID")
                    with patch.object(root, "clipboard_clear"), patch.object(root, "clipboard_append") as put:
                        copy_id.invoke()
                        put.assert_called_once_with(rid)
                button(audit, "载入最新").invoke()
                root.update()
                report = details.get("1.0", "end")
                assert listing.selection() == (rid,) and rid in report and "已过期" in report, report
                assert "暂无法读取回执" not in report and "模拟 Issue" not in report, report
            assert gate.audit() == before_failed_read and gate.db.total_changes == before_failed_changes
            copy_id = button(audit, "复制请求 ID")
            with patch.object(root, "clipboard_clear", side_effect=tk.TclError("busy")):
                copy_id.invoke()
                assert copy_id.cget("text") == "复制失败，点击重试"
            listing.selection_remove(*listing.selection())
            root.update()
            assert copy_id.instate(["disabled"])
            assert button(audit, "下一页").instate(["disabled"])
            audit.destroy()
            desk.refresh(revised["id"])
            with patch("agentgate.ui.messagebox.askyesno", return_value=True):
                desk.allow.invoke()
            root.update()
            assert desk.snapshot["state"] == "executed" and len(gate.issues()) == 2
            assert gate.status("mock-agent", rid)["state"] == "expired"
            assert gate.status("mock-agent", copied["id"])["state"] == "pending"
            written = next(i for i in gate.issues() if i["id"] == desk.snapshot["issue"])
            assert (written["title"], written["body"]) == (revised_title, revised_body)
            assert next(i for i in gate.inbox() if i["id"] == rid) == old
            before_library = gate.audit()
            button(root, "模拟 Issue 库").invoke()
            root.update()
            library = next(w for w in root.winfo_children() if isinstance(w, tk.Toplevel) and w.title() == "模拟 Issue 库")
            issue_search = next(w for w in children(library) if isinstance(w, ttk.Entry))
            issue_view = next(w for w in children(library) if isinstance(w, tk.Text))
            issue_list = next(w for w in children(library) if isinstance(w, ttk.Treeview))
            issue_search.insert(0, "#2")
            assert issue_list.get_children() == ("2",) and revised_body in issue_view.get("1.0", "end-1c")
            issue_search.delete(0, "end")
            issue_search.insert(0, "#999")
            assert not issue_list.get_children() and revised_body not in issue_view.get("1.0", "end-1c")
            library.destroy()
            assert gate.audit() == before_library
            revised = send("/v1/requests", payload(first_request["title"], first_request["body"] + "\n"))[1]["id"]
            desk.refresh(revised)
            root.update()
            # A deliberately inconsistent fixture must be diagnosed, never repaired on open.
            with gate.tx():
                gate.db.execute("UPDATE issues SET title = ? WHERE id = 1", ("Fixture discrepancy",))
            desk.refresh(first)
            root.update()
            before_check = gate.audit()
            saved_writes = gate.db.total_changes
            desk.request_audit_btn.invoke()
            root.update()
            mismatch = next(w for w in root.winfo_children()
                            if isinstance(w, tk.Toplevel) and w.title() == "单条请求审计")
            text = next(w for w in children(mismatch) if isinstance(w, tk.Text)).get("1.0", "end")
            assert "本地核对：记录不一致" in text and "模拟结果与请求不匹配" in text
            assert "Fixture discrepancy" not in text
            assert gate.audit() == before_check and gate.issues()[-1]["title"] == "Fixture discrepancy"
            assert gate.db.total_changes == saved_writes
            mismatch.destroy()
            button(root, "盲审复盘").invoke()
            root.update()
            lab = next(w for w in root.winfo_children() if isinstance(w, tk.Toplevel) and w.title() == "盲审复盘")
            assert any(isinstance(w, tk.Label) and "已排除 1 条异常记录" in w.cget("text") for w in children(lab))
            card = next(w for w in children(lab) if isinstance(w, tk.Text))
            assert "其他请求不能把第一份挤走" in card.get("1.0", "end")
            button(lab, "退出练习").invoke()
            root.update()
            assert gate.db.total_changes == saved_writes
            with patch("agentgate.ui.check_receipt", return_value={"status": "not_found"}):
                desk.request_audit_btn.invoke()
            root.update()
            unknown = next(w for w in root.winfo_children()
                           if isinstance(w, tk.Toplevel) and w.title() == "单条请求审计")
            unavailable = next(w for w in children(unknown) if isinstance(w, tk.Text)).get("1.0", "end")
            assert "本地核对：暂无法核对" in unavailable and "记录一致" not in unavailable
            unknown.destroy()
            with gate.tx():
                gate.db.execute("UPDATE issues SET title = ? WHERE id = 1", (first_request["title"],))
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
            assert gate.audit() == before and len(gate.issues()) == 2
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
            for n in range(26):
                old_id = gate.propose("mock-agent", payload(f"历史 {n}", "用于测试翻页"))["id"]
                gate.decide(old_id, next(i["digest"] for i in gate.inbox() if i["id"] == old_id), False)
            before_paging = gate.audit()
            changes_before_paging = gate.db.total_changes

            def failed_page():
                return patch("agentgate.ui.history_page", side_effect=sqlite3.OperationalError("busy"))

            with failed_page():
                desk.audit_dialog()
            root.update()
            history = next(w for w in root.winfo_children() if isinstance(w, tk.Toplevel) and w.title() == "执行记录与审计")
            rows = next(w for w in children(history) if isinstance(w, ttk.Treeview))

            def has_label(s):
                return any(isinstance(w, tk.Label) and w.cget("text") == s for w in children(history))

            assert not rows.get_children()
            assert has_label("暂无法读取列表，请点击「载入最新」重试。")
            assert all(button(history, s).instate(["disabled"]) for s in ("上一页", "下一页", "复制请求 ID"))
            button(history, "载入最新").invoke()
            root.update()
            page_one = rows.get_children()
            assert len(page_one) == 25 and has_label("第 1 页")
            selection = rows.selection()
            with failed_page():
                button(history, "下一页").invoke()
            root.update()
            assert has_label("列表未更新，保留当前页。请重试。") and has_label("第 1 页")
            assert rows.get_children() == page_one and rows.selection() == selection
            assert button(history, "上一页").instate(["disabled"])
            button(history, "下一页").invoke()
            page_two = rows.get_children()
            assert page_two and not set(page_one).intersection(page_two)
            assert has_label("第 2 页") and not has_label("列表未更新，保留当前页。请重试。")
            with failed_page():
                button(history, "载入最新").invoke()
            root.update()
            assert rows.get_children() == page_two and has_label("第 2 页")
            assert button(history, "上一页").instate(["!disabled"])
            assert button(history, "下一页").instate(["disabled"])
            root.update()
            assert rows.selection() == (page_two[0],)
            with patch.object(root, "clipboard_clear"), patch.object(root, "clipboard_append") as put:
                button(history, "复制请求 ID").invoke()
                put.assert_called_once_with(page_two[0])
            with failed_page():
                button(history, "上一页").invoke()
            root.update()
            assert rows.get_children() == page_two and rows.selection() == (page_two[0],)
            assert has_label("第 2 页") and has_label("列表未更新，保留当前页。请重试。")
            button(history, "上一页").invoke()
            root.update()
            assert rows.selection() == (page_one[0],)
            with patch.object(root, "clipboard_clear"), patch.object(root, "clipboard_append") as put:
                button(history, "复制请求 ID").invoke()
                put.assert_called_once_with(page_one[0])
            assert rows.get_children() == page_one and gate.audit() == before_paging and len(gate.issues()) == 2
            assert has_label("第 1 页") and button(history, "上一页").instate(["disabled"])
            assert gate.db.total_changes == changes_before_paging
            history.destroy()
            check_similar_titles(root, desk, gate, send)
            assert not errors, errors
        finally:
            root.destroy()
            server.shutdown()
            server.server_close()
            gate.close()
    print("Tk widgets: compose, stable selection, approval, no-default confirm, expiry, narrow layout, advice, three themes, settings persistence, expired request copy/edit, audit receipts and body comparison passed.")


if __name__ == "__main__":
    p = argparse.ArgumentParser()
    p.add_argument("--screenshots", type=Path)
    p.add_argument("--tk-scaling", type=float)
    opts = p.parse_args()
    smoke(opts.screenshots, opts.tk_scaling)
