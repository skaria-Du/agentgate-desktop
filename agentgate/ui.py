"""Tk approval window."""
from datetime import datetime
import math
import sqlite3
import tkinter as tk
from tkinter import font, messagebox, ttk

from .ledger import check_receipt, receipt_time_label
from .advisory import assessment, body_diff, recommend
from .api import call, start
from .appearance import DEFAULT, PALETTES, STYLES, get_theme, save_theme
from .core import Gate, GateError, REPO, valid_text
from .fixtures import payload
from .history import history_page

QUEUE_STATES = {
    "pending": "待审",
    "executed": "已执行",
    "denied": "已拒绝",
    "expired": "已过期",
}
STATES = {
    "pending": ("等待审批", "warning", "warn_bg"),
    "executed": ("已模拟执行", "positive", "pos_bg"),
    "denied": ("已拒绝 · 未执行", "danger", "danger_bg"),
    "expired": ("已过期 · 未执行", "muted", "tint"),
}
EVENTS = {
    "requested": "提交了请求", "approved_and_created_mock_issue": "批准一次并创建模拟 Issue",
    "denied": "拒绝了请求", "expired": "请求已过期",
}


QUEUE_FILTERS = ("全部状态", *QUEUE_STATES.values())
QUEUE_ORDERS = ("最新优先", "最早提交优先", "待审截止优先")


def queue_rows(items, query="", state="全部状态", order="最新优先"):
    """Project the queue without changing the full set used by advisories."""
    key = query.strip().casefold()
    rows = [i for i in items if (state == QUEUE_FILTERS[0] or QUEUE_STATES[i["state"]] == state)
            and (not key or key in i["title"].casefold() or key in i["id"].casefold())]
    if order == QUEUE_ORDERS[1]:
        rows.reverse()
    elif order == QUEUE_ORDERS[2]:
        rows.sort(key=lambda i: (i["state"] != "pending", i["expires"] if i["state"] == "pending" else 0))
    return rows


def receipt_state(item, now):
    if not item:
        return None, 0
    deadline = item["expires"]
    state = item["state"]
    if state != "pending":
        return state, 0
    if deadline <= now:
        return "expired", 0
    return state, math.ceil(deadline - now)


class Desk:
    def __init__(self, root, gate, request, prefs=None):
        self.root, self.gate, self.request, self.prefs = root, gate, request, prefs
        self.theme = get_theme(prefs) if prefs is not None else DEFAULT
        self.colors = PALETTES[self.theme]
        root.title("AgentGate · 单次授权审批台")
        root.configure(bg=self.colors["chrome"])
        root.geometry("1120x750")
        root.minsize(900, 620)
        families = set(font.families(root))
        self.family = next((x for x in ("Microsoft YaHei UI", "Noto Sans CJK SC", "Segoe UI", "Arial")
                            if x in families), "TkDefaultFont")
        self.mono = next((x for x in ("Cascadia Mono", "Consolas", "DejaVu Sans Mono")
                          if x in families), "TkFixedFont")
        self._theme()
        self.snapshot = None
        self.items = {}
        self.ids = ()
        self.queue_query = tk.StringVar(root)
        self.queue_filter = tk.StringVar(root, value=QUEUE_FILTERS[0])
        self.queue_order = tk.StringVar(root, value=QUEUE_ORDERS[0])
        self.visible_state = None
        self.compose_window = None
        self.compare_window = None
        self.status = tk.StringVar(value="等待请求。不会自动审批。")
        self._layout()
        self.refresh(auto_select=True)
        self.queue_query.trace_add("write", self._queue_controls_changed)
        self.root.bind("<Control-f>", self._focus_search)
        self.root.bind("<F6>", self._switch_review_focus)
        self.root.bind("<F5>", self.manual_refresh)
        self.root.bind("<Control-n>", lambda _event: self.compose())
        self.root.after(350, self.tick)

    def _theme(self):
        colors = self.colors
        s = ttk.Style(self.root)
        s.theme_use("clam")
        self.root.option_add("*Font", (self.family, 10))
        for sty, bg, fg, hover, border in (
            ("Plain", colors["paper"], colors["ink"], colors["alt_hover"], colors["secondary_border"]),
            ("Allow", colors["accent"], "#FFFFFF", colors["hover"], colors["accent"]),
        ):
            name = f"{sty}.TButton"
            s.configure(name, font=(self.family, 11, "bold"), padding=(15, 9), background=bg,
                        foreground=fg, bordercolor=border, lightcolor=bg, darkcolor=bg,
                        focuscolor=colors["focus"] if sty == "Plain" else "#E2F5A4", focusthickness=2,
                        relief="flat", anchor="center")
            s.map(name, background=[("disabled", colors["disabled"]), ("active", hover)],
                  foreground=[("disabled", colors["disabled_text"])])
        rail = "Rail.TButton"
        s.configure(rail, font=(self.family, 10), padding=(9, 2), anchor="w",
                    background=colors["nav"], foreground=colors["nav_text"], bordercolor=colors["nav"],
                    lightcolor=colors["nav"], darkcolor=colors["nav"],
                    focuscolor=colors["brand"], focusthickness=2, relief="flat")
        s.map(rail, background=[("disabled", colors["nav"]), ("active", colors["choose"])],
              foreground=[("disabled", colors["nav_mute"]), ("active", "#FFFFFF")])
        s.configure("Gate.TCombobox", padding=2, fieldbackground=colors["paper"],
                    background=colors["tint"], foreground=colors["ink"], arrowcolor=colors["ink"],
                    bordercolor=colors["line"], lightcolor=colors["paper"], darkcolor=colors["paper"],
                    selectbackground=colors["selection"], selectforeground=colors["on_selection"])
        s.map("Gate.TCombobox", fieldbackground=[("readonly", colors["paper"])],
              bordercolor=[("focus", colors["focus"])])
        self.root.option_add("*TCombobox*Listbox.background", colors["paper"])
        self.root.option_add("*TCombobox*Listbox.foreground", colors["ink"])
        self.root.option_add("*TCombobox*Listbox.selectBackground", colors["selection"])
        self.root.option_add("*TCombobox*Listbox.selectForeground", colors["on_selection"])
        s.configure("Gate.Treeview", rowheight=34, background=colors["nav"], fieldbackground=colors["nav"],
                    foreground=colors["nav_text"], font=(self.family, 10), borderwidth=2,
                    relief="flat", lightcolor=colors["nav"], darkcolor=colors["nav"], bordercolor=colors["nav"])
        s.map("Gate.Treeview", background=[("selected", colors["choose"])],
              foreground=[("selected", "#FFFFFF")],
              bordercolor=[("focus", colors["brand"])], lightcolor=[("focus", colors["brand"])],
              darkcolor=[("focus", colors["brand"])])
        for name, tray, thumb in (("Rail", colors["nav"], colors["rail_scroll"]),
                                  ("Receipt", colors["paper"], colors["scroll"])):
            key = f"{name}.Vertical.TScrollbar"
            s.layout(key, [("Vertical.Scrollbar.trough", {"sticky": "ns",
                "children": [("Vertical.Scrollbar.thumb", {"expand": "1", "sticky": "nswe"})]})])
            s.configure(key, troughcolor=tray, background=thumb, lightcolor=thumb,
                        darkcolor=thumb, bordercolor=tray, relief="flat", width=8)
        self.queue_font = font.Font(root=self.root, family=self.family, size=10)
        self.queue_width = 189
        self.queue_labels = {}
        s.configure("Gate.TEntry", padding=(7, 3), fieldbackground=colors["paper"],
                    foreground=colors["ink"], bordercolor=colors["line"], insertcolor=colors["ink"])
        s.map("Gate.TEntry", bordercolor=[("focus", colors["focus"])])

    def label(self, parent, text="", *, size=11, weight="normal", bg=None, fg=None, **kw):
        return tk.Label(parent, text=text, bg=bg or self.colors["paper"], fg=fg or self.colors["ink"], font=(self.family, size, weight),
                        anchor="w", justify="left", **kw)

    def text_area(self, parent, *, height=6, background=None, family=None):
        colors = self.colors
        background = background or colors["paper"]
        box = tk.Text(
            parent, font=(family or self.family, 12), height=height, wrap="char",
            bg=background, fg=colors["ink"], insertbackground=colors["ink"],
            selectbackground=colors["selection"], selectforeground=colors["on_selection"],
            relief="flat", borderwidth=0, highlightthickness=2,
            highlightbackground=background, highlightcolor=colors["focus"], takefocus=True,
            padx=12, pady=8, spacing1=2, spacing3=4,
        )
        # Tk's Text class consumes Shift+Tab even in a read-only view.
        # Keep its native bindings in editable fields (including literal tabs).
        def previous_from_reader(event):
            if event.widget.cget("state") == "disabled":
                event.widget.tk_focusPrev().focus_set()
                return "break"

        box.bind("<<PrevWindow>>", previous_from_reader)
        return box

    def button(self, parent, text, command, *, primary=False):
        return ttk.Button(parent, text=text, command=command,
                          style="Allow.TButton" if primary else "Plain.TButton")

    def scroll_if_needed(self, widget, parent, *, sidebar=False):
        bar = ttk.Scrollbar(parent, command=widget.yview,
                            style="Rail.Vertical.TScrollbar" if sidebar else "Receipt.Vertical.TScrollbar")
        def track(first, last):
            bar.set(first, last)
            show = float(first) > 0.0 or float(last) < 1.0
            if show and not bar.winfo_manager():
                bar.pack(side="right", fill="y", before=widget)
            elif not show and bar.winfo_manager():
                bar.pack_forget()
        widget.configure(yscrollcommand=track)

    def _layout(self):
        self._build_queue()
        self._build_receipt()

    def _build_queue(self):
        colors = self.colors
        sidebar = tk.Frame(self.root, bg=colors["nav"], width=264)
        sidebar.pack(side="left", fill="y")
        sidebar.pack_propagate(False)
        brand = tk.Frame(sidebar, bg=colors["nav"])
        brand.pack(fill="x", padx=18, pady=(10, 3))
        symbol = tk.Canvas(brand, width=31, height=31, bg=colors["nav"], highlightthickness=0)
        symbol.pack(side="left", padx=(0, 9))
        symbol.create_line(5, 6, 25, 6, 25, 26, 5, 26, 5, 6, fill=colors["brand"], width=2)
        symbol.create_line(9, 17, 14, 21, 21, 11, fill=colors["brand"], width=2)
        self.label(brand, "AgentGate", size=20, weight="bold", bg=colors["nav"], fg=colors["nav_text"]).pack(side="left")
        self.label(sidebar, "审批台  /  本地模拟", size=10, bg=colors["nav"], fg=colors["nav_mute"]).pack(fill="x", padx=20)
        self.button(sidebar, "＋ 新建演示请求", self.compose).pack(fill="x", padx=17, pady=(8, 5))

        bottom = tk.Frame(sidebar, bg=colors["nav"])
        bottom.pack(side="bottom", fill="x", padx=17, pady=5)
        tk.Frame(bottom, height=1, bg=colors["rail_scroll"]).pack(fill="x", pady=(0, 3))
        self.request_audit_btn = ttk.Button(bottom, text="查看所选请求的审计", style="Rail.TButton",
                                            command=self.request_audit_dialog)
        self.request_audit_btn.pack(fill="x")
        for title, action in (("执行记录与审计", self.audit_dialog), ("模拟 Issue 库", self.issues_dialog),
                              ("设置 · 外观", self.settings)):
            ttk.Button(bottom, text=title, command=action, style="Rail.TButton").pack(fill="x")
        self.label(bottom, "仅写入本机模拟数据库", size=9, bg=colors["nav"], fg=colors["nav_mute"]).pack(fill="x", pady=(5, 0))

        header = tk.Frame(sidebar, bg=colors["nav"])
        header.pack(fill="x", padx=18)
        self.label(header, "请求队列", size=12, weight="bold", bg=colors["nav"], fg=colors["nav_text"]).pack(side="left")
        self.counter = self.label(header, "0 待审", size=10, bg=colors["nav"], fg=colors["nav_mute"])
        self.counter.pack(side="right")
        search = tk.Frame(sidebar, bg=colors["nav"])
        search.pack(fill="x", padx=17, pady=(3, 2))
        self.label(search, "搜索标题 / ID · Ctrl+F", size=9, bg=colors["nav"], fg=colors["nav_mute"]).pack(anchor="w")
        query_row = tk.Frame(search, bg=colors["nav"])
        query_row.pack(fill="x")
        self.search_entry = ttk.Entry(query_row, width=1, style="Gate.TEntry", textvariable=self.queue_query)
        self.clear_button = ttk.Button(query_row, text="清除", style="Rail.TButton",
                                       command=lambda: self.queue_query.set(""))
        self.clear_button.pack(side="right", padx=(3, 0))
        self.search_entry.pack(side="left", fill="x", expand=True)
        self.search_entry.bind("<Escape>", self._clear_search)
        choices = tk.Frame(sidebar, bg=colors["nav"])
        choices.pack(fill="x", padx=17, pady=(3, 0))
        choices.columnconfigure(0, weight=2)
        choices.columnconfigure(1, weight=3)
        for column, (variable, values) in enumerate(((self.queue_filter, QUEUE_FILTERS), (self.queue_order, QUEUE_ORDERS))):
            combo = ttk.Combobox(choices, values=values, textvariable=variable, width=1,
                                 style="Gate.TCombobox", state="readonly")
            combo.grid(row=0, column=column, sticky="ew", padx=(0, 4 if column == 0 else 0))
            combo.bind("<<ComboboxSelected>>", self._queue_controls_changed)
        nav = tk.Frame(sidebar, bg=colors["nav"])
        nav.pack(fill="x", padx=17, pady=(4, 0))
        self.next_due = ttk.Button(nav, text="最早到期", command=self.select_next_due, style="Rail.TButton")
        self.next_due.pack(side="left", fill="x", expand=True, padx=(0, 3))
        ttk.Button(nav, text="刷新 · F5", command=self.manual_refresh, style="Rail.TButton").pack(side="right", fill="x", expand=True)
        self.queue_hint = self.label(sidebar, "队列为空", bg=colors["nav"], fg=colors["nav_mute"], size=10)
        self.queue_hint.pack(fill="x", padx=18, pady=(4, 0))
        lst = tk.Frame(sidebar, bg=colors["nav"])
        lst.pack(fill="both", expand=True, padx=(13, 10), pady=(4, 5))
        self.queue = ttk.Treeview(lst, show="tree", height=9, style="Gate.Treeview",
                                  selectmode="browse", takefocus=True)
        self.queue.column("#0", minwidth=90, width=205, stretch=True)
        self.queue.pack(side="left", fill="both", expand=True)
        self.scroll_if_needed(self.queue, lst, sidebar=True)
        self.queue.bind("<<TreeviewSelect>>", self.select)
        self.queue.bind("<Configure>", self._queue_resized)

    def _build_receipt(self):
        from .practice_window import open_practice

        colors = self.colors
        main = tk.Frame(self.root, bg=colors["chrome"])
        main.pack(side="left", fill="both", expand=True, padx=24, pady=(22, 16))
        top = tk.Frame(main, bg=colors["chrome"])
        ttk.Button(top, text="盲审复盘", command=lambda: open_practice(self)).pack(side="right", padx=(9, 0))
        top.pack(fill="x", pady=(0, 12))
        heading = tk.Frame(top, bg=colors["chrome"])
        heading.pack(side="left")
        self.label(heading, "单次授权", size=24, weight="bold", bg=colors["chrome"]).pack(anchor="w")
        self.label(heading, "先核对请求，再决定是否允许", size=10, bg=colors["chrome"],
                   fg=colors["muted"]).pack(anchor="w", pady=(0, 2))
        self.label(top, "  MOCK ONLY  ", size=9, weight="bold", bg=colors["warn_bg"], fg=colors["warning"]).pack(side="right")
        self.label(top, "F6 队列 / 正文", size=9, bg=colors["chrome"], fg=colors["muted"]).pack(side="right", padx=9)

        footer = tk.Frame(main, bg=colors["chrome"])
        footer.pack(side="bottom", fill="x", pady=(9, 0))
        self.label(footer, bg=colors["chrome"], fg=colors["muted"], size=10,
                   textvariable=self.status, wraplength=570).pack(anchor="w")

        card = tk.Frame(main, bg=colors["paper"], highlightbackground=colors["line"], highlightthickness=1)
        card.pack(fill="both", expand=True)
        actionbar = tk.Frame(card, bg=colors["paper"])
        actionbar.pack(side="bottom", fill="x", padx=19, pady=(10, 14))
        self.deny = self.button(actionbar, "拒绝", lambda: self.decide(False))
        self.deny.pack(side="right")
        self.allow = self.button(actionbar, "允许这一次", lambda: self.decide(True), primary=True)
        self.allow.pack(side="right", padx=(7, 10))
        self.metadata_btn = self.button(actionbar, "请求凭据", self.ticket)
        self.metadata_btn.pack(side="left")
        self.clock_label = self.label(actionbar, size=10, fg=colors["muted"])
        self.clock_label.pack(side="left", padx=8)
        self.copy_retry = self.button(actionbar, "复制为新请求", self.copy_expired)

        summary = tk.Frame(card, bg=colors["paper"])
        summary.pack(fill="x", padx=24, pady=(17, 8))
        self.summary_title = self.label(summary, size=21, weight="bold")
        self.summary_title.pack(side="left")
        self.badge = self.label(summary, size=10, weight="bold", padx=7, pady=2)
        self.badge.pack(side="right")

        scope = tk.Frame(card, bg=colors["tint"])
        scope.pack(fill="x", padx=25, pady=(0, 8))
        self.agent_scope = self.label(scope, size=10, bg=colors["tint"], fg=colors["muted"])
        self.agent_scope.pack(fill="x", padx=10, pady=(6, 0))
        self.repo_scope = self.label(scope, size=11, weight="bold", bg=colors["tint"])
        self.repo_scope.pack(fill="x", padx=10, pady=(0, 7))

        self.advice = tk.Frame(card, bg=colors["tint"])
        self.advice.pack(fill="x", padx=25, pady=(0, 9))
        self.advice_heading = self.label(self.advice, size=10, weight="bold")
        self.advice_heading.pack(fill="x", padx=10, pady=(6, 1))
        self.advice_reason = self.label(self.advice, size=10)
        self.advice_reason.pack(fill="x", padx=10, pady=(0, 6))
        self.compare = self.button(self.advice, "查看正文改动", self.compare_body)
        self.advice.bind("<Configure>", lambda e: self.advice_reason.configure(wraplength=max(100, e.width - 20)))
        body_panel = tk.Frame(card, bg=colors["paper"])
        body_panel.pack(expand=True, fill="both", padx=24)
        self.details = self.text_area(body_panel, height=8, background=colors["tint"])
        self.details.pack(side="left", fill="both", expand=True)
        self.scroll_if_needed(self.details, body_panel)
        self.details.tag_configure("field", font=(self.family, 9, "bold"), foreground=colors["muted"], spacing1=5)
        self.details.tag_configure("title", font=(self.family, 15, "bold"), spacing3=6)
        self.details.tag_configure("copy", rmargin=16)
        actionbar.lift()
        self.details.bind("<F6>", self._switch_review_focus)
        self.details.tag_configure("intro", font=(self.family, 14), foreground=colors["muted"])

    def _focus_search(self, _event=None):
        focus = self.root.focus_displayof()
        if self.root.grab_current() is None and (focus is None or focus.winfo_toplevel() == self.root):
            self.search_entry.focus_set()
        return "break"

    def _clear_search(self, _event=None):
        self.queue_query.set("")
        return "break"

    def _switch_review_focus(self, _event=None):
        focus = self.root.focus_displayof()
        if self.root.grab_current() is None and (focus is None or focus.winfo_toplevel() == self.root):
            (self.details if focus is self.queue else self.queue).focus_set()
        return "break"

    def manual_refresh(self, event=None):
        if event is not None:
            focus = self.root.focus_displayof()
            if self.root.grab_current() is not None or (focus is not None and focus.winfo_toplevel() != self.root):
                return "break"
        self.refresh(reveal=False)
        self.status.set("队列已刷新。")
        return "break"

    def _queue_controls_changed(self, *_args):
        self._render_queue()

    def refresh(self, preferred=None, *, reveal=True, auto_select=False, submitted=False):
        self.items = {i["id"]: i for i in self.gate.inbox()}
        deadlines = [i["expires"] for i in self.items.values() if i["state"] == "pending"]
        self.next_expiry = min(deadlines, default=None)
        self.counter.configure(text=f"{len(deadlines)} 待审")
        self.queue_labels.clear()
        if submitted and preferred in self.items:
            if self.queue_filter.get() not in QUEUE_FILTERS[:2]:
                self.queue_filter.set(QUEUE_FILTERS[0])
            item = self.items[preferred]
            if not queue_rows([item], self.queue_query.get(), self.queue_filter.get()):
                self.queue_filter.set(QUEUE_FILTERS[0])
                self.queue_query.set("")
        self._render_queue(preferred, reveal=reveal, auto_select=auto_select)

    def _render_queue(self, preferred=None, *, reveal=False, auto_select=False):
        old_item = self.snapshot["id"] if self.snapshot else None
        rows = queue_rows(self.items.values(), self.queue_query.get(), self.queue_filter.get(), self.queue_order.get())
        ids = tuple(i["id"] for i in rows)
        hint = f"显示 {len(ids)} / {len(self.items)}" if ids else ("没有匹配请求" if self.items else "暂无请求")
        self.queue_hint.configure(text=hint)
        visible = set(ids)
        removed = tuple(rid for rid in self.ids if rid not in visible)
        if removed:
            self.queue.delete(*removed)
        for position, item in enumerate(rows):
            rid = item["id"]
            line = self._queue_title(item)
            if not self.queue.exists(rid):
                self.queue.insert("", position, iid=rid, text=line)
            else:
                if self.queue.index(rid) != position:
                    self.queue.move(rid, "", position)
                if self.queue.item(rid, "text") != line:
                    self.queue.item(rid, text=line)
        self.ids = ids
        selected = preferred if preferred in ids else old_item
        if selected not in ids:
            selected = ids[0] if ids and auto_select else None
        if selected:
            if self.queue.selection() != (selected,):
                self.queue.selection_set(selected)
                self.queue.focus(selected)
            if reveal:
                self.queue.see(selected)
        else:
            if self.queue.selection():
                self.queue.selection_remove(*self.queue.selection())
            self.queue.focus("")
        self.next_due.configure(state="normal" if self._earliest_visible() else "disabled")
        self.select()

    def _earliest_visible(self):
        now = self.gate.clock()
        return min((self.items[i] for i in self.ids
                    if self.items[i]["state"] == "pending" and self.items[i]["expires"] > now),
                   key=lambda item: item["expires"], default=None)

    def select_next_due(self):
        item = self._earliest_visible()
        if item is not None:
            rid = item["id"]
            self.queue.selection_set(rid)
            self.queue.focus(rid)
            self.queue.see(rid)
            self.queue.focus_set()
            self.select()

    def _queue_resized(self, event):
        width = max(32, event.width - 25)
        if width != self.queue_width:
            self.queue_width = width
            self.queue_labels.clear()
            self._render_queue()

    def _queue_title(self, item):
        key = item["id"], item["state"], item["title"]
        if key not in self.queue_labels:
            prefix = QUEUE_STATES[item["state"]] + "  ·  "
            title = item["title"]
            line = prefix + title
            if self.queue_font.measure(line) > self.queue_width:
                lo, hi = 0, len(title)
                while lo < hi:
                    mid = (lo + hi + 1) // 2
                    if self.queue_font.measure(prefix + title[:mid] + "…") <= self.queue_width:
                        lo = mid
                    else:
                        hi = mid - 1
                line = prefix + title[:lo] + "…"
            self.queue_labels[key] = line
        return self.queue_labels[key]

    def select(self, _event=None):
        sel = self.queue.selection()
        item = self.items.get(sel[0]) if sel else None
        old = self.snapshot
        self.snapshot = item
        if old and item and all(old[key] == item[key] for key in ("id", "digest", "state")):
            self.update_advice()
            return
        self.dismiss_compare()
        self.visible_state = None
        self.details.configure(state="normal")
        self.details.delete("1.0", "end")
        if not item:
            self.summary_title.configure(text="没有要审批的请求")
            self.agent_scope.configure(text="演示队列")
            self.repo_scope.configure(text=("从队列中选择要核对的请求" if self.ids else
                                            "没有符合筛选条件的请求" if self.items else
                                            "新建一条模拟 Issue，体验一次完整审批。"))
            if self.items:
                self.details.insert("end", "请在左侧选择一条请求，或调整搜索和筛选。", "intro")
            else:
                self.details.insert("end", "批准前，Agent 不会写入。\n\n"
                                "用左侧按钮新建演示请求。这里会显示目标仓库、完整标题和正文。", "intro")
        else:
            self.summary_title.configure(text="创建 Issue")
            self.agent_scope.configure(text=f"请求自  {item['agent']}")
            self.repo_scope.configure(text=f"目标仓库  {item['repo']}")
            self.details.insert("end", "标题\n", "field")
            self.details.insert("end", item["title"] + "\n", "title")
            self.details.insert("end", "正文\n", "field")
            self.details.insert("end", item["body"], "copy")
        self.details.configure(state="disabled")
        self.details.yview_moveto(0)
        self._update_state()
        self.update_advice()

    def update_advice(self):
        colors = self.colors
        reject = False
        prior = None
        if self.snapshot:
            kind, title, reason, prior = assessment(self.snapshot, self.items.values(), self.gate.clock())
            reject = kind == "reject"
        else:
            title = "审批建议"
            reason = "选中请求后，会显示本地规则的理由；不会替你决定。"
        fg, bg = (colors["danger"], colors["danger_bg"]) if reject else (colors["muted"], colors["tint"])
        self.advice.configure(bg=bg)
        self.advice_heading.configure(text=title, bg=bg, fg=fg)
        self.advice_reason.configure(text=reason, bg=bg, fg=fg)
        if prior and not self.compare.winfo_manager():
            self.compare.pack(anchor="w", padx=10, pady=(0, 6))
        elif not prior and self.compare.winfo_manager():
            self.compare.pack_forget()
        self.allow.configure(text="仍允许一次" if reject else "允许这一次",
                             style="Plain.TButton" if reject else "Allow.TButton")
        self.deny.configure(style="Allow.TButton" if reject else "Plain.TButton")

    def dismiss_compare(self):
        if self.compare_window is not None and self.compare_window.winfo_exists():
            self.compare_window.destroy()
        self.compare_window = None

    def compare_body(self):
        current = self.snapshot
        if not current:
            return
        _, _, _, prior = assessment(current, self.items.values(), self.gate.clock())
        if prior is None:
            return
        if self.compare_window is not None and self.compare_window.winfo_exists():
            self.compare_window.lift()
            return
        report = f"旧请求：{prior['id']}\n新请求：{current['id']}\n\n"
        self.compare_window = self._read_dialog("正文改动", "仅供核对；原正文和授权状态不变。",
                                               report + body_diff(prior["body"], current["body"]), mono=True)

    def _update_state(self):
        view = receipt_state(self.snapshot, self.gate.clock())
        if self.visible_state == view:
            return
        self.visible_state = view
        state, seconds = view
        name, fg, bg = STATES.get(state, ("等待请求", "muted", "tint"))
        self.badge.configure(text=name, fg=self.colors[fg], bg=self.colors[bg])
        self.clock_label.configure(text=f"{seconds} 秒有效" if state == "pending" else "")
        for b in (self.allow, self.deny):
            b.configure(state="normal" if state == "pending" else "disabled")
        selected_state = "normal" if self.snapshot else "disabled"
        self.metadata_btn.configure(state=selected_state)
        self.request_audit_btn.configure(state=selected_state)
        if self.can_copy_expired() and not self.copy_retry.winfo_manager():
            self.copy_retry.pack(side="left", padx=(0, 5))
        elif not self.can_copy_expired() and self.copy_retry.winfo_manager():
            self.copy_retry.pack_forget()

    def tick(self):
        item = self.snapshot
        if self.next_expiry is not None and self.gate.clock() >= self.next_expiry:
            self.refresh(reveal=False)
            if (item and item["state"] == "pending" and self.snapshot
                    and self.snapshot["id"] == item["id"] and self.snapshot["state"] == "expired"):
                self.status.set("请求已过期，没有执行。请新建请求后再审批。")
        self._update_state()
        self.root.after(350, self.tick)

    def decide(self, allowed):
        item = self.snapshot
        if not item or receipt_state(item, self.gate.clock())[0] != "pending":
            return
        # The modal may outlive the request; the broker still checks this snapshot.
        risk, _, reason = recommend(item, self.items.values(), self.gate.clock())
        caution = f"\n\n本地建议拒绝：{reason}" if risk == "reject" else ""
        if allowed and not messagebox.askyesno(
            "允许一次", f"仅在本机模拟创建一条 Issue。\n\n目标：{item['repo']}\n"
            f"标题：{item['title']}\n\n使用你刚才看到的完整正文，不会发送到 GitHub。{caution}",
            parent=self.root, default=messagebox.NO,
        ):
            return
        try:
            out = self.gate.decide(item["id"], item["digest"], allowed)
            self.status.set(f"已创建本地模拟 Issue #{out['issue']}，授权已用完。" if allowed
                            else "已拒绝，没有执行。")
        except GateError as e:
            msg = {"expired": "此请求已过期，请新建请求。",
                   "review_changed": "审批快照不一致，请重新检查。",
                   "executed": "该授权已使用。", "denied": "该请求已被拒绝。"}
            self.status.set("未执行：" + msg.get(e.code, e.code))
        self.refresh(item["id"])

    def popup(self, title, geometry):
        d = tk.Toplevel(self.root)
        d.title(title)
        d.configure(bg=self.colors["paper"])
        d.geometry(geometry)
        d.minsize(460, 300)
        d.transient(self.root)
        d.bind("<Escape>", lambda _event: d.destroy())
        return d

    def can_copy_expired(self):
        item = self.snapshot
        return bool(item and item["state"] == "expired" and item["agent"] == "mock-agent")

    def copy_expired(self):
        if self.can_copy_expired():
            self.compose((self.snapshot["title"], self.snapshot["body"]))

    def compose(self, copied=None):
        if self.compose_window is not None and self.compose_window.winfo_exists():
            self.compose_window.lift()
            return
        heading = "复制为新请求" if copied else "新建演示请求"
        d = self.popup(heading, "650x465" if copied else "650x435")
        self.compose_window = d
        p = tk.Frame(d, bg=self.colors["paper"])
        p.pack(fill="both", expand=True, padx=21, pady=15)
        self.label(p, heading, size=20, weight="bold").pack(fill="x")
        subtitle = "旧请求保持过期。提交后是新请求，必须重新审批。" if copied else f"模拟 Agent  →  {REPO}"
        self.label(p, subtitle, fg=self.colors["muted"]).pack(fill="x", pady=(1, 14))

        def field_heading(name):
            line = tk.Frame(p, bg=self.colors["paper"])
            line.pack(fill="x")
            self.label(line, name, weight="bold").pack(side="left")
            counter = self.label(line, size=10)
            counter.pack(side="right")
            return counter

        title_count = field_heading("标题")
        title_var = tk.StringVar(master=d, value=copied[0] if copied else "给 README 增加单次审批示例")
        title = ttk.Entry(p, textvariable=title_var, style="Gate.TEntry", font=(self.family, 11))
        title.pack(fill="x", pady=(1, 10))
        body_count = field_heading("正文")
        error = self.label(p, "", size=10, fg=self.colors["danger"])
        error.pack(side="bottom", fill="x", pady=(5, 0))
        row = tk.Frame(p, bg=self.colors["paper"])
        row.pack(side="bottom", fill="x")
        panel = tk.Frame(p, bg=self.colors["tint"])
        panel.pack(fill="both", expand=True, pady=(1, 9))
        body = self.text_area(panel, height=5, background=self.colors["tint"])
        body.insert("1.0", copied[1] if copied else "说明 Agent 需要审批的情况。\n这条 Issue 只会写入本地模拟库。")
        body.pack(side="left", fill="both", expand=True)
        self.scroll_if_needed(body, panel)

        def update_counts(*_):
            t, b = title_var.get(), body.get("1.0", "end-1c")
            for label, value, limit in ((title_count, t, 100), (body_count, b, 2000)):
                color = "danger" if len(value) > limit else "muted"
                label.configure(text=f"{len(value)}/{limit}", fg=self.colors[color])
            error.configure(text="")

        def body_changed(_event):
            if body.edit_modified():
                body.edit_modified(False)
                update_counts()

        trace = title_var.trace_add("write", update_counts)
        title.bind("<Destroy>", lambda _event: title_var.trace_remove("write", trace))
        body.edit_modified(False)
        body.bind("<<Modified>>", body_changed)
        update_counts()

        def draft():
            t, b = title.get(), body.get("1.0", "end-1c")
            if not t.strip() or not b.strip() or len(t) > 100 or len(b) > 2000:
                error.configure(text="请填标题和正文；最多 100／2000 字符。")
                return
            if not valid_text(t, 100) or not valid_text(b, 2000, allow_lines=True):
                error.configure(text="标题或正文包含不可见控制字符，请检查。")
                return
            return t, b

        def preview():
            fields = draft()
            if not fields:
                return
            t, b = fields
            view = self._read_dialog(
                "本地预览", "只读草稿，尚未提交。关闭预览后可继续编辑。",
                f"发起者：mock-agent\n操作：创建模拟 Issue\n目标：{REPO}\n\n标题\n{t}\n\n正文\n{b}",
            )
            view.transient(d)
            view.grab_set()

            def restore(event):
                def resume_editing():
                    if d.winfo_exists() and d.grab_current() is None:
                        d.grab_set()
                        title.focus_set()

                if event.widget is view:
                    self.root.after_idle(resume_editing)

            view.bind("<Destroy>", restore)

        def submit():
            fields = draft()
            if not fields:
                return
            t, b = fields
            try:
                code, result = self.request("/v1/requests", payload(t, b))
            except OSError:
                error.configure(text="模拟接口暂不可用，请关闭窗口后重试。")
                return
            if code != 202:
                reason = result.get("error", str(code))
                error.configure(text={
                    "pending_limit": "待审队列已满，先处理现有请求。",
                    "invalid_title_or_body": "标题或正文包含不可见控制字符，请检查。",
                }.get(reason, f"未提交：{reason}"))
                return
            d.destroy()
            self.refresh(result["id"], submitted=True)
            self.queue.focus_set()
            self.status.set("已排入审批队列，尚未创建 Issue。")

        self.button(row, "本地预览", preview).pack(side="left")
        self.button(row, "提交待审", submit, primary=True).pack(side="right")
        self.button(row, "取消", d.destroy).pack(side="right", padx=8)
        d.grab_set()
        title.focus_set()

    def settings(self):
        d = self.popup("设置 · 外观", "560x350")
        frame = tk.Frame(d, bg=self.colors["paper"])
        frame.pack(fill="both", expand=True, padx=24, pady=18)
        self.label(frame, "外观", size=21, weight="bold").pack(fill="x")
        self.label(frame, "只改变颜色与对比度；不会改请求或授权。", fg=self.colors["muted"]).pack(fill="x", pady=(4, 13))
        selection = tk.StringVar(master=d, value=STYLES[self.theme])
        control = ttk.Combobox(frame, textvariable=selection, values=tuple(STYLES.values()),
                               state="readonly", font=(self.family, 11), takefocus=True)
        control.pack(fill="x")
        error = self.label(frame, "", fg=self.colors["danger"], size=10)
        error.pack(fill="x", pady=8)

        def apply():
            name = next(k for k, v in STYLES.items() if v == selection.get())
            try:
                if self.prefs is not None:
                    save_theme(self.prefs, name)
            except OSError:
                error.configure(text="无法保存外观设置，旧主题保持不变。")
                return
            d.destroy()
            self.apply_theme(name)

        row = tk.Frame(frame, bg=self.colors["paper"])
        row.pack(fill="x", side="bottom")
        self.button(row, "应用外观", apply, primary=True).pack(side="right")
        self.button(row, "取消", d.destroy).pack(side="right", padx=7)
        d.grab_set()
        control.focus_set()

    def apply_theme(self, name):
        if name not in PALETTES or self.theme == name:
            return
        selected = self.snapshot["id"] if self.snapshot else None
        reading_position = self.details.yview()[0]
        old_focus = self.root.focus_displayof()
        at_details = old_focus is self.details
        at_search = old_focus is self.search_entry
        self.dismiss_compare()
        for child in self.root.winfo_children():
            child.destroy()
        self.compose_window = None
        self.theme = name
        self.colors = PALETTES[name]
        self.root.configure(bg=self.colors["chrome"])
        self.snapshot, self.items, self.ids = None, {}, ()
        self._theme()
        self._layout()
        self.refresh(selected)
        if selected and self.snapshot and self.snapshot["id"] == selected:
            self.details.yview_moveto(reading_position)
        if at_details:
            self.details.focus_set()
        elif at_search:
            self.search_entry.focus_set()
        self.status.set("已应用外观：" + STYLES[name] + "。未修改请求。")

    def _read_dialog(self, heading, hint, content, *, mono=False):
        d = self.popup(heading, "700x450")
        p = tk.Frame(d, bg=self.colors["paper"])
        p.pack(fill="both", expand=True, padx=18, pady=13)
        self.label(p, heading, size=20, weight="bold").pack(fill="x")
        self.label(p, hint, fg=self.colors["muted"]).pack(fill="x", pady=(2, 8))
        row = tk.Frame(p, bg=self.colors["paper"])
        row.pack(fill="x", side="bottom", pady=(8, 0))
        self.button(row, "关闭", d.destroy).pack(side="right")
        b = tk.Frame(p, bg=self.colors["paper"])
        b.pack(fill="both", expand=True)
        t = self.text_area(b, background=self.colors["tint"], family=self.mono if mono else None)
        t.pack(side="left", fill="both", expand=True)
        self.scroll_if_needed(t, b)
        t.insert("1.0", content)
        t.configure(state="disabled")
        t.focus_set()
        return d

    def ticket(self):
        i = self.snapshot
        if i:
            self._read_dialog("请求凭据", "快照摘要用于校验这次审批绑定的内容，不是数字签名。",
                              f"Agent: {i['agent']}\nAction: {i['op']}\nRepo: {i['repo']}\n"
                              f"Request: {i['id']}\nSHA-256: {i['digest']}\n"
                              f"Expires: {datetime.fromtimestamp(i['expires']).isoformat(sep=' ', timespec='seconds')}",
                              mono=True)

    def request_audit_dialog(self):
        if self.snapshot is None:
            return
        rid = self.snapshot["id"]
        labels = {
            "invalid_snapshot": "保存的请求格式无效",
            "digest_mismatch": "请求摘要不匹配",
            "binding_mismatch": "请求来源或操作范围不匹配",
            "invalid_state": "请求状态无法识别",
            "audit_mismatch": "审计事件缺失、顺序不符或角色不匹配",
            "issue_mismatch": "模拟结果与请求不匹配",
        }
        try:
            check = check_receipt(self.gate, rid)
        except sqlite3.Error:
            check = None
        if check is None or check["status"] == "not_found":
            summary = "本地核对：暂无法核对"
        elif check["status"] == "ok":
            summary = "本地核对：记录一致"
        else:
            reasons = "；".join(labels.get(code, "记录有异常") for code in check["problems"])
            summary = f"本地核对：记录不一致。{reasons}"
        lines = [f"请求 ID：{rid}", summary]
        events = []
        if check is not None and check["status"] != "not_found":
            state = QUEUE_STATES.get(check["state"], "未知")
            lines.append(f"落盘状态：{state}")
            if check["issue"] is not None:
                lines.append(f"模拟 Issue #{check['issue']}")
            roles = {"operator": "本机操作员", "broker": "本机系统"}
            for event in check["events"]:
                name = EVENTS.get(event["event"], "未知事件")
                role = roles.get(event["actor"], "请求来源")
                events.append(f"{receipt_time_label(event['time'])}  ·  {role}  ·  {name}")
        report = "\n".join(lines + [""] + (events or ["没有可显示的审计记录"]))
        self._read_dialog("单条请求审计", "只核对本机记录，不验证身份或签名，也不能证明记录未被修改。", report)

    def audit_dialog(self):
        d = self.popup("执行记录与审计", "720x575")
        d.minsize(500, 450)
        p = tk.Frame(d, bg=self.colors["paper"])
        p.pack(fill="both", expand=True, padx=18, pady=13)
        heading = tk.Frame(p, bg=self.colors["paper"])
        heading.pack(fill="x")
        self.label(heading, "执行记录与审计", size=20, weight="bold").pack(side="left")
        normal_hint = "列表按打开或刷新时排序；选中时查看最新本机回执，不会修改请求。"
        hint = self.label(p, normal_hint, fg=self.colors["muted"])
        hint.pack(fill="x", pady=(2, 8))
        listing = tk.Frame(p, bg=self.colors["nav"])
        listing.pack(fill="x")
        tree = ttk.Treeview(listing, show="tree", style="Gate.Treeview", height=4,
                            selectmode="browse", takefocus=True)
        tree.column("#0", minwidth=280, stretch=True)
        tree.pack(side="left", fill="x", expand=True)
        self.scroll_if_needed(tree, listing, sidebar=True)
        footer = tk.Frame(p, bg=self.colors["paper"])
        footer.pack(side="bottom", fill="x", pady=(8, 0))
        self.button(footer, "关闭", d.destroy).pack(side="right")
        pager = self.label(footer, size=10, fg=self.colors["muted"])
        pager.pack(side="left", padx=(0, 6))
        body = tk.Frame(p, bg=self.colors["paper"])
        body.pack(fill="both", expand=True, pady=(8, 0))
        details = self.text_area(body, background=self.colors["tint"])
        details.pack(side="left", fill="both", expand=True)
        self.scroll_if_needed(details, body)

        def timestamp(value):
            return datetime.fromtimestamp(value).astimezone().isoformat(sep=" ", timespec="seconds")

        def copy_id():
            selected = tree.selection()
            if not selected:
                return
            try:
                self.root.clipboard_clear()
                self.root.clipboard_append(selected[0])
            except tk.TclError:
                copy_button.configure(text="复制失败，点击重试")
            else:
                copy_button.configure(text="已复制请求 ID")

        copy_button = self.button(heading, "复制请求 ID", copy_id)
        copy_button.pack(side="right")

        def display():
            selected = tree.selection()
            copy_button.configure(text="复制请求 ID", state="normal" if selected else "disabled")
            report = ["选择一条记录查看回执。" if tree.get_children() else "尚无请求记录。"]
            details.configure(state="normal")
            details.delete("1.0", "end")
            try:
                if selected:
                    rid = selected[0]
                    try:
                        receipt = self.gate.receipt(rid)
                    except (sqlite3.Error, GateError):
                        report = [f"请求 ID：{rid}", "暂无法读取回执，请载入最新后重试。"]
                    else:
                        report = [
                            f"请求 ID：{receipt['id']}", f"发起者：{receipt['agent']}",
                            f"目标：{receipt['repo']}", f"结果：{STATES[receipt['state']][0]}",
                        ]
                        if receipt["issue"] is not None:
                            report.append(f"模拟 Issue #{receipt['issue']}")
                        report.extend(["", "请求时间线（本地时间）"])
                        report.extend(f"{timestamp(e['time'])} · {e['actor']} · {EVENTS.get(e['event'], e['event'])}"
                                      for e in receipt["events"])
                details.insert("1.0", "\n".join(report))
            finally:
                details.configure(state="disabled")

        cursors = [None]
        high = None
        current = None

        def fill_page(target, anchor):
            nonlocal cursors, high, current
            selected = tree.selection()
            try:
                with self.gate.lock:
                    page = history_page(self.gate.db, high=anchor, before=target[-1])
            except sqlite3.Error:
                notice = ("暂无法读取列表，请点击「载入最新」重试。" if current is None
                          else "列表未更新，保留当前页。请重试。")
                hint.configure(text=notice)
                return
            # Advance the page cursor only after the snapshot read succeeds.
            cursors, high, current = target, page["high"], page
            hint.configure(text=normal_hint)
            if rows := tree.get_children():
                tree.delete(*rows)
            for event in current["items"]:
                rid = event["request"]
                label = EVENTS.get(event["event"], event["event"])
                tree.insert("", "end", iid=rid, text=f"{timestamp(event['time'])} · {label} · {rid[:8]}")
            rows = tree.get_children()
            if rows:
                rid = selected[0] if selected and selected[0] in rows else rows[0]
                tree.selection_set(rid)
                tree.focus(rid)
                tree.see(rid)
            pager.configure(text=f"第 {len(cursors)} 页")
            prev_button.configure(state="normal" if len(cursors) > 1 else "disabled")
            next_button.configure(state="normal" if current["next"] is not None else "disabled")
            display()

        def previous():
            if len(cursors) > 1:
                fill_page(cursors[:-1], high)

        def later():
            if current is not None and current["next"] is not None:
                fill_page([*cursors, current["next"]], high)

        def reload():
            fill_page([None], None)

        prev_button = ttk.Button(footer, text="上一页", command=previous)
        prev_button.pack(side="left", padx=3)
        next_button = ttk.Button(footer, text="下一页", command=later)
        next_button.pack(side="left", padx=3)
        ttk.Button(footer, text="载入最新", command=reload).pack(side="left", padx=3)
        tree.bind("<<TreeviewSelect>>", lambda _event: display())
        for w in (prev_button, next_button, copy_button, details):
            w.configure(state="disabled")
        reload()
        tree.focus_set()

    def issues_dialog(self):
        issues = self.gate.issues()
        d = self.popup("模拟 Issue 库", "700x490")
        p = tk.Frame(d, bg=self.colors["paper"])
        p.pack(fill="both", expand=True, padx=18, pady=13)
        self.label(p, "模拟 Issue 库", size=20, weight="bold").pack(fill="x")
        self.label(p, "仅本机最近 50 条模拟结果，不是 GitHub Issue。", fg=self.colors["muted"]).pack(fill="x")
        self.label(p, "按 #编号或标题查找", size=10).pack(anchor="w", pady=(5, 2))
        query = tk.StringVar(master=d)
        search = ttk.Entry(p, textvariable=query, style="Gate.TEntry")
        search.pack(fill="x", pady=(0, 6))
        listing = tk.Frame(p, bg=self.colors["nav"])
        listing.pack(fill="x")
        tree = ttk.Treeview(listing, show="tree", style="Gate.Treeview", height=4, selectmode="browse")
        tree.pack(side="left", fill="x", expand=True)
        self.scroll_if_needed(tree, listing, sidebar=True)
        footer = tk.Frame(p, bg=self.colors["paper"])
        footer.pack(side="bottom", fill="x", pady=(6, 0))
        self.button(footer, "关闭", d.destroy).pack(side="right")
        body = tk.Frame(p, bg=self.colors["paper"])
        body.pack(fill="both", expand=True, pady=(5, 0))
        details = self.text_area(body, background=self.colors["tint"])
        details.pack(side="left", fill="both", expand=True)
        self.scroll_if_needed(details, body)
        by_id = {str(i["id"]): i for i in issues}

        def display(*_args):
            selection = tree.selection()
            item = by_id.get(selection[0]) if selection else None
            msg = "没有符合条件的模拟 Issue。" if issues else "尚未创建模拟 Issue。"
            if item:
                msg = f"#{item['id']} · {item['repo']}\n\n{item['title']}\n\n{item['body']}"
            details.configure(state="normal")
            details.delete("1.0", "end")
            details.insert("1.0", msg)
            details.configure(state="disabled")
            details.yview_moveto(0)

        def render(*_args):
            old = tree.selection()
            if rows := tree.get_children():
                tree.delete(*rows)
            key = query.get().strip().casefold()
            for rid, item in by_id.items():
                if (key[1:] != rid if key.startswith("#") else key not in item["title"].casefold()):
                    continue
                tree.insert("", "end", iid=rid, text=f"#{rid} · {item['title']}")
            rows = tree.get_children()
            if rows:
                rid = old[0] if old and old[0] in rows else rows[0]
                tree.selection_set(rid)
                tree.focus(rid)
                tree.see(rid)
            display()

        query.trace_add("write", render)
        tree.bind("<<TreeviewSelect>>", display)
        render()
        search.focus_set()


def run(db):
    try:
        root = tk.Tk()
    except tk.TclError as e:
        print(f"Desktop window unavailable: {e}\nRun python -m agentgate --demo for a terminal demo.")
        return 2
    gate = Gate(db)
    server, tokens = start(gate)
    try:
        Desk(root, gate, lambda path, data=None: call(server.server_port, tokens["mock-agent"], path, data),
             prefs=db.with_suffix(".appearance.json"))
        root.mainloop()
    finally:
        server.shutdown()
        server.server_close()
        gate.close()
    return 0
