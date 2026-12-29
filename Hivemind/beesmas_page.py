import json
import re
import threading
import time
import tkinter as tk
from tkinter import messagebox, ttk

from PIL import Image, ImageGrab, ImageTk

import app_theme as theme
import read_debug
from app_layout import ScrollArea, Sorter, auto_wrap, clear_grid, scan_buttons, watch_size, width_mode, wrap_row
from app_theme import FONT, match_title_bar
from beesmas_icon import make_icon
from beesmas_time import SOURCES, describe, hours_for, in_days, per_hour
from beesmas_shop import costs_in, grab_game, read_catalog, read_shop, tidy_title
from bss_data import DATA_DIR, DISPLAY_NAMES, game_list_key
from bss_tables import fmt_amount

APP_TITLE = "Hivemind"
PAGE_TITLE = "Beesmas"
SHOP_PATH = DATA_DIR / "beesmas_shop.json"
CATALOG_PATH = DATA_DIR / "beesmas_2026.json"   # Bee Bear's Catalog, launch-day prices from bssmeta.org
TICK_MS = 250
WATCH_SECONDS = 1.0
NOTHING_FOUND_SECONDS = 10
PANEL_MIN_HEIGHT = 300
BODY_MIN_HEIGHT = 380
HUGE_WIDTH = 10 ** 6
SUBTITLE_WIDTH = 640
HEADER_ONE_ROW_WIDTH = 980
TICK_COLUMN = "#1"
TICKED, UNTICKED = "☑", "☐"
MARK_COLOURS = {"name": "cyan", "cost": "lime", "other": "gray"}
WATCH_TEXT, STOP_TEXT = "⟳  Scan Shop", "■  Stop"
QUIET_SECONDS = 300
INVENTORY_PATH = DATA_DIR / "bss_inventory.json"
CURRENCIES = ("Snowflake", "Gingerbread Bear")


def load_shop():
    data = json.loads(SHOP_PATH.read_text(encoding="utf-8")) if SHOP_PATH.exists() else {}
    return data.get("items", {}), set(data.get("gathered", []))


def shown(resource):
    return DISPLAY_NAMES.get(resource, resource)


def cost_summary(costs):
    return "  ·  ".join(f"{fmt_amount(name, amount)} {shown(name)}" for name, amount in sorted_costs(costs))


def sorted_costs(costs):
    return sorted(costs.items(), key=lambda part: (game_list_key(part[0]), part[0]))


def typed_number(var):
    text = var.get().replace(",", "").strip()
    return float(text) if re.fullmatch(r"\d+(\.\d+)?", text) else 0


class EditItem(tk.Toplevel):
    """Type in or fix an item: its name, and one cost per line the way the shop writes them."""

    def __init__(self, parent, name="", costs=None):
        parent = parent.winfo_toplevel()
        super().__init__(parent)
        self.title("Shop item")
        self.transient(parent)
        self.resizable(False, False)
        self.configure(background=theme.CARD)
        self.answer = None
        body = ttk.Frame(self, style="Card.TFrame", padding=20)
        body.pack(fill="both", expand=True)
        ttk.Label(body, text="Item name", style="Card.TLabel").pack(anchor="w")
        self.name = ttk.Entry(body, width=40, style="Search.TEntry", font=FONT)
        self.name.insert(0, name)
        self.name.pack(fill="x", pady=(4, 12))
        ttk.Label(body, text="Costs, one per line (e.g. 5B Honey, x150 Snowflake)", style="Card.TLabel").pack(anchor="w")
        self.costs = tk.Text(body, width=40, height=7, font=FONT, background=theme.CARD_ALT, foreground=theme.TEXT,
                             insertbackground=theme.TEXT, bd=0, highlightthickness=0, padx=8, pady=6)
        self.costs.insert("1.0", "\n".join(f"{amount} {resource}" for resource, amount in sorted_costs(costs or {})))
        self.costs.pack(fill="x", pady=(4, 14))
        buttons = ttk.Frame(body, style="Card.TFrame")
        buttons.pack(fill="x")
        ttk.Button(buttons, text="Save", style="Accent.TButton", command=self.ok).pack(side="right")
        ttk.Button(buttons, text="Cancel", style="Ghost.TButton", command=self.destroy).pack(side="right", padx=8)
        self.bind("<Escape>", lambda e: self.destroy())
        match_title_bar(self)
        self.name.focus_set()
        self.grab_set()

    def ok(self):
        name = tidy_title(self.name.get())
        costs, bad = {}, []
        for line in self.costs.get("1.0", "end").splitlines():
            if not line.strip():
                continue
            found = costs_in(line)
            if not found:
                bad.append(line.strip())
            for resource, amount in found:
                costs[resource] = amount
        if not name:
            messagebox.showinfo(APP_TITLE, "Give the item a name.", parent=self)
            return
        if bad:
            messagebox.showinfo(APP_TITLE, "Couldn't make sense of:\n\n" + "\n".join(bad) +
                                "\n\nWrite each cost as an amount and a name, like 150 Snowflake or 5B Honey.", parent=self)
            return
        self.answer = (name, costs)
        self.destroy()

    @classmethod
    def ask(cls, parent, name="", costs=None):
        dialog = cls(parent, name, costs)
        dialog.wait_window()
        return dialog.answer


class BeesmasPage(tk.Frame):
    def __init__(self, master, shell):
        super().__init__(master, background=theme.BG)
        self.shell = shell
        self.shop_sorter, self.total_sorter = Sorter(), Sorter()
        self.items, self.gathered = load_shop()
        self.settings = theme.Section("beesmas")
        saved = self.settings.load()
        self.unlocked = {name for name in saved.get("unlocked", []) if name in SOURCES}
        self.snowbear = tk.StringVar(value=saved.get("snowbear", "1"))
        self.extra = {name: tk.StringVar(value=saved.get(name, "0")) for name in CURRENCIES}
        for key, var in {"snowbear": self.snowbear, **self.extra}.items():
            var.trace_add("write", lambda *_, k=key, v=var: self.estimate_changed(k, v))
        self.stop_when_quiet = False
        self.watching = False
        self.reading = False
        self.last_look = 0
        self.read_result = None
        self.pending = {}
        self.checked = set()
        self.nothing_since = None
        self.saved_nothing = False
        self.shots = 0
        self.debug_folder = None
        self.seeing_text = ""
        self.status_text = "Open the Beesmas shop in the game, press Scan Shop, then scroll slowly down through it."
        self.build()
        self.refresh()
        self.resize_pending = watch_size(self, self.relayout)
        self.tick_id = self.after(TICK_MS, self.tick)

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
        self.panels = [self.build_shop(self.body), self.build_totals(self.body)]
        self.layout_key = None
        self.after_idle(self.relayout)

    def relayout(self):
        width = self.winfo_width() if self.winfo_width() > 1 else self.winfo_reqwidth()
        mode = width_mode(width)
        key = (mode, width >= SUBTITLE_WIDTH, width >= HEADER_ONE_ROW_WIDTH)
        if key == self.layout_key:
            return
        self.layout_key = key
        _, show_subtitle, one_row = key
        self.one_row = one_row
        gap = 12 if mode == "narrow" else 16
        self.outer.configure(padding=(10, 8, 10, 8) if mode == "narrow" else (20, 16, 20, 12))
        self.header_actions.grid_forget()
        if one_row:
            self.header_actions.grid(row=0, column=1, sticky="e")
        else:
            self.header_actions.grid(row=1, column=0, columnspan=2, sticky="ew", pady=(8, 0))
        if show_subtitle:
            self.subtitle.pack(anchor="w")
        else:
            self.subtitle.pack_forget()
        self.body.grid_configure(pady=(gap, 0))
        shop, totals = self.panels
        clear_grid(self.body)
        if mode == "narrow":
            shop.grid(row=0, column=0, sticky="nsew")
            totals.grid(row=1, column=0, sticky="nsew", pady=(10, 0))
            self.body.rowconfigure(0, weight=3, uniform="rows")
            self.body.rowconfigure(1, weight=2, uniform="rows")
            self.body.columnconfigure(0, weight=1)
        else:
            shop.grid(row=0, column=0, sticky="nsew", padx=(0, 12))
            totals.grid(row=0, column=1, sticky="nsew")
            self.body.columnconfigure(0, weight=3, uniform="panels")
            self.body.columnconfigure(1, weight=2, uniform="panels")
            self.body.rowconfigure(0, weight=1)
        rows = self.body.grid_size()[1]
        for row in range(rows):
            self.body.rowconfigure(row, minsize=PANEL_MIN_HEIGHT if rows > 1 else BODY_MIN_HEIGHT)
        self.after_idle(self.wrap_header)
        self.after_idle(self.scroll_area.fit)

    def header_room(self):
        return HUGE_WIDTH if self.one_row else self.header_actions.master.winfo_width()

    def card(self, parent, padding=16):
        return ttk.Frame(parent, style="Card.TFrame", padding=padding)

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
        self.subtitle = ttk.Label(titles, text="Read the Beesmas shop, pick what you want, and see what it all costs",
                                  style="Subtitle.TLabel")
        self.header_actions = ttk.Frame(header, style="App.TFrame")
        self.watch_button = scan_buttons(self.header_actions, STOP_TEXT if self.watching else WATCH_TEXT, self.toggle_watch,
                                         self.clear_list)
        self.wrap_header = wrap_row(self.header_actions, self.header_actions.winfo_children(), "App.TFrame",
                                    limit=self.header_room)
        return header

    def make_tree(self, parent, columns, widths, anchors):
        frame = ttk.Frame(parent, style="Card.TFrame")
        frame.pack(fill="both", expand=True, pady=(12, 0))
        tree = ttk.Treeview(frame, columns=columns, show="headings", selectmode="extended", height=6)
        for column, width, anchor in zip(columns, widths, anchors):
            tree.heading(column, text=column, anchor=anchor)
            tree.column(column, width=width, minwidth=34, stretch=column != columns[0], anchor=anchor)
        tree.tag_configure("odd", background=theme.ROW_ALT)
        tree.tag_configure("ticked", foreground=theme.GREEN)
        yscroll = ttk.Scrollbar(frame, orient="vertical", command=tree.yview)
        tree.configure(yscrollcommand=yscroll.set)
        tree.grid(row=0, column=0, sticky="nsew")
        yscroll.grid(row=0, column=1, sticky="ns")
        frame.rowconfigure(0, weight=1)
        frame.columnconfigure(0, weight=1)
        return tree

    def build_shop(self, parent):
        card = self.card(parent)
        top = ttk.Frame(card, style="Card.TFrame")
        top.pack(fill="x")
        ttk.Label(top, text="Shop items", style="CardTitle.TLabel").pack(side="left")
        self.shop_count = ttk.Label(top, text="0", style="Badge.TLabel")
        self.shop_count.pack(side="right")
        tools = ttk.Frame(card, style="Card.TFrame")
        tools.pack(fill="x", pady=(10, 0))
        self.all_button = ttk.Button(tools, style="Small.TButton", command=self.pick_all)
        wrap_row(tools, [self.all_button,
                         ttk.Button(tools, text="Add 2026 catalog", style="Small.TButton", command=self.add_catalog),
                         ttk.Button(tools, text="Add by hand", style="Small.TButton", command=self.add_by_hand),
                         ttk.Button(tools, text="Paste screenshot", style="Small.TButton", command=self.paste)], "Card.TFrame")
        self.seeing = ttk.Label(card, text="", style="Hint.TLabel", justify="left")
        auto_wrap(self.seeing)
        hint = ttk.Label(card, style="Hint.TLabel", justify="left",
                         text="Tick ☐ to buy it (or Space)  ·  Double-click to fix a misread  ·  Delete removes")
        hint.pack(side="bottom", fill="x", pady=(8, 0))
        auto_wrap(hint)
        self.shop = self.make_tree(card, ("✓", "Item", "Costs"), (34, 170, 320), ("center", "w", "w"))
        self.shop.bind("<Button-1>", self.click_shop)
        self.shop.bind("<Double-1>", self.edit_clicked)
        self.shop.bind("<space>", lambda e: self.toggle_picked(self.shop.selection()))
        self.shop.bind("<Delete>", lambda e: self.remove(self.shop.selection()))
        self.show_seeing(self.seeing_text if self.watching else "")
        self.shop_empty = ttk.Label(card, text="Nothing read yet.\nPress Scan Shop and scroll slowly down through the shop.",
                                    style="Hint.TLabel", justify="center", background=theme.CARD)
        return card

    def build_totals(self, parent):
        card = self.card(parent)
        top = ttk.Frame(card, style="Card.TFrame")
        top.pack(fill="x")
        ttk.Label(top, text="Total needed", style="CardTitle.TLabel").pack(side="left")
        self.picked_count = ttk.Label(top, text="0 picked", style="Badge.TLabel")
        self.picked_count.pack(side="right")
        self.build_time(card).pack(side="bottom", fill="x", pady=(12, 0))
        hint = ttk.Label(card, text="Everything your ticked items cost, added up. Tick each one off as you get it.",
                         style="Hint.TLabel", justify="left")
        hint.pack(side="bottom", fill="x", pady=(8, 0))
        auto_wrap(hint)
        self.totals = self.make_tree(card, ("✓", "Resource", "Needed"), (34, 180, 120), ("center", "w", "e"))
        self.totals.bind("<Button-1>", self.click_total)
        self.totals.bind("<space>", lambda e: self.toggle_gathered(self.totals.selection()))
        self.totals_empty = ttk.Label(card, text="Tick items in the shop list\nto add up what they cost.",
                                      style="Hint.TLabel", justify="center", background=theme.CARD)
        return card

    def build_time(self, parent):
        frame = ttk.Frame(parent, style="Card.TFrame")
        ttk.Label(frame, text="How long it will take", style="CardTitle.TLabel").pack(anchor="w")
        self.time_total = ttk.Label(frame, style="StatValue.TLabel", foreground=theme.HONEY, justify="left")
        self.time_total.pack(fill="x", pady=(4, 4))
        auto_wrap(self.time_total)
        self.time_rows = ttk.Frame(frame, style="Card.TFrame")
        self.time_rows.pack(fill="x", pady=(0, 6))
        for column in range(4):
            self.time_rows.columnconfigure(column, weight=1, uniform="time" if column else "")
        self.time_detail = ttk.Label(frame, style="Hint.TLabel", justify="left")
        self.time_detail.pack(fill="x")
        auto_wrap(self.time_detail)
        ttk.Label(frame, text="Tick what you've unlocked", style="Card.TLabel").pack(anchor="w", pady=(10, 4))
        ticks = ttk.Frame(frame, style="Card.TFrame")
        ticks.pack(fill="x")
        self.source_buttons = {name: ttk.Button(ticks, style="Small.TButton", command=lambda n=name: self.toggle_source(n))
                               for name in SOURCES}
        wrap_row(ticks, list(self.source_buttons.values()), "Card.TFrame")
        self.name_sources()
        boxes = ttk.Frame(frame, style="Card.TFrame")
        boxes.pack(fill="x", pady=(10, 0))
        boxes.columnconfigure(0, weight=1)
        for row, (text, var) in enumerate((("Your Snowbear's level", self.snowbear),
                                           ("Snowflakes an hour from elsewhere", self.extra["Snowflake"]),
                                           ("Gingerbread Bears an hour from elsewhere", self.extra["Gingerbread Bear"]))):
            ttk.Label(boxes, text=text, style="Card.TLabel").grid(row=row, column=0, sticky="w")
            ttk.Entry(boxes, textvariable=var, width=7, style="Search.TEntry", font=FONT, justify="right").grid(
                row=row, column=1, sticky="e", pady=2)
        return frame

    def rebuild(self):
        for child in self.winfo_children():
            child.destroy()
        self.configure(background=theme.BG)
        self.build()
        self.refresh()

    def destroy(self):
        self.after_cancel(self.tick_id)
        if self.resize_pending["id"] is not None:
            self.after_cancel(self.resize_pending["id"])
        super().destroy()

    # ---------- lists ----------

    def totals_needed(self):
        totals = {}
        for info in self.items.values():
            if info.get("picked"):
                for resource, amount in info["costs"].items():
                    totals[resource] = totals.get(resource, 0) + amount
        return totals

    # ---------- time estimate ----------

    def name_sources(self):
        for name, button in self.source_buttons.items():
            button.configure(text=f"{TICKED if name in self.unlocked else UNTICKED}  {name}")

    def toggle_source(self, name):
        self.unlocked ^= {name}
        self.settings.save("unlocked", sorted(self.unlocked))
        self.name_sources()
        self.show_time()

    def estimate_changed(self, key, var):
        self.settings.save(key, var.get())
        self.show_time()

    def on_show(self):
        self.show_time()   # the inventory may have been scanned since

    def show_time(self):
        """Everything gathers at once, so the slowest resource decides the total."""
        have = json.loads(INVENTORY_PATH.read_text(encoding="utf-8")) if INVENTORY_PATH.exists() else {}
        needed = {name: amount for name, amount in self.totals_needed().items() if name not in self.gathered}
        level = typed_number(self.snowbear)
        hours = hours_for(needed, have, per_hour(self.unlocked, level, {name: typed_number(var) for name, var in self.extra.items()}))
        known = {name: time for name, time in hours.items() if time is not None}
        if not hours:
            total = "You have everything your ticked items cost." if self.totals_needed() else "Tick items in the shop list first."
        elif len(known) < len(hours):
            total = "Can't tell yet: nothing below gives " + " or ".join(shown(name) for name in hours if name not in known) + "."
        else:
            slowest = max(known.values())
            total = f"About {describe(slowest)}  ·  {in_days(slowest)}"
        self.time_total.configure(text=total, font=theme.FONT_STAT if hours and len(known) == len(hours) else theme.FONT_BOLD)
        for child in self.time_rows.winfo_children():
            child.destroy()
        rows = [("", "Still to get", "Hours", "Days")] + [
            (shown(name), fmt_amount(name, needed[name] - (have.get(name) or 0)),
             *((describe(known[name]), in_days(known[name])) if name in known else ("—", "—"))) for name in hours]
        for row, cells in enumerate(rows if hours else []):
            for column, text in enumerate(cells):
                ttk.Label(self.time_rows, text=text, style="Card.TLabel" if row else "Hint.TLabel").grid(
                    row=row, column=column, sticky="e" if column else "w", pady=1)
        self.time_detail.configure(text="Days are 24 hours of playing non-stop. You gather everything at once, so the slowest one "
                                        "sets the total. It takes off what your last inventory scan found. Mobs, fields, quests "
                                        "and presents only count if you type them in below." if hours else "")

    def refresh(self):
        picked = [iid for iid in self.shop.selection()]
        self.shop.delete(*self.shop.get_children())
        for i, (name, info) in enumerate(self.items.items()):
            tags = (["odd"] if i % 2 else []) + (["ticked"] if info.get("picked") else [])
            self.shop.insert("", "end", iid=name, tags=tags,
                             values=(TICKED if info.get("picked") else UNTICKED, name, cost_summary(info["costs"])))
        self.shop_sorter.apply(self.shop)
        kept = [iid for iid in picked if self.shop.exists(iid)]
        if kept:
            self.shop.selection_set(kept)
            self.shop.focus(kept[0])
        self.shop_count.configure(text=str(len(self.items)))
        self.all_button.configure(text=f"{TICKED if self.all_picked() else UNTICKED}  Select all")
        self.show_time()
        if self.items:
            self.shop_empty.place_forget()
        else:
            self.shop_empty.place(relx=0.5, rely=0.5, anchor="center")

        ticked = [iid for iid in self.totals.selection()]
        self.totals.delete(*self.totals.get_children())
        totals = self.totals_needed()
        for i, (resource, amount) in enumerate(sorted_costs(totals)):
            done = resource in self.gathered
            tags = (["odd"] if i % 2 else []) + (["ticked"] if done else [])
            self.totals.insert("", "end", iid=resource, tags=tags,
                               values=(TICKED if done else UNTICKED, shown(resource), fmt_amount(resource, amount)))
        self.total_sorter.apply(self.totals)
        kept = [iid for iid in ticked if self.totals.exists(iid)]
        if kept:
            self.totals.selection_set(kept)
            self.totals.focus(kept[0])
        count = sum(1 for info in self.items.values() if info.get("picked"))
        self.picked_count.configure(text=f"{count} picked")
        if totals:
            self.totals_empty.place_forget()
        else:
            self.totals_empty.place(relx=0.5, rely=0.5, anchor="center")

    def save(self):
        SHOP_PATH.parent.mkdir(parents=True, exist_ok=True)
        SHOP_PATH.write_text(json.dumps({"items": self.items, "gathered": sorted(self.gathered)}, indent=2),
                             encoding="utf-8")

    def click_shop(self, event):
        row = self.shop.identify_row(event.y)
        if self.shop.identify_column(event.x) != TICK_COLUMN or not row:
            return None
        return self.toggle_picked([row])

    def click_total(self, event):
        row = self.totals.identify_row(event.y)
        if self.totals.identify_column(event.x) != TICK_COLUMN or not row:
            return None
        return self.toggle_gathered([row])

    def toggle_picked(self, names):
        for name in names:
            if name in self.items:
                self.items[name]["picked"] = not self.items[name].get("picked")
        self.save()
        self.refresh()
        return "break"

    def all_picked(self):
        return bool(self.items) and all(info.get("picked") for info in self.items.values())

    def pick_all(self):
        pick = not self.all_picked()
        for info in self.items.values():
            info["picked"] = pick
        self.save()
        self.refresh()

    def toggle_gathered(self, resources):
        self.gathered ^= set(resources)
        self.save()
        self.refresh()
        return "break"

    def remove(self, names):
        for name in names:
            self.items.pop(name, None)
        self.save()
        self.refresh()
        return "break"

    def clear_list(self):
        if self.items and messagebox.askyesno(APP_TITLE, f"Remove all {len(self.items)} shop items from the list?"):
            self.items, self.gathered = {}, set()
            self.save()
            self.refresh()

    def edit_clicked(self, event):
        row = self.shop.identify_row(event.y)
        if not row:
            return None   # a quick second click on a column name
        if self.shop.identify_column(event.x) == TICK_COLUMN:
            return "break"
        answer = EditItem.ask(self, row, self.items[row]["costs"])
        if answer:
            name, costs = answer
            picked = self.items[row].get("picked", False)
            self.items = {(name if key == row else key): ({"costs": costs, "picked": picked} if key == row else info)
                          for key, info in self.items.items() if key == row or key != name}
            self.save()
            self.refresh()
        return "break"

    def add_by_hand(self):
        answer = EditItem.ask(self)
        if answer:
            name, costs = answer
            self.items[name] = {"costs": costs, "picked": self.items.get(name, {}).get("picked", False)}
            self.save()
            self.refresh()

    def add_catalog(self):
        """Adds Bee Bear's Catalog. Items already in the list keep the price that was read or typed in."""
        catalog = json.loads(CATALOG_PATH.read_text(encoding="utf-8"))
        new = {name: {"costs": costs, "picked": False} for name, costs in catalog.items() if name not in self.items}
        self.items.update(new)
        self.save()
        self.refresh()
        self.set_status(f"Added {len(new)} catalog items. Prices are from launch day, so check them in the game.")

    # ---------- reading the shop ----------

    def show_seeing(self, text):
        """What the watcher sees right now, shown under the list's title only while watching."""
        self.seeing_text = text
        self.seeing.configure(text=text)
        if text:
            self.seeing.pack(fill="x", pady=(6, 0), before=self.shop.master)
        else:
            self.seeing.pack_forget()

    def is_watching(self):
        return self.watching

    def set_status(self, text):
        self.status.configure(text=text)

    def toggle_watch(self):
        if self.watching:
            self.watching = False
            self.watch_button.configure(text=WATCH_TEXT)
            self.show_seeing("")
            self.set_status(f"Stopped scanning the shop. {len(self.items)} items in the list.")
            return
        if grab_game()[0] is None:
            messagebox.showinfo(APP_TITLE, "Couldn't see the Roblox window. Open Bee Swarm Simulator and keep it on screen.")
            return
        self.start_watching()

    def watch_until_quiet(self):
        """Scan everything ends here. It stops by itself if no shop item shows up for a while."""
        if not self.watching:
            self.start_watching()
            self.stop_when_quiet = True
            self.set_status("Everything else is scanned. Now open the Beesmas shop and scroll slowly down through it. This stops by "
                            f"itself after {QUIET_SECONDS // 60} minutes without one.")

    def start_watching(self):
        self.watching = True
        self.stop_when_quiet = False
        self.pending = {}
        self.checked = set()
        self.nothing_since = time.time()
        self.saved_nothing = False
        self.shots = 0
        self.debug_folder = read_debug.folder("beesmas")
        self.watch_button.configure(text=STOP_TEXT)
        self.set_status("Scanning the shop. Scroll slowly down through it in the game; each item is added once it's read. "
                        "Nothing touches your mouse or keyboard.")

    def tick(self):
        now = time.time()
        if self.watching and self.stop_when_quiet and now - self.nothing_since >= QUIET_SECONDS:
            self.toggle_watch()
        if (self.watching and not self.reading and self.shell.scanning is None
                and now - self.last_look >= WATCH_SECONDS):
            self.last_look = now
            self.reading = True
            threading.Thread(target=self.look, daemon=True).start()
        if self.read_result is not None:
            result, self.read_result = self.read_result, None
            self.take_read(*result)
        self.tick_id = self.after(TICK_MS, self.tick)

    def look(self):
        try:
            shot, problem = grab_game()
            reads = (read_catalog(shot) if shot is not None else None) or []
        except Exception as error:
            shot, problem, reads = None, f"{type(error).__name__}: {error}", None
        self.read_result = (shot, problem, reads)
        self.reading = False

    def take_read(self, shot, problem, reads):
        if not self.watching:
            return
        if shot is None:
            self.show_seeing(f"Can't see the game: {problem}")
            return
        items = [read for read in reads if read["name"] and read["costs"]]
        if not items:
            self.show_seeing(self.checked_text("Looking for a shop item…"))
            if not self.saved_nothing and time.time() - self.nothing_since >= NOTHING_FOUND_SECONDS:
                self.saved_nothing = True
                self.save_photo("nothing_found", shot, *reads)
            return
        self.nothing_since = time.time()
        changed = [self.add_read(read["name"], read["costs"], confirmed=self.pending.get(read["name"]) == read["costs"])
                   for read in items]
        self.pending.update({read["name"]: read["costs"] for read in items})
        self.checked.update(read["name"] for read in items if read["name"] in self.items)
        self.show_seeing(self.checked_text("\n".join(f"Seeing: {read['name']}  —  {cost_summary(read['costs'])}" for read in items)))
        if any(changed):
            self.save_photo(f"item_{self.shots + 1:02d}", shot, *items)
            self.shots += 1

    def checked_text(self, text):
        return f"{text}\n{len(self.checked)} of the {len(self.items)} items in your list checked so far" if self.checked else text

    def add_read(self, name, costs, confirmed):
        """Adds or updates an item from one read. A new item, or a changed amount, needs the same read twice in a row,
        so a frame caught mid-flip isn't kept; a cost the reader missed before is filled in from any read that agrees
        on the rest. True if the list changed."""
        old = self.items.get(name)
        if old is None:
            if not confirmed:
                return False
            self.items[name] = {"costs": dict(costs), "picked": False}
            message = f"Added {name}."
        else:
            merged = {**old["costs"], **costs}
            agrees = all(old["costs"][k] == v for k, v in costs.items() if k in old["costs"])
            if merged == old["costs"] or not (agrees or confirmed):
                return False
            old["costs"] = merged if agrees else dict(costs)
            message = f"Updated {name}."
        self.save()
        self.refresh()
        self.set_status(f"{message} {len(self.items)} items so far. Keep scrolling, or press Stop when done.")
        return True

    def save_photo(self, stem, shot, *reads):
        if self.debug_folder is None:
            self.debug_folder = read_debug.folder("beesmas")
        marks = [(box, MARK_COLOURS[kind], text) for read in reads for box, kind, text in read["marks"]]
        try:
            read_debug.save_marked(self.debug_folder / f"{stem}.png", shot, marks)
        except OSError:
            pass

    def paste(self):
        image = ImageGrab.grabclipboard()
        if isinstance(image, list):
            image = next((Image.open(path) for path in image
                          if str(path).lower().endswith((".png", ".jpg", ".jpeg", ".bmp"))), None)
        if not isinstance(image, Image.Image):
            messagebox.showinfo(APP_TITLE, "There's no screenshot on the clipboard. Take one with Win+Shift+S first.")
            return
        image = image.convert("RGB")
        self.set_status("Reading the screenshot…")
        self.update_idletasks()
        try:
            catalog = read_catalog(image)
            read = read_shop(image) if catalog is None else None
        except Exception as error:
            messagebox.showwarning(APP_TITLE, f"Couldn't read the screenshot: {error}")
            return
        self.debug_folder = self.debug_folder or read_debug.folder("beesmas")
        self.save_photo("pasted", image, *([read] if catalog is None else catalog))
        if catalog is not None:
            for item in catalog:
                self.add_read(item["name"], item["costs"], confirmed=True)
            self.set_status(f"Read {', '.join(item['name'] for item in catalog)}." if catalog else
                            "No whole shop item in that screenshot. Get its name and its cost both in the picture.")
            return
        if not read["costs"]:
            self.set_status("No shop item found in that screenshot (it's saved in screenshots/beesmas as pasted.png).")
            return
        answer = EditItem.ask(self, read["name"] or "", read["costs"])
        if answer:
            name, costs = answer
            self.items[name] = {"costs": costs, "picked": self.items.get(name, {}).get("picked", False)}
            self.save()
            self.refresh()
            self.set_status(f"Added {name}.")
