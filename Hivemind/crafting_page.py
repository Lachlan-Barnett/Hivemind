import json
import queue
import threading
import tkinter as tk
from datetime import datetime
from tkinter import messagebox, ttk
from tkinter.font import Font

from PIL import Image, ImageTk

import app_theme as theme
import crafting_reset as reset
from app_layout import ScrollArea, auto_wrap, clear_grid, flow, watch_size, width_mode, wrap_row
from app_theme import FONT, FONT_BOLD, FONT_MONO, match_title_bar
from crafting_icon import make_icon
from scan_banner import ScanBanner
from scan_log import LOG
from bss_crafting import (
    INVENTORY_PATH, ITEM_NUMBERS, ITEMS_BY_STAGE, LAST_SCAN_PATH, NOTE_PATH, SELECTION_PATH, matches_search,
    record_typed_in_last_scan,
)
from bss_data import DATA_DIR, DISPLAY_NAMES, FINAL_ITEMS, ITEM_INFO
from bss_tables import (
    compute, fmt_amount, game_list_key, inventory_rows, read_in_latest_scan, render_craft_now, resource_rows,
    RESOURCE_COLUMNS, scan_items, totals_for, tracked_items, write_note,
)

APP_TITLE = "Hivemind"
PAGE_TITLE = "Crafting"
PREVIEW_ZOOM = 2
POLL_MS = 100

ALL_TYPES = "All"
CHIPS_PER_ROW = 4
CHIP_MIN_WIDTH = 100
PANEL_MIN_HEIGHT = 300
BODY_MIN_HEIGHT = 380
HUGE_WIDTH = 10 ** 6
SUBTITLE_WIDTH = 640
HEADER_ONE_ROW_WIDTH = 1000
PLACEHOLDER = "Search items or types…"
BOUGHT_PATH = DATA_DIR / "bss_bought.json"
TICK_COLUMN = "#1"
TICKED, UNTICKED = "☑", "☐"
RESOURCE_TABLE_COLUMNS = 6
DETAILS_FROM = 5   # How To Get is repeated under the table, where a long one fits
CELL_PADDING = 18
MIN_COLUMN_WIDTH = 30
LIST_WIDTH = 370
MIN_LAST_COLUMN = 140


def markdown_rows(text):
    rows = [line for line in text.splitlines() if line.startswith("|")]
    table = [[cell.strip() for cell in row.strip("|").split("|")] for row in rows]
    return table[0], table[2:]


def load_json(path, default):
    return json.loads(path.read_text(encoding="utf-8")) if path.exists() else default


class AskWithPicture(tk.Toplevel):
    def __init__(self, parent, title, image, question):
        parent = parent.winfo_toplevel()
        super().__init__(parent)
        self.title(title)
        self.transient(parent)
        self.resizable(False, False)
        self.configure(background=theme.CARD)
        self.answer = None
        body = ttk.Frame(self, style="Card.TFrame", padding=20)
        body.pack(fill="both", expand=True)
        ttk.Label(body, text=title, style="CardTitle.TLabel").pack(anchor="w")
        big = image.resize((image.width * PREVIEW_ZOOM, image.height * PREVIEW_ZOOM), Image.NEAREST)
        self.photo = ImageTk.PhotoImage(big)
        tk.Label(body, image=self.photo, background=theme.CARD_ALT, bd=0, padx=6, pady=6).pack(pady=12)
        ttk.Label(body, text=question, style="Card.TLabel", wraplength=560, justify="left").pack(anchor="w")
        self.entry = ttk.Entry(body, width=40, style="Search.TEntry", font=FONT)
        self.entry.pack(fill="x", pady=(8, 14))
        self.entry.focus_set()
        buttons = ttk.Frame(body, style="Card.TFrame")
        buttons.pack(fill="x")
        ttk.Button(buttons, text="Save", style="Accent.TButton", command=self.ok).pack(side="right")
        ttk.Button(buttons, text="Skip", style="Ghost.TButton", command=self.skip).pack(side="right", padx=8)
        ttk.Button(buttons, text="Skip the rest", style="Ghost.TButton", command=self.skip_rest).pack(side="left")
        self.bind("<Return>", lambda e: self.ok())
        self.bind("<Escape>", lambda e: self.skip_rest())
        match_title_bar(self)
        self.grab_set()

    def ok(self):
        self.answer = self.entry.get().strip()
        self.destroy()

    def skip(self):
        self.answer = ""
        self.destroy()

    def skip_rest(self):
        self.answer = None
        self.destroy()

    @classmethod
    def ask(cls, parent, title, image, question):
        dialog = cls(parent, title, image, question)
        dialog.wait_window()
        return dialog.answer


class CraftingPage(tk.Frame):
    def __init__(self, master, shell):
        super().__init__(master, background=theme.BG)
        self.shell = shell
        self.settings = theme.Section("crafting")
        self.selection = load_json(SELECTION_PATH, [])
        self.bought = set(load_json(BOUGHT_PATH, []))
        self.font, self.bold = Font(font=FONT), Font(font=FONT_BOLD)
        self.type_filter = ALL_TYPES
        self.inventory_sort = (None, False)   # (column, descending); no column is the game's own order
        self.log_queue = queue.Queue()
        self.scan_result = None
        self.scanning = False
        self.photos_ready = False
        self.build()
        self.refresh()
        self.resize_pending = watch_size(self, self.relayout)
        self.banner = ScanBanner(self)
        self.poll_id = self.after(POLL_MS, self.poll_log)

    # ---------- layout ----------

    def build(self):
        self.build_status_bar()
        self.one_row = False
        self.scroll_area = ScrollArea(self, theme.BG)
        self.outer = ttk.Frame(self.scroll_area.inner, style="App.TFrame")
        self.outer.pack(fill="both", expand=True)
        self.outer.columnconfigure(0, weight=1)
        self.outer.rowconfigure(1, weight=1)
        self.build_header(self.outer).grid(row=0, column=0, sticky="ew")
        self.body = ttk.Frame(self.outer, style="App.TFrame")
        self.body.grid(row=1, column=0, sticky="nsew")
        self.panels = [self.build_catalogue(self.body), self.build_tables(self.body)]
        self.layout_key = None
        self.after_idle(self.relayout)

    def relayout(self):
        width = self.winfo_width()
        if width <= 1:
            width = self.winfo_reqwidth()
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

        catalogue, tables = self.panels
        clear_grid(self.body)
        catalogue.pack_propagate(mode != "wide")   # or its contents would push it past LIST_WIDTH
        if mode == "narrow":
            for row, (panel, weight) in enumerate(zip(self.panels, (2, 3))):
                panel.grid(row=row, column=0, sticky="nsew", pady=(0 if row == 0 else 10, 0))
                self.body.rowconfigure(row, weight=weight, uniform="rows")
            self.body.columnconfigure(0, weight=1)
        else:
            catalogue.grid(row=0, column=0, sticky="nsew")
            tables.grid(row=0, column=1, sticky="nsew", padx=(12, 0))
            if mode == "wide":
                catalogue.configure(width=LIST_WIDTH)
                self.body.columnconfigure(1, weight=1)
            else:
                self.body.columnconfigure(0, weight=2, uniform="panels")
                self.body.columnconfigure(1, weight=3, uniform="panels")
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
        self.subtitle = ttk.Label(titles, text="Bee Swarm Simulator crafting planner & inventory scanner",
                                  style="Subtitle.TLabel")
        self.header_actions = ttk.Frame(header, style="App.TFrame")
        ttk.Button(self.header_actions, text="Reset", style="Ghost.TButton", command=self.reset).pack(side="left", padx=(0, 10))
        self.scan_button = ttk.Button(self.header_actions, text="⟳  Scan Inventory", style="Accent.TButton",
                                      command=self.start_scan, state="disabled" if self.scanning else "normal")
        self.scan_button.pack(side="left")
        self.wrap_header = wrap_row(self.header_actions, self.header_actions.winfo_children(), "App.TFrame",
                                    limit=self.header_room)
        return header

    def build_catalogue(self, parent):
        card = self.card(parent)
        top = ttk.Frame(card, style="Card.TFrame")
        top.pack(fill="x")
        ttk.Label(top, text="All items", style="CardTitle.TLabel").pack(side="left")
        self.catalogue_count = ttk.Label(top, text="", style="Badge.TLabel")
        self.catalogue_count.pack(side="right")

        self.search = tk.StringVar()
        self.search_box = ttk.Entry(card, textvariable=self.search, style="Search.TEntry", font=FONT)
        self.search_box.pack(fill="x", pady=(12, 8))
        self.search_box.bind("<FocusIn>", self.clear_placeholder)
        self.search_box.bind("<FocusOut>", self.show_placeholder)
        self.search_box.bind("<Down>", lambda e: self.focus_list(self.items))
        self.show_placeholder()
        self.last_search = ""
        self.search.trace_add("write", lambda *_: self.search_changed())

        chips = ttk.Frame(card, style="Card.TFrame")
        chips.pack(fill="x", pady=(0, 8))
        self.chip_buttons = {}
        types = [ALL_TYPES] + list(dict.fromkeys(ITEM_INFO[n]["category"] for n in ITEMS_BY_STAGE))
        for name in types:
            self.chip_buttons[name] = ttk.Button(chips, text=name, style="Chip.TButton",
                                                 command=lambda n=name: self.set_type(n))
        self.chip_buttons[ALL_TYPES].configure(style="ChipOn.TButton")
        chip_layout = {"per_row": None}

        def reflow_chips(event):
            per_row = max(2, min(CHIPS_PER_ROW, event.width // CHIP_MIN_WIDTH))
            if per_row != chip_layout["per_row"]:
                chip_layout["per_row"] = per_row
                flow(chips, list(self.chip_buttons.values()), per_row, 4)

        chips.bind("<Configure>", reflow_chips)
        flow(chips, list(self.chip_buttons.values()), CHIPS_PER_ROW, 4)

        bottom = ttk.Frame(card, style="Card.TFrame")
        bottom.pack(side="bottom", fill="x", pady=(10, 0))
        hint = ttk.Label(bottom, text="Double-click or Enter: choose or remove an item\nClick ☐ or press Space: mark it as owned",
                         style="Hint.TLabel", justify="left")
        hint.pack(fill="x", pady=(0, 8))
        auto_wrap(hint)
        buttons = ttk.Frame(bottom, style="Card.TFrame")
        buttons.pack(fill="x")
        wrap_row(buttons, [ttk.Button(buttons, text="Choose / Remove", style="Small.TButton", command=self.toggle_chosen),
                           ttk.Button(buttons, text="Remove All", style="Small.TButton", command=self.remove_all)], "Card.TFrame")
        self.items = self.make_tree(card, ("Owned", "#", "Item", "Type"), (58, 26, 142, 96), anchors=("center", "e", "w", "w"))
        for column, width in (("Owned", 58), ("#", 26), ("Type", 96)):
            self.items.column(column, width=width, minwidth=width, stretch=False)
        self.items.tag_configure("bought", foreground=theme.GREEN)
        self.items.tag_configure("chosen", foreground=theme.PURPLE, background=theme.PURPLE_CELL)
        self.items.bind("<Button-1>", self.click_item)
        self.items.bind("<Double-1>", self.double_click_item)
        self.items.bind("<Return>", lambda e: self.toggle_chosen())
        self.items.bind("<space>", lambda e: self.toggle_bought(self.items.selection()))
        return card

    def remember_tab(self, load, save):
        saved = load().get("tab")
        names = [self.tabs.tab(tab, "text") for tab in self.tabs.tabs()]
        if saved in names and saved != "Scan Log":
            self.tabs.select(names.index(saved))

        def changed(event):
            name = self.tabs.tab(self.tabs.select(), "text")
            if name != "Scan Log":
                save("tab", name)

        self.tabs.bind("<<NotebookTabChanged>>", changed, add="+")

    def build_tables(self, parent):
        card = self.card(parent, padding=(8, 8, 8, 8))
        self.tabs = ttk.Notebook(card, takefocus=False)
        self.tabs.pack(fill="both", expand=True)
        self.inventory = self.make_inventory_tab()
        self.item_costs = self.make_tab("Items")
        self.resources = self.make_resources_tab()
        self.craft_now = self.make_tab("Craft Now")
        log_frame = ttk.Frame(self.tabs, style="Card.TFrame", padding=10)
        self.tabs.add(log_frame, text="Scan Log")
        self.after_idle(lambda: self.remember_tab(self.settings.load, self.settings.save))
        self.log = tk.Text(log_frame, wrap="word", font=FONT_MONO, state="disabled", background=theme.CARD_ALT, height=8,
                           foreground=theme.TEXT, insertbackground=theme.TEXT, bd=0, highlightthickness=0, padx=12, pady=10)
        self.log.pack(fill="both", expand=True)
        self.log.tag_configure("header", foreground=theme.HONEY, font=("Cascadia Mono", 9, "bold"))
        self.log_tab = log_frame
        return card

    def build_status_bar(self):
        bar = tk.Frame(self, background=theme.CARD, bd=0)
        bar.pack(fill="x", side="bottom")
        self.status = ttk.Label(bar, text="Pick items, then scan your inventory. Press Esc during a scan to stop it.",
                                style="Status.TLabel")
        self.status.pack(side="left")
        self.busy = ttk.Progressbar(bar, style="Honey.Horizontal.TProgressbar", mode="indeterminate", length=180)

    def make_tree(self, parent, columns, widths, anchors=None, tree_column=None):
        frame = ttk.Frame(parent, style="Card.TFrame")
        frame.pack(fill="both", expand=True)
        tree = ttk.Treeview(frame, columns=columns, show="tree headings" if tree_column else "headings",
                            selectmode="browse", height=5)
        if tree_column:
            tree.heading("#0", text=tree_column[0], anchor="w")
            tree.column("#0", width=tree_column[1], minwidth=MIN_COLUMN_WIDTH, stretch=True)
        tree.tag_configure("item", font=FONT_BOLD, foreground=theme.HONEY)
        anchors = anchors or ["w"] * len(columns)
        for col, width, anchor in zip(columns, widths, anchors):
            tree.heading(col, text=col, anchor=anchor)
            tree.column(col, width=width, minwidth=MIN_COLUMN_WIDTH, stretch=True, anchor=anchor)
        tree.tag_configure("odd", background=theme.ROW_ALT)
        tree.tag_configure("done", foreground=theme.GREEN)
        tree.tag_configure("warn", foreground=theme.ORANGE)
        tree.tag_configure("muted", foreground=theme.MUTED)
        yscroll = ttk.Scrollbar(frame, orient="vertical", command=tree.yview)
        tree.configure(yscrollcommand=yscroll.set)
        tree.grid(row=0, column=0, sticky="nsew")
        yscroll.grid(row=0, column=1, sticky="ns")
        frame.rowconfigure(0, weight=1)
        frame.columnconfigure(0, weight=1)
        return tree

    def fit_columns(self, tree, widths):
        """Keeps columns next to each other, with spare room after the last. If they don't fit, they all shrink."""
        names = (("#0",) if "tree" in [str(part) for part in tree["show"]] else ()) + tuple(tree["columns"])
        for name in names:
            tree.column(name, stretch=False)

        def fit(event):
            before, last = sum(widths[:-1]), min(widths[-1], MIN_LAST_COLUMN)
            share = min(1, event.width / (before + last))
            sizes = [int(width * share) for width in widths[:-1]]
            for name, size in zip(names, sizes + [event.width - sum(sizes)]):
                tree.column(name, width=max(size, MIN_COLUMN_WIDTH))

        tree.bind("<Configure>", fit)

    def make_tab(self, title):
        frame = ttk.Frame(self.tabs, style="Card.TFrame", padding=10)
        self.tabs.add(frame, text=title)
        note = ttk.Label(frame, style="Hint.TLabel", justify="left")
        note.pack(fill="x", pady=(0, 8))
        auto_wrap(note)
        holder = ttk.Frame(frame, style="Card.TFrame")
        holder.pack(fill="both", expand=True)
        return {"frame": frame, "note": note, "holder": holder, "tree": None}

    def make_inventory_tab(self):
        tab = self.make_tab("Current Inventory")
        row = ttk.Frame(tab["frame"], style="Card.TFrame")
        row.pack(fill="x", pady=(0, 8), before=tab["note"])
        ttk.Label(row, text="Search", style="Card.TLabel").pack(side="left", padx=(0, 10))
        self.inventory_search = tk.StringVar()
        ttk.Entry(row, textvariable=self.inventory_search, style="Search.TEntry", font=FONT).pack(side="left", fill="x", expand=True)
        self.inventory_search.trace_add("write", lambda *_: self.show_inventory())
        return tab

    def make_resources_tab(self):
        tab = self.make_tab("Resources")
        progress = ttk.Frame(tab["frame"], style="Card.TFrame")
        progress.pack(fill="x", pady=(0, 8), before=tab["note"])
        self.done_count = ttk.Label(progress, text="", style="CardTitle.TLabel")
        self.done_count.pack(side="left", padx=(0, 12))
        self.done_bar = ttk.Progressbar(progress, style="Honey.Horizontal.TProgressbar", maximum=100)
        self.done_bar.pack(side="left", fill="x", expand=True)
        self.details = ttk.Label(tab["frame"], style="Details.TLabel", justify="left")   # packed once a resource is clicked
        auto_wrap(self.details, margin=30)
        return tab

    def destroy(self):
        self.after_cancel(self.poll_id)
        if self.resize_pending["id"] is not None:
            self.after_cancel(self.resize_pending["id"])
        super().destroy()

    def rebuild(self):
        for child in self.winfo_children():
            child.destroy()
        self.configure(background=theme.BG)
        self.build()
        self.refresh()

    # ---------- search & filter ----------

    def search_text(self):
        text = self.search.get().strip()
        return "" if text == PLACEHOLDER else text

    def show_placeholder(self, event=None):
        if not self.search.get():
            self.search_box.configure(foreground=theme.MUTED)
            self.search.set(PLACEHOLDER)

    def clear_placeholder(self, event=None):
        if self.search.get() == PLACEHOLDER:
            self.search.set("")
            self.search_box.configure(foreground=theme.TEXT)

    def search_changed(self):
        if self.search_text() != self.last_search:
            self.last_search = self.search_text()
            self.fill_item_list()

    def set_type(self, name):
        self.type_filter = name
        for chip, button in self.chip_buttons.items():
            button.configure(style="ChipOn.TButton" if chip == name else "Chip.TButton")
        self.fill_item_list()

    # ---------- tables ----------

    def show_table(self, tab, headers, rows, note="", row_tags=None):
        if tab["tree"] is not None:
            tab["tree"].master.destroy()
        tab["note"].configure(text=note)
        if not rows:
            tab["tree"] = None
            return
        widths = [max([self.bold.measure(h)] + [self.font.measure(r[i]) for r in rows]) + CELL_PADDING for i, h in enumerate(headers)]
        tab["tree"] = self.make_tree(tab["holder"], headers, widths)
        self.fit_columns(tab["tree"], widths)
        for i, row in enumerate(rows):
            tags = ["odd"] if i % 2 else []
            if row_tags:
                tags += row_tags(row)
            tab["tree"].insert("", "end", values=row, tags=tags)

    def show_item_costs(self, have):
        tab = self.item_costs
        if tab["tree"] is not None:
            tab["tree"].master.destroy()
            tab["tree"] = None
        if not self.needed():
            tab["note"].configure(text=self.nothing_needed("what each one costs"))
            return
        tab["note"].configure(text="What each item costs on its own. Green = you have enough of that resource for this "
                                   "item by itself (your items share the same stock -- the Resources tab has the combined totals).")
        tree = self.make_tree(tab["holder"], ("Needed", "You Have"), (110, 140), tree_column=("Item / Resource", 250))
        self.fit_columns(tree, [max(self.bold.measure(self.item_title(n)) for n in self.needed()) + 40, 110, 140])
        tab["tree"] = tree
        for name in self.needed():
            info = ITEM_INFO[name]
            parent = tree.insert("", "end", text=self.item_title(name), values=("", ""), open=True, tags=["item"])
            if info.get("requirement"):
                tree.insert(parent, "end", text="    Requirement", values=("", info["requirement"]), tags=["muted"])
            costs = sorted(FINAL_ITEMS[name], key=lambda part: game_list_key(part[0]))
            for i, (resource, amount) in enumerate(costs):
                owned = have.get(resource)
                tags = ["odd"] if i % 2 else []
                if owned is not None and owned >= amount:
                    tags.append("done")
                tree.insert(parent, "end", text=f"    {DISPLAY_NAMES.get(resource, resource)}",
                            values=(fmt_amount(resource, amount), fmt_amount(resource, owned) if owned is not None else "—"),
                            tags=tags)
            if not costs:
                tree.insert(parent, "end", text="    Free", values=("", ""), tags=["muted"])

    @staticmethod
    def item_title(name):
        return f"{name}   ·   {ITEM_INFO[name]['category']}"

    def fill_item_list(self):
        if not hasattr(self, "items"):
            return
        picked, top = self.items.selection(), self.items.yview()[0]
        self.items.delete(*self.items.get_children())
        saved = set(self.selection)
        shown = 0
        for name in ITEMS_BY_STAGE:
            info = ITEM_INFO[name]
            if not matches_search(name, self.search_text()):
                continue
            if self.type_filter != ALL_TYPES and info["category"] != self.type_filter:
                continue
            bought = name in self.bought
            tags = ["chosen"] if name in saved else (["odd"] if shown % 2 else []) + (["bought"] if bought else [])
            self.items.insert("", "end", iid=name, tags=tags,
                              values=(TICKED if bought else UNTICKED, ITEM_NUMBERS[name], name, info["category"]))
            shown += 1
        self.catalogue_count.configure(text=f"{len(self.selection)} chosen  ·  {shown} shown")
        kept = [name for name in picked if self.items.exists(name)]
        if kept:
            self.items.selection_set(kept)
            self.items.focus(kept[0])
            self.items.yview_moveto(top)

    def needed(self):
        """The chosen items still to get: ones ticked as Owned are already paid for."""
        return [name for name in self.selection if name not in self.bought]

    def nothing_needed(self, purpose):
        return "You own everything you've chosen." if self.selection else f"Choose some items to see {purpose}."

    def refresh(self):
        self.fill_item_list()
        have, needed = load_json(INVENTORY_PATH, {}), self.needed()
        self.show_item_costs(have)
        self.show_resources(have, needed)
        self.show_inventory()

    def show_resources(self, have, needed):
        self.details.pack_forget()
        if not needed:
            for tab in (self.resources, self.craft_now):
                self.show_table(tab, [], [], self.nothing_needed("what you need"))
            self.done_count.configure(text="No resources needed")
            self.done_bar.configure(value=0)
            return
        write_note(NOTE_PATH, needed, have, LAST_SCAN_PATH)
        totals = totals_for(needed)
        gross, net = compute(totals, have)
        names = sorted(tracked_items(totals) | ({"Honey"} & set(totals)), key=game_list_key)
        complete = sum(1 for n in names if net.get(n, 0) <= 0)
        self.done_count.configure(text=f"{complete} / {len(names)} resources complete")
        self.done_bar.configure(value=100 * complete / len(names) if names else 0)

        rows = resource_rows(have, gross, net, names, read_in_latest_scan(LAST_SCAN_PATH))
        self.show_table(self.resources, RESOURCE_COLUMNS[:RESOURCE_TABLE_COLUMNS], [r[:RESOURCE_TABLE_COLUMNS] for r in rows],
                        "Click a resource for its recipe.  Green = you have enough.  Orange ⚠ = you need more "
                        "than you can carry at once.  * = from an earlier scan.  — = never scanned.",
                        lambda row: ["done"] if row[2] == "0" else ["warn"] if "⚠" in row[4] else [])
        tree = self.resources["tree"]
        if tree is not None:
            details = dict(zip(tree.get_children(), rows))
            tree.bind("<<TreeviewSelect>>", lambda e: self.show_details(details, tree.selection()))
        table, _, notes = render_craft_now(have, gross, net, names).partition("\n\n")
        self.show_table(self.craft_now, *markdown_rows(table), notes.replace("\n\n", "\n").replace("**", ""),
                        lambda row: ["muted"] if row[1] == "0" else [])

    def show_details(self, details, picked):
        if not picked:
            return
        row = details[picked[0]]
        lines = [f"{column}: {value}" for column, value in zip(RESOURCE_COLUMNS[DETAILS_FROM:], row[DETAILS_FROM:])
                 if value not in ("", "—")]
        self.details.configure(text="\n".join([row[0]] + (lines or ["Nothing more is known about this one."])))
        self.details.pack(side="bottom", fill="x", pady=(8, 0), before=self.resources["holder"])
        self.update_idletasks()
        self.resources["tree"].see(picked[0])   # the panel may have just covered it

    def show_inventory(self):
        rows = load_json(LAST_SCAN_PATH, [])
        note = "No scan yet."
        if rows:
            note = f"Last scan: {datetime.fromtimestamp(LAST_SCAN_PATH.stat().st_mtime):%d %b %Y, %H:%M}"
        column, descending = self.inventory_sort
        shown = inventory_rows(rows, self.inventory_search.get(), column, descending)
        if rows and not shown:
            note += "  ·  Nothing matches your search."
        headers = [name + ("  ↕" if i != column else "  ▼" if descending else "  ▲") for i, name in enumerate(("Resource", "Amount"))]
        self.show_table(self.inventory, headers, shown, note,
                        lambda row: ["warn"] if "read '" in row[1] or "typed" in row[1]
                        else ["muted"] if row[1].startswith(("0 (", "no amount")) else [])
        if self.inventory["tree"] is not None:
            for i, header in enumerate(headers):
                self.inventory["tree"].heading(header, command=lambda i=i: self.sort_inventory(i))

    def sort_inventory(self, column):
        """Each click on a column goes up, then down, then back to the game's order."""
        self.inventory_sort = {(column, False): (column, True), (column, True): (None, False)}.get(self.inventory_sort, (column, False))
        self.show_inventory()

    # ---------- adding & removing ----------

    def focus_list(self, tree, row=None):
        rows = tree.get_children()
        if not rows:
            return "break"
        row = row if row in rows else rows[0]
        tree.focus_set()
        tree.selection_set(row)
        tree.focus(row)
        tree.see(row)
        return "break"

    def toggle_chosen(self):
        picked = self.items.selection()
        if picked:
            self.selection = [n for n in self.selection if n not in picked] + [n for n in picked if n not in self.selection]
            self.save_and_refresh()
        return "break"

    def double_click_item(self, event):
        if self.items.identify_column(event.x) == TICK_COLUMN or not self.items.identify_row(event.y):
            return "break"
        return self.toggle_chosen()

    def click_item(self, event):
        if self.items.identify_column(event.x) != TICK_COLUMN or not self.items.identify_row(event.y):
            return None
        return self.toggle_bought([self.items.identify_row(event.y)])

    def toggle_bought(self, names):
        if not names:
            return "break"
        self.bought ^= set(names)
        self.save_bought()
        self.refresh()
        return "break"

    def save_bought(self):
        BOUGHT_PATH.parent.mkdir(parents=True, exist_ok=True)
        BOUGHT_PATH.write_text(json.dumps(sorted(self.bought), indent=2), encoding="utf-8")

    def remove_all(self):
        if not self.selection:
            return
        if messagebox.askyesno(APP_TITLE, f"Remove all {len(self.selection)} of your chosen items?"):
            self.selection = []
            self.save_and_refresh()

    def save_and_refresh(self):
        SELECTION_PATH.parent.mkdir(parents=True, exist_ok=True)
        SELECTION_PATH.write_text(json.dumps(self.selection, indent=2), encoding="utf-8")
        self.refresh()

    # ---------- scanning ----------

    def set_status(self, text, busy=False):
        self.status.configure(text=text)
        if busy:
            self.busy.pack(side="right", padx=12)
            self.busy.start(12)
        else:
            self.busy.stop()
            self.busy.pack_forget()

    def poll_log(self):
        chunks = []
        while not self.log_queue.empty():
            chunks.append(self.log_queue.get())
        if chunks:
            self.log.configure(state="normal")
            for line in "".join(chunks).splitlines(keepends=True):
                self.log.insert("end", line, ("header",) if line.startswith("=====") else ())
            self.log.see("end")
            self.log.configure(state="disabled")
        if self.photos_ready:
            self.photos_ready = False
            self.photos_taken()
        if self.scan_result is not None:
            result, self.scan_result = self.scan_result, None
            self.finish_scan(result)
        self.poll_id = self.after(POLL_MS, self.poll_log)

    def start_scan(self):
        if not self.shell.begin_scan(self):
            return
        self.scanning = True
        self.scan_button.configure(state="disabled")
        self.set_status("Scanning — hands off the mouse and keyboard. Press Esc to stop.", busy=True)
        self.banner.show()
        self.tabs.select(self.log_tab)
        self.log.configure(state="normal")
        self.log.delete("1.0", "end")
        self.log.configure(state="disabled")
        tracked = scan_items(self.needed())
        threading.Thread(target=self.scan_worker, args=(tracked,), daemon=True).start()

    def scan_worker(self, tracked):
        from bss_abort import ScanStopped
        from bss_scan import run_scan

        LOG.route_to(self.log_queue)
        try:
            self.scan_result = ("ok", tracked, run_scan(tracked, INVENTORY_PATH, LAST_SCAN_PATH, self.mark_photos_ready))
        except ScanStopped:
            self.scan_result = ("stopped", tracked, None)
        except SystemExit as stop:
            self.scan_result = ("error", tracked, str(stop.code))
        except Exception as problem:
            self.scan_result = ("error", tracked, f"{type(problem).__name__}: {problem}")
        finally:
            LOG.route_to(None)

    def mark_photos_ready(self):
        self.photos_ready = True

    def photos_taken(self):
        self.banner.hide()
        self.set_status("Photos taken — the game is yours again. Reading them in the background…", busy=True)
        self.shell.photos_taken(self)

    def finish_scan(self, result):
        kind, tracked, payload = result
        self.banner.hide()
        self.scanning = False
        self.scan_button.configure(state="normal")
        if kind == "stopped":
            self.shell.bring_to_front()
            self.set_status("Scan stopped (Esc). Nothing from it was saved.")
            self.shell.end_scan(self, False)
            return
        if kind == "error":
            self.shell.bring_to_front()
            self.set_status("The scan couldn't finish.")
            messagebox.showwarning(APP_TITLE, payload)
            self.shell.end_scan(self, False)
            return
        inventory, unknown, unread_amounts, honey = payload
        if unknown.cards or unread_amounts.cards or honey is None:
            self.shell.bring_to_front()
        self.learn_unknown_items(unknown, unread_amounts, honey, tracked)
        typed = self.ask_amounts(unread_amounts)
        if honey is None:
            value = self.ask_honey()
            if value is not None:
                typed["Honey"] = value
        if typed:
            inventory = load_json(INVENTORY_PATH, {})
            inventory.update(typed)
            INVENTORY_PATH.write_text(json.dumps(inventory, indent=2), encoding="utf-8")
            record_typed_in_last_scan(typed)
        self.refresh()
        self.tabs.select(self.inventory["frame"])
        self.set_status("Scan finished — tables updated.")
        self.shell.end_scan(self, True)

    def learn_unknown_items(self, unknown, unread_amounts, honey, tracked):
        from bss_learn import canonical_name, save_template
        from bss_scan import reread_saved_photos

        learned = False
        for i, (band, card) in enumerate(unknown.cards, 1):
            answer = AskWithPicture.ask(self, "Unrecognised item", card,
                                        f"Item {i} of {len(unknown.cards)}: which item is this?  (Esc skips the rest)")
            if answer is None:
                break
            if answer:
                save_template(canonical_name(answer), band)
                learned = True
        if learned:
            _, found = reread_saved_photos(honey, tracked, INVENTORY_PATH, LAST_SCAN_PATH)
            unread_amounts.forget(found)

    def ask_amounts(self, unread_amounts):
        from bss_inventory_match import REFERENCE_CARD_WIDTH, parse_quantity
        from bss_learn import learn_amount_digits

        typed = {}
        for name, (shot, card) in unread_amounts.cards.items():
            top, _, bottom = card
            picture = shot.crop((0, top, REFERENCE_CARD_WIDTH, bottom))
            while True:
                answer = AskWithPicture.ask(self, "Amount couldn't be read", picture,
                                            f"{name}: type the amount as the card shows it (e.g. x216 or 5/10)")
                if answer is None:
                    return typed
                if not answer:
                    break
                shown = answer.lower().replace(",", "").replace(" ", "")
                value = parse_quantity(shown)
                if value is None:
                    messagebox.showinfo(APP_TITLE, "Type it like the card shows it, e.g. x216 or 5/10.")
                    continue
                typed[name] = value
                learn_amount_digits(shot, card, shown)
                break
        return typed

    def ask_honey(self):
        from bss_honey import HONEY_SHOT_PATH, learn_honey_digits

        if not HONEY_SHOT_PATH.exists():
            return None
        shot = Image.open(HONEY_SHOT_PATH).convert("RGB")
        strip = shot.crop((shot.width // 4, 0, 3 * shot.width // 4, shot.height))
        while True:
            answer = AskWithPicture.ask(self, "Honey couldn't be read", strip.resize((strip.width // 2, strip.height // 2)),
                                        "Type your current honey as the game shows it (e.g. 12,635,714,530,116)")
            if not answer:
                return None
            digits = answer.replace(",", "").replace(" ", "")
            if digits.isdigit():
                value = int(digits)
                learn_honey_digits(shot, value)
                return value
            messagebox.showinfo(APP_TITLE, "Digits and commas only, please.")

    # ---------- reset ----------

    def reset(self):
        data, notes, learned = reset.player_data(), reset.changed_notes(), reset.learned_templates()
        if not data and not notes and not learned:
            messagebox.showinfo(APP_TITLE, "Nothing to reset — this is already brand new.")
            return
        if data or notes:
            listing = "\n".join(str(p.relative_to(reset.HERE)) for p in data)
            if messagebox.askyesno(APP_TITLE, "Delete your saved items, inventory, scan results and screenshots?\n\n" + listing):
                for path in data:
                    reset.remove(path)
                for note, original in notes:
                    reset.shutil.copyfile(original, note)
        if learned and messagebox.askyesno(
                APP_TITLE, f"Also forget the {len(learned)} item name(s)/digit(s) the scanner learned?\n"
                           "Keeping them helps future scans."):
            for path in learned:
                reset.remove(path)
        self.selection = load_json(SELECTION_PATH, [])
        self.bought = set(load_json(BOUGHT_PATH, []))
        self.refresh()
        self.set_status("Reset done.")


