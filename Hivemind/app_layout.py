import re
import tkinter as tk
from tkinter import ttk

WIDE_WIDTH = 1180
MEDIUM_WIDTH = 760
RESIZE_DELAY_MS = 60
MIN_WRAP = 60
WINDOW_KEY = "window"
SAVE_DELAY_MS = 600
WRAP_GAP = 6
WHEEL_STEP = 120
SCROLLING_CLASSES = ("Treeview", "Text", "Listbox")
FIT_CHECK_MS = 700
NUMBER = re.compile(r"[+x-]?(\d[\d,]*(?:\.\d+)?)(?:\s?([KMBTQ])\b)?")
SLOT = re.compile(r"(\d+)-(\d+)")
UNITS = {None: 1, "K": 1e3, "M": 1e6, "B": 1e9, "T": 1e12, "Q": 1e15}
SCAN_BUTTON_WIDTH = 17
RANKS = {"None": 0, "Little": 1, "Low": 1, "Some": 2, "Medium": 2, "High": 3, "Key": 4}
UNKNOWN = ("", "—", "?")
GEOMETRY = re.compile(r"(\d+)x(\d+)\+?(-?\d+)\+?(-?\d+)")


def width_mode(width):
    if width >= WIDE_WIDTH:
        return "wide"
    return "medium" if width >= MEDIUM_WIDTH else "narrow"


def auto_wrap(label, margin=6):
    label.bind("<Configure>", lambda e: label.configure(wraplength=max(e.width - margin, MIN_WRAP)), add="+")


def clear_grid(frame, size=4):
    for widget in frame.grid_slaves():
        widget.grid_forget()
    for i in range(size):
        frame.rowconfigure(i, weight=0, minsize=0, uniform="")
        frame.columnconfigure(i, weight=0, minsize=0, uniform="")


def flow(frame, widgets, per_row, gap):
    clear_grid(frame, max(len(widgets), per_row))
    for i, widget in enumerate(widgets):
        row, column = divmod(i, per_row)
        widget.grid(row=row, column=column, sticky="nsew", padx=(0 if column == 0 else gap, 0),
                    pady=(0 if row == 0 else gap, 0))
    for column in range(per_row):
        frame.columnconfigure(column, weight=1, uniform="flow")


def watch_size(window, relayout):
    pending = {"id": None}

    def later(event):
        if event.widget is not window:
            return
        if pending["id"] is not None:
            window.after_cancel(pending["id"])
        pending["id"] = window.after(RESIZE_DELAY_MS, run)

    def run():
        pending["id"] = None
        relayout()

    window.bind("<Configure>", later, add="+")
    return pending


def _on_screen(window, geometry):
    match = GEOMETRY.fullmatch(geometry)
    if not match:
        return False
    width, height, x, y = (int(v) for v in match.groups())
    screen_w, screen_h = window.winfo_screenwidth(), window.winfo_screenheight()
    return width >= 200 and height >= 150 and -width + 80 < x < screen_w - 80 and -10 < y < screen_h - 80


def remember_window(window, load_settings, save_setting):
    saved = load_settings().get(WINDOW_KEY) or {}
    if saved.get("geometry") and _on_screen(window, saved["geometry"]):
        window.geometry(saved["geometry"])
    if saved.get("zoomed"):
        window.after_idle(lambda: window.state("zoomed"))
    pending = {"id": None}

    def store():
        pending["id"] = None
        try:
            state = window.state()
            entry = dict(load_settings().get(WINDOW_KEY) or {})
            if state == "normal":
                entry["geometry"] = window.geometry()
            if state in ("normal", "zoomed"):
                entry["zoomed"] = state == "zoomed"
                save_setting(WINDOW_KEY, entry)
        except Exception:
            pass

    def later(event):
        if event.widget is not window:
            return
        if pending["id"] is not None:
            window.after_cancel(pending["id"])
        pending["id"] = window.after(SAVE_DELAY_MS, store)

    window.bind("<Configure>", later, add="+")


def scan_buttons(parent, text, scan, reset, busy=False):
    """The top-right pair every page has: a small Reset, then its scan button. Returns the scan button."""
    ttk.Button(parent, text="Reset", style="Small.TButton", command=reset).pack(side="left")
    button = ttk.Button(parent, text=text, style="Accent.TButton", width=SCAN_BUTTON_WIDTH, command=scan,
                        state="disabled" if busy else "normal")
    button.pack(side="left")
    return button


def wrap_row(frame, widgets, style, gap=WRAP_GAP, limit=None):
    rows, state = [], {"plan": None}

    def place(event=None):
        width = limit() if limit else frame.winfo_width()
        if width <= 1:
            return
        plan, used = [], None
        for widget in widgets:
            need = widget.winfo_reqwidth()
            if used is None or used + gap + need > width:
                plan.append([])
                used = -gap
            plan[-1].append(widget)
            used += gap + need
        signature = [[str(w) for w in row] for row in plan]
        if signature == state["plan"]:
            return
        state["plan"] = signature
        for widget in widgets:
            widget.pack_forget()
        for row in rows:
            row.destroy()
        rows.clear()
        for index, group in enumerate(plan):
            row = ttk.Frame(frame, style=style)
            row.pack(anchor="w", fill="x", pady=(0 if index == 0 else gap, 0))
            rows.append(row)
            for position, widget in enumerate(group):
                widget.pack(in_=row, side="left", padx=(0 if position == 0 else gap, 0))
                widget.lift(row)

    frame.bind("<Configure>", place, add="+")
    frame.after_idle(place)
    return place


def sort_number(text):
    """The number a table cell stands for ("36.14 T", "5 *", "x3", a hive slot, or a rank like High), or None."""
    if text in RANKS:
        return RANKS[text]
    slot = SLOT.fullmatch(text)
    if slot:
        return int(slot[1]) * 1000 + int(slot[2])
    found = NUMBER.match(text)
    if not found:
        return None
    return float(found[1].replace(",", "")) * UNITS[found[2]] * (-1 if text[0] == "-" else 1)


def sort_order(values, descending=False):
    """The positions of the values in sorted order. A column that's mostly numbers sorts by number.

    Whatever has no number, or nothing in it, stays last both ways."""
    values = [str(value).strip() for value in values]
    filled = [i for i, value in enumerate(values) if value not in UNKNOWN]
    if len({values[i] for i in filled}) == 1:   # a mark that's there or not, like the star for gifted
        return sorted(range(len(values)), key=lambda i: i in filled, reverse=descending)
    numbers = {i: number for i in filled if (number := sort_number(values[i])) is not None}
    if 2 * len(numbers) >= len(filled):
        order = sorted(numbers, key=numbers.get, reverse=descending)
    else:
        order = sorted(filled, key=lambda i: values[i].lower(), reverse=descending)
    placed = set(order)
    return order + [i for i in range(len(values)) if i not in placed]


class Sorter:
    """Sorts a table when its column names are clicked: up, then down, then back to the order it was filled in.

    The page keeps one per table and calls apply each time it has filled the table, so the sorting lasts."""

    def __init__(self, newest_first=None):
        self.column, self.descending = None, False
        self.newest_first = newest_first   # a date column with no year in it, already filled newest first

    def apply(self, tree):
        parents = ("",) + tree.get_children()
        self.tree, self.filled = tree, {parent: tree.get_children(parent) for parent in parents}
        self.striped = any("odd" in tree.item(row, "tags") for row in tree.get_children())
        self.names = {column: tree.heading(column, "text").rstrip(" ▲▼↕") for column in tree["columns"]}
        if "tree" in [str(part) for part in tree["show"]]:
            self.names["#0"] = tree.heading("#0", "text").rstrip(" ▲▼↕")
        for column in self.names:
            tree.heading(column, command=lambda c=column: self.click(c))
        self.arrange()

    def click(self, column):
        if column != self.column:
            self.column, self.descending = column, False
        elif not self.descending:
            self.descending = True
        else:
            self.column, self.descending = None, False
        self.arrange()
        self.tree.yview_moveto(0)

    def arrange(self):
        tree = self.tree
        for column, name in self.names.items():
            arrow = "↕" if column != self.column else "▼" if self.descending else "▲"
            if len(name) <= 2:   # no room beside a "#" or "✓"
                text = name if arrow == "↕" else arrow
            else:
                text = f"{name} {arrow}"
            tree.heading(column, text=text)
        for parent, rows in self.filled.items():
            if self.column in self.names:
                if self.column == self.newest_first:
                    order = range(len(rows)) if self.descending else reversed(range(len(rows)))
                else:
                    order = sort_order([tree.item(row, "text") if self.column == "#0" else tree.set(row, self.column)
                                        for row in rows], self.descending)
                rows = [rows[i] for i in order]
            for index, row in enumerate(rows):
                tree.move(row, parent, index)
                if self.striped:
                    tags = [tag for tag in tree.item(row, "tags") if tag != "odd"]
                    tree.item(row, tags=["odd"] * (index % 2 and "chosen" not in tags) + tags)


_AREAS = []


def _wheel(event):
    # One wheel handler for the whole app, passed to whichever scroll area is on screen
    for area in list(_AREAS):
        try:
            showing = area.canvas.winfo_ismapped()
        except tk.TclError:
            _AREAS.remove(area)
            continue
        if showing:
            area.wheel(event)
            return


class ScrollArea:
    def __init__(self, parent, background):
        self.canvas = tk.Canvas(parent, background=background, highlightthickness=0, bd=0)
        self.bar = ttk.Scrollbar(parent, orient="vertical", command=self.canvas.yview)
        self.canvas.configure(yscrollcommand=self.bar.set)
        self.inner = tk.Frame(self.canvas, background=background, bd=0)
        self.item = self.canvas.create_window(0, 0, window=self.inner, anchor="nw")
        self.canvas.pack(side="left", fill="both", expand=True)
        self.canvas.bind("<Configure>", lambda e: self.fit())
        self.inner.bind("<Configure>", lambda e: self.canvas.after_idle(self.fit))
        self.canvas.bind_all("<MouseWheel>", _wheel)
        _AREAS.append(self)
        self.scrolling = False
        self.last_need = None
        self.watch_id = self.canvas.after(FIT_CHECK_MS, self.watch)
        self.canvas.bind("<Destroy>", self.stop, add="+")

    def stop(self, event=None):
        if self in _AREAS:
            _AREAS.remove(self)
        if self.watch_id is not None:
            try:
                self.canvas.after_cancel(self.watch_id)
            except tk.TclError:
                pass
            self.watch_id = None

    def watch(self):
        try:
            need = self.inner.winfo_reqheight()
        except tk.TclError:
            return
        if need != self.last_need:
            self.last_need = need
            self.fit()
        self.watch_id = self.canvas.after(FIT_CHECK_MS, self.watch)

    def fit(self):
        try:
            width, height = self.canvas.winfo_width(), self.canvas.winfo_height()
        except tk.TclError:
            return
        if width <= 1:
            return
        need = self.inner.winfo_reqheight()
        self.canvas.itemconfigure(self.item, width=width, height=max(height, need))
        self.canvas.configure(scrollregion=(0, 0, width, max(height, need)))
        scrolling = need > height + 1
        if scrolling != self.scrolling:
            self.scrolling = scrolling
            if scrolling:
                self.bar.pack(side="right", fill="y", before=self.canvas)
            else:
                self.bar.pack_forget()
                self.canvas.yview_moveto(0)

    def wheel(self, event):
        if not self.scrolling:
            return
        try:
            if event.widget.winfo_class() in SCROLLING_CLASSES:
                return
        except (AttributeError, tk.TclError):
            return
        self.canvas.yview_scroll(-int(event.delta / WHEEL_STEP), "units")
