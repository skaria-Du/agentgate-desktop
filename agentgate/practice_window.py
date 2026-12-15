"""One private round; decisions here live only as long as this window."""
import sqlite3
import tkinter as tk
from tkinter import messagebox, ttk

from .advisory import body_diff
from .core import ACTION, REPO
from .practice import load_cases, recap


LABEL = {"executed": "允许", "denied": "拒绝", None: "跳过", "expired": "过期未决"}


def open_practice(desk):
    try:
        cases, skipped = load_cases(desk.gate)
    except sqlite3.Error:
        messagebox.showerror("盲审复盘", "本机历史暂不可读，未开始练习。", parent=desk.root)
        return
    colors = desk.colors
    w = tk.Toplevel(desk.root)
    w.title("盲审复盘")
    w.geometry("800x570")
    w.minsize(630, 420)
    w.configure(bg=colors["paper"], padx=18, pady=14)
    header = tk.Frame(w, bg=colors["paper"])
    header.pack(fill="x")
    heading = desk.label(header, size=18, weight="bold")
    heading.pack(side="left")
    desk.button(header, "退出练习", w.destroy).pack(side="right")
    hint = "本地模拟 · 不执行，退出即清空练习记录。待审请求仍会到期。"
    if skipped:
        hint += f" 已排除 {skipped} 条资料异常的记录。"
    desk.label(w, hint, size=10, fg=colors["muted"], wraplength=580).pack(fill="x", pady=(4, 8))
    actions = tk.Frame(w, bg=colors["paper"])
    actions.pack(side="bottom", fill="x", pady=(10, 0))
    card = tk.Frame(w, bg=colors["tint"])
    card.pack(fill="both", expand=True)
    text = desk.text_area(card, background=colors["tint"])
    text.pack(side="left", fill="both", expand=True)
    desk.scroll_if_needed(text, card)
    text.tag_configure("title", font=(desk.family, 15, "bold"), spacing1=5, spacing3=8)
    text.tag_configure("note", font=(desk.family, 10), foreground=colors["muted"])
    text.tag_configure("result", font=(desk.family, 12, "bold"), foreground=colors["accent"])

    def start(deck):
        answers = [None] * len(deck)
        visited = set()

        def show(index=0, revealed=False):
            for child in actions.winfo_children():
                child.destroy()
            text.configure(state="normal")
            text.delete("1.0", "end")

            def line(value, tag=""):
                text.insert("end", value + "\n", tag)

            if not deck:
                heading.configure(text="还没有可练习的请求")
                line("先回到审批台，新建一条演示请求，允许或拒绝一次后再来。", "title")
                line("最近 100 条中没有可用的已关闭请求。复盘不会自动生成记录。", "note")
                text.configure(state="disabled")
                return

            q = deck[index].question
            heading.configure(text=("本轮对照" if revealed else "盲审复盘") + f"  {index+1} / {len(deck)}")
            picker = ttk.Combobox(actions, state="readonly", width=14, values=[
                f"{i+1:02}   {LABEL[a] if revealed or i in visited else '未选'}" for i, a in enumerate(answers)])
            picker.current(index)
            picker.pack(side="left", padx=(0, 6))
            picker.bind("<<ComboboxSelected>>", lambda _: show(picker.current(), revealed))

            def action(title, fn, primary=False):
                desk.button(actions, title, fn, primary=primary).pack(side="right", padx=3)

            if revealed:
                case = deck[index]
                counts, retry = recap(deck, answers)
                line("    ".join(f"{name} {counts[name]}" for name in
                                 ("一致", "本次更宽", "本次更严", "跳过", "到期未决")), "result")
                line("原判不是标准答案。到期未决单列，不参与人工判断对比。", "note")
                line(f"练习：{LABEL[answers[index]]}    原判：{LABEL[case.outcome]}    "
                     f"· {case.compare(answers[index])}", "title")
                line(case.timing(), "note")
                line(f"请求 ID：{case.request}\n", "note")
                if retry:
                    action(f"只练分歧 ({len(retry)})", lambda: start(retry), True)
                if index + 1 < len(deck):
                    action("下一条", lambda: show(index + 1, True))
                if index:
                    action("上一条", lambda: show(index - 1, True))
            else:
                def choose(answer):
                    visited.add(index)
                    answers[index] = answer
                    show(min(index + 1, len(deck) - 1))

                action("揭晓本轮", lambda: show(index, True), True)
                action("跳过", lambda: choose(None))
                action("倾向拒绝", lambda: choose("denied"))
                action("倾向允许", lambda: choose("executed"))
                line("选择后自动进入下一题，可用下拉框回看和改选。揭晓时未选视为跳过。", "note")
            line(f"{q.agent}    ·    {ACTION}  →  {REPO}", "note")
            line(q.title, "title")
            line(q.body)
            line("\n提交时的同题前例", "title")
            if q.prior_body is None:
                line("在最近 100 条样本中，未找到提交前已人工处理的同一发起者、同标题请求。", "note")
            else:
                line("对照提交前最近一次人工处理的同题正文，不显示当时的选择。", "note")
                line(body_diff(q.prior_body, q.body))
            text.configure(state="disabled")
            text.yview_moveto(0)
            text.focus_set()

        show()

    start(cases)
    # Keep the original queue and its outcome labels out of sight during play.
    root = desk.root
    previous = root.state()

    def restore(event):
        if event.widget == w:
            root.deiconify()
            if previous == "zoomed":
                root.state("zoomed")
            root.lift()

    w.bind("<Destroy>", restore)
    w.bind("<Escape>", lambda _: w.destroy())
    root.withdraw()
    w.lift()
    return w
