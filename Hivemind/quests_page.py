import threading
import tkinter as tk
from tkinter import messagebox, ttk

from PIL import Image, ImageGrab, ImageTk

import app_theme as theme
import honey_tracker as tracker
from app_layout import ScrollArea, auto_wrap, clear_grid, watch_size, width_mode, wrap_row
from app_theme import FONT, FONT_BOLD
from quest_plan import ALL, BEESMAS, MAIN, kind_of, make_plan, quests_from
from quests_icon import make_icon
from scan_banner import ScanBanner

APP_TITLE = "Hivemind"
PAGE_TITLE = "Quests"
KINDS = (ALL, MAIN, BEESMAS)
POLL_MS = 200
PANEL_MIN_HEIGHT = 300
BODY_MIN_HEIGHT = 380
HUGE_WIDTH = 10 ** 6
SUBTITLE_WIDTH = 640
HEADER_ONE_ROW_WIDTH = 900


class QuestsPage(tk.Frame):
    def __init__(self, master, shell):
        super().__init__(master, background=theme.BG)
        self.shell = shell
        self.settings = theme.Section("quests")
        saved = self.settings.load()
        self.showing = saved.get("showing") if saved.get("showing") in KINDS else ALL
        self.moved = dict(saved.get("moved") or {})
        self.quests = None
        self.result = None
        self.photos_ready = False
        self.status_text = "Press Read quests to read your quest log from the game."
        self.banner = ScanBanner(self)
        self.build()
        self.resize_pending = watch_size(self, self.relayout)
        self.poll_id = self.after(POLL_MS, self.poll)

    # ---------- layout ----------

    def build(self):
        bar = tk.Frame(self, background=theme.CARD, bd=0)
        bar.pack(fill="x", side="bottom")
        self.status = ttk.Label(bar, text=self.status_text, style="Status.TLabel")
        self.status.pack(side="left", fill="x", expand=True)
        auto_wrap(self.status, margin=24)
        self.one_row = False
        self.scroll_area = ScrollArea(self, theme.BG)
        self.outer = ttk.Frame(self.scroll_area.inner, style="App.TFrame")
        self.outer.pack(fill="both", expand=True)
        self.outer.columnconfigure(0, weight=1)
        self.outer.rowconfigure(1, weight=1)
        self.build_header(self.outer).grid(row=0, column=0, sticky="ew")
        self.body = ttk.Frame(self.outer, style="App.TFrame")
        self.body.grid(row=1, column=0, sticky="nsew")
        self.panels = [self.build_list(self.body), self.build_plan(self.body)]
        self.layout_key = None
        self.refresh()
        self.after_idle(self.relayout)

    def relayout(self):
        width = self.winfo_width()
        if width <= 1:
            width = self.winfo_reqwidth()
        narrow = width_mode(width) == "narrow"
        key = (narrow, width >= SUBTITLE_WIDTH, width >= HEADER_ONE_ROW_WIDTH)
        if key == self.layout_key:
            return
        self.layout_key = key
        _, show_subtitle, self.one_row = key
        self.outer.configure(padding=(10, 8, 10, 8) if narrow else (20, 16, 20, 12))
        self.header_actions.grid_forget()
        if self.one_row:
            self.header_actions.grid(row=0, column=1, sticky="e")
        else:
            self.header_actions.grid(row=1, column=0, columnspan=2, sticky="ew", pady=(8, 0))
        if show_subtitle:
            self.subtitle.pack(anchor="w")
        else:
            self.subtitle.pack_forget()
        self.body.grid_configure(pady=(12 if narrow else 16, 0))
        clear_grid(self.body)
        for i, panel in enumerate(self.panels):
            if narrow:
                panel.grid(row=i, column=0, sticky="nsew", pady=(10 * i, 0))
                self.body.rowconfigure(i, weight=1, minsize=PANEL_MIN_HEIGHT)
            else:
                panel.grid(row=0, column=i, sticky="nsew", padx=(12 * i, 0))
                self.body.columnconfigure(i, weight=1, uniform="panels")
        if narrow:
            self.body.columnconfigure(0, weight=1)
        else:
            self.body.rowconfigure(0, weight=1, minsize=BODY_MIN_HEIGHT)
        self.after_idle(self.wrap_header)
        self.after_idle(self.scroll_area.fit)

    def header_room(self):
        return HUGE_WIDTH if self.one_row else self.header_actions.master.winfo_width()

    def build_header(self, parent):
        header = ttk.Frame(parent, style="App.TFrame")
        header.columnconfigure(0, weight=1)
        left = ttk.Frame(header, style="App.TFrame")
        left.grid(row=0, column=0, sticky="w")
        self.header_icon = ImageTk.PhotoImage(make_icon(48))
        tk.Label(left, image=self.header_icon, background=theme.BG, bd=0).pack(side="left", padx=(0, 12))
        titles = ttk.Frame(left, style="App.TFrame")
        titles.pack(side="left")
        ttk.Label(titles, text=PAGE_TITLE, style="Title.TLabel").pack(anchor="w")
        self.subtitle = ttk.Label(titles, text="Reads your quest log and plans the quickest order to finish it",
                                  style="Subtitle.TLabel")
        self.header_actions = ttk.Frame(header, style="App.TFrame")
        ttk.Button(self.header_actions, text="Paste screenshot", style="Ghost.TButton", command=self.paste).pack(side="left")
        ttk.Button(self.header_actions, text="⟳  Read quests", style="Accent.TButton",
                   command=self.start_scan).pack(side="left", padx=(10, 0))
        self.wrap_header = wrap_row(self.header_actions, self.header_actions.winfo_children(), "App.TFrame",
                                    limit=self.header_room)
        return header

    def build_list(self, parent):
        card = ttk.Frame(parent, style="Card.TFrame", padding=16)
        ttk.Label(card, text="Your quests", style="CardTitle.TLabel").pack(anchor="w")
        chips = ttk.Frame(card, style="Card.TFrame")
        chips.pack(fill="x", pady=(10, 8))
        self.chips = {}
        for i, kind in enumerate(KINDS):
            self.chips[kind] = ttk.Button(chips, command=lambda k=kind: self.show_kind(k))
            self.chips[kind].grid(row=0, column=i, sticky="ew", padx=(0 if i == 0 else 4, 0))
            chips.columnconfigure(i, weight=1, uniform="kinds")
        bottom = ttk.Frame(card, style="Card.TFrame")
        bottom.pack(side="bottom", fill="x", pady=(10, 0))
        hint = ttk.Label(bottom, style="Hint.TLabel", justify="left",
                         text="In the wrong group? Pick the quest and move it. It's remembered for next time.")
        hint.pack(fill="x", pady=(0, 8))
        auto_wrap(hint)
        self.move_button = ttk.Button(bottom, text="Move to Beesmas", style="Small.TButton", command=self.move, state="disabled")
        self.move_button.pack(anchor="w")
        holder = ttk.Frame(card, style="Card.TFrame")
        holder.pack(fill="both", expand=True)
        holder.rowconfigure(0, weight=1)
        holder.columnconfigure(0, weight=1)
        self.tree = ttk.Treeview(holder, show="tree", selectmode="browse", height=5)
        self.tree.tag_configure("title", font=FONT_BOLD, foreground=theme.HONEY)
        self.tree.tag_configure("done", foreground=theme.MUTED)
        scroll = ttk.Scrollbar(holder, orient="vertical", command=self.tree.yview)
        self.tree.configure(yscrollcommand=scroll.set)
        self.tree.grid(row=0, column=0, sticky="nsew")
        scroll.grid(row=0, column=1, sticky="ns")
        self.tree.bind("<<TreeviewSelect>>", lambda e: self.picked_changed())
        return card

    def build_plan(self, parent):
        card = ttk.Frame(parent, style="Card.TFrame", padding=16)
        self.plan_title = ttk.Label(card, style="CardTitle.TLabel")
        self.plan_title.pack(anchor="w")
        holder = ttk.Frame(card, style="Card.TFrame")
        holder.pack(fill="both", expand=True, pady=(10, 0))
        holder.rowconfigure(0, weight=1)
        holder.columnconfigure(0, weight=1)
        self.plan = tk.Text(holder, wrap="word", font=FONT, state="disabled", background=theme.CARD_ALT, height=5, width=20,
                            foreground=theme.TEXT, bd=0, highlightthickness=0, padx=14, pady=10)
        self.plan.tag_configure("step", font=FONT_BOLD, foreground=theme.HONEY, spacing1=10)
        self.plan.tag_configure("detail", foreground=theme.MUTED, lmargin1=20, lmargin2=20)
        self.plan.tag_configure("goal", lmargin1=20, lmargin2=34, spacing1=3)
        self.plan.tag_configure("quest", foreground=theme.PURPLE)
        scroll = ttk.Scrollbar(holder, orient="vertical", command=self.plan.yview)
        self.plan.configure(yscrollcommand=scroll.set)
        self.plan.grid(row=0, column=0, sticky="nsew")
        scroll.grid(row=0, column=1, sticky="ns")
        return card

    def rebuild(self):
        for child in self.winfo_children():
            child.destroy()
        self.configure(background=theme.BG)
        self.build()

    def destroy(self):
        self.after_cancel(self.poll_id)
        if self.resize_pending["id"] is not None:
            self.after_cancel(self.resize_pending["id"])
        super().destroy()

    def set_status(self, text):
        self.status_text = text
        self.status.configure(text=text)

    # ---------- quests and plan ----------

    def show_kind(self, kind):
        self.showing = kind
        self.settings.save("showing", kind)
        self.refresh()

    def shown(self, kind):
        return [q for q in self.quests or [] if kind == ALL or kind_of(q.title, self.moved) == kind]

    def refresh(self):
        for kind, chip in self.chips.items():
            count = f" ({len(self.shown(kind))})" if self.quests is not None else ""
            chip.configure(text=kind + count, style="ChipOn.TButton" if kind == self.showing else "Chip.TButton")
        quests = self.shown(self.showing)
        self.tree.delete(*self.tree.get_children())
        self.titles = {}
        for quest in quests:
            row = self.tree.insert("", "end", text=quest.title, open=True, tags=("title",))
            self.titles[row] = quest.title
            for goal in quest.goals:
                child = self.tree.insert(row, "end", text=("✓  " if goal.done else "•  ") + goal.text,
                                         tags=("done",) if goal.done else ())
                self.titles[child] = quest.title
        self.picked_changed()
        self.show_plan(quests)

    def show_plan(self, quests):
        name = "" if self.showing == ALL else f" your {self.showing} quests"
        self.plan_title.configure(text=f"Best order for{name}" if name else "Best order to do them in")
        self.plan.configure(state="normal")
        self.plan.delete("1.0", "end")
        if self.quests is None:
            self.plan.insert("end", "Read your quests and the order to do them in shows here.", "detail")
        elif not quests:
            self.plan.insert("end", "No quests in this group.", "detail")
        for number, step in enumerate(make_plan(quests), 1):
            self.plan.insert("end", f"{number}.  {step.title}\n", "step")
            if step.detail:
                self.plan.insert("end", step.detail + "\n", "detail")
            for title, goal in step.goals:
                self.plan.insert("end", "•  ", "goal", title, ("goal", "quest"), (f"  {goal}" if goal else "") + "\n", "goal")
        self.plan.configure(state="disabled")

    def picked_title(self):
        picked = self.tree.selection()
        return self.titles.get(picked[0]) if picked else None

    def other_kind(self, title):
        return MAIN if kind_of(title, self.moved) == BEESMAS else BEESMAS

    def picked_changed(self):
        title = self.picked_title()
        self.move_button.configure(state="normal" if title else "disabled",
                                   text=f"Move to {self.other_kind(title) if title else BEESMAS}")

    def move(self):
        title = self.picked_title()
        if not title:
            return
        self.moved[title.lower().replace("’", "'")] = self.other_kind(title)
        self.settings.save("moved", self.moved)
        self.refresh()

    # ---------- reading ----------

    def paste(self):
        image = ImageGrab.grabclipboard()
        if isinstance(image, list):
            image = next((Image.open(path) for path in image
                          if str(path).lower().endswith((".png", ".jpg", ".jpeg", ".bmp"))), None)
        if not isinstance(image, Image.Image):
            messagebox.showinfo(APP_TITLE, "There's no screenshot on the clipboard. Take one with Win+Shift+S first.")
            return
        import quest_scan

        self.set_status("Reading your quests...")
        self.update_idletasks()
        try:
            log = quest_scan.read_photos([image.convert("RGB")], "pasted", from_game=False)
        except Exception as problem:
            self.set_status("Couldn't read the quests.")
            messagebox.showwarning(APP_TITLE, f"Couldn't read the quests: {problem}")
            return
        self.take_log(log)

    def start_scan(self):
        if tracker.roblox_window() is None:
            messagebox.showinfo(APP_TITLE, "Couldn't find the Roblox window. Open Bee Swarm Simulator first.")
            return
        if not self.shell.begin_scan(self):
            return
        self.set_status("Reading your quests — hands off the mouse and keyboard. Press Esc to stop.")
        self.banner.show()
        threading.Thread(target=self.worker, daemon=True).start()

    def worker(self):
        from bss_abort import ScanStopped
        from quest_scan import scan_quests

        try:
            self.result = ("ok", scan_quests(self.mark_photos_ready))
        except ScanStopped:
            self.result = ("stopped", None)
        except SystemExit as stop:
            self.result = ("error", str(stop.code))
        except Exception as problem:
            self.result = ("error", f"{type(problem).__name__}: {problem}")

    def mark_photos_ready(self):
        self.photos_ready = True

    def poll(self):
        if self.photos_ready:
            self.photos_ready = False
            self.banner.hide()
            self.set_status("Photos taken — the game is yours again. Reading them in the background…")
            self.shell.photos_taken(self)
        if self.result is not None:
            result, self.result = self.result, None
            self.finish_scan(*result)
        self.poll_id = self.after(POLL_MS, self.poll)

    def finish_scan(self, kind, payload):
        self.banner.hide()
        self.shell.end_scan(self, kind == "ok")
        if kind == "ok":
            self.take_log(payload)
            return
        self.shell.bring_to_front()
        if kind == "stopped":
            self.set_status("Stopped reading quests (Esc).")
        else:
            self.set_status("Couldn't read the quests.")
            messagebox.showwarning(APP_TITLE, payload)

    def take_log(self, log):
        self.quests = quests_from(log)
        self.refresh()
        if not log:
            self.set_status("Nothing read. Make sure the quest log is open and not covered.")
            return
        left = sum(not goal.done for quest in self.quests for goal in quest.goals)
        self.set_status(f"Read {len(self.quests)} quest{'' if len(self.quests) == 1 else 's'} with {left} "
                        f"goal{'' if left == 1 else 's'} left.")
