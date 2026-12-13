import ctypes
import json
import os
import re
import socket
import sys
import threading
import tkinter as tk
import tkinter.font as tkfont
import urllib.request
from tkinter import colorchooser, messagebox, simpledialog

REFRESH_MS = 10000
BASE_DIR = os.path.dirname(os.path.abspath(__file__))
CONFIG_PATH = os.path.join(BASE_DIR, "tickbar_config.json")
CRYPTO = {"BTC", "ETH", "SOL", "XRP", "DOGE", "ADA", "LINK", "LTC", "BCH", "AVAX"}


def http_get(url, headers=None):
    req = urllib.request.Request(
        url, headers=headers or {"User-Agent": "Mozilla/5.0"}
    )
    with urllib.request.urlopen(req, timeout=6) as resp:
        return resp.read()


def fetch_tencent(code):
    text = http_get(f"https://qt.gtimg.cn/q={code}").decode("gbk", errors="ignore")
    body = text.split('"', 2)[1]
    f = body.split("~")
    if len(f) < 33 or not f[3]:
        raise ValueError("empty quote")
    return float(f[3]), float(f[32])


def fetch_sina_us(symbol):
    text = http_get(
        f"https://hq.sinajs.cn/list=gb_{symbol.lower()}",
        {"User-Agent": "Mozilla/5.0", "Referer": "https://finance.sina.com.cn"},
    ).decode("gbk", errors="ignore")
    f = text.split('"', 2)[1].split(",")
    return float(f[1]), float(f[2])


def fetch_crypto(symbol):
    inst = symbol if "-" in symbol else f"{symbol}-USDT"
    data = json.loads(
        http_get(f"https://www.okx.com/api/v5/market/ticker?instId={inst}")
    )["data"][0]
    price = float(data["last"])
    open24 = float(data["open24h"])
    return price, (price - open24) / open24 * 100


def fetch_symbol(symbol):
    s = symbol.strip().upper()
    if s in CRYPTO or s.endswith("-USDT"):
        return fetch_crypto(s)
    if re.fullmatch(r"(SH|SZ|HK)\d{5,6}", s):
        return fetch_tencent(s.lower())
    try:
        return fetch_tencent("us" + s)
    except Exception:
        return fetch_sina_us(s)


def format_price(price):
    if price >= 10000:
        return f"{price:,.0f}"
    if price >= 100:
        return f"{price:.2f}"
    return f"{price:.3f}".rstrip("0").rstrip(".")


class FloatWindow:
    def __init__(self):
        self.config = self.load_config()
        self.symbols = self.config.get("symbols") or ["SPCX", "NVDA", "SNDK", "BTC"]
        self.font_size = self.config.get("font_size", 10)
        self.show_pct = self.config.get("show_pct", True)
        self.color_mode = self.config.get("color_mode", "white")
        self.custom_color = self.config.get("custom_color", "#ffffff")
        self.layout = self.config.get("layout", "vertical")
        self.line_spacing = self.config.get("line_spacing", 16)
        self.col_gap = self.config.get("col_gap", 6)
        self.per_row = self.config.get("per_row", 2)
        self.show_arrow = self.config.get("show_arrow", True)
        self.name_color = self.config.get("name_color", "#ffffff")
        self.price_color = self.config.get("price_color", "#ffd60a")
        self.pct_color = self.config.get("pct_color", "#64d2ff")
        if "name_color" not in self.config:
            self.color_mode = "parts"
        self.data = {}
        self.root = tk.Tk()
        self.root.title("TickBar")
        self.root.overrideredirect(True)
        self.root.attributes("-topmost", self.config.get("topmost", True))
        self.root.configure(bg="#010101")
        try:
            self.root.attributes("-transparentcolor", "#010101")
        except Exception:
            self.root.attributes("-alpha", 0.92)
        x = self.config.get("x")
        y = self.config.get("y")
        if x is None or y is None:
            x = self.root.winfo_screenwidth() - 520
            y = self.root.winfo_screenheight() - 36
        self.root.geometry(f"+{x}+{y}")

        self.canvas = tk.Canvas(
            self.root, bg="#010101", highlightthickness=0, cursor="fleur"
        )
        self.canvas.pack()
        self.canvas.bind("<ButtonPress-1>", self.drag_start)
        self.canvas.bind("<B1-Motion>", self.drag_move)
        self.canvas.bind("<ButtonRelease-1>", self.drag_end)
        self.canvas.bind("<Button-3>", self.show_menu)
        self.canvas.bind("<Double-Button-1>", lambda e: self.refresh())
        self.render_all()

        self.menu = tk.Menu(self.root, tearoff=0)
        self.menu.add_command(label="添加代码...", command=self.add_symbol)
        self.delete_menu = tk.Menu(self.menu, tearoff=0)
        self.menu.add_cascade(label="删除代码", menu=self.delete_menu)
        self.sort_menu = tk.Menu(self.menu, tearoff=0)
        self.menu.add_cascade(label="排序代码", menu=self.sort_menu)
        self.menu.add_command(label="立即刷新", command=self.refresh)
        display_menu = tk.Menu(self.menu, tearoff=0)
        self.menu.add_cascade(label="显示", menu=display_menu)
        self.pct_var = tk.BooleanVar(value=self.show_pct)
        display_menu.add_checkbutton(
            label="显示涨跌百分比", variable=self.pct_var, command=self.toggle_pct
        )
        self.arrow_var = tk.BooleanVar(value=self.show_arrow)
        display_menu.add_checkbutton(
            label="显示涨跌箭头", variable=self.arrow_var, command=self.toggle_arrow
        )
        size_menu = tk.Menu(display_menu, tearoff=0)
        for size in (9, 10, 11, 12, 13, 14):
            size_menu.add_command(
                label=f"{size} 号", command=lambda v=size: self.set_font_size(v)
            )
        display_menu.add_cascade(label="字体大小", menu=size_menu)
        color_menu = tk.Menu(display_menu, tearoff=0)
        color_menu.add_command(label="名称颜色...", command=lambda: self.pick_part_color("name"))
        color_menu.add_command(label="价格颜色...", command=lambda: self.pick_part_color("price"))
        color_menu.add_command(label="百分比颜色...", command=lambda: self.pick_part_color("pct"))
        color_menu.add_separator()
        color_menu.add_command(label="三色默认（白/黄/青）", command=self.reset_part_colors)
        color_menu.add_command(label="全部白色", command=lambda: self.set_color_mode("white"))
        color_menu.add_command(label="价格绿涨红跌", command=lambda: self.set_color_mode("rg"))
        display_menu.add_cascade(label="字体颜色", menu=color_menu)
        layout_menu = tk.Menu(display_menu, tearoff=0)
        layout_menu.add_command(label="每行个数...", command=self.ask_per_row)
        display_menu.add_cascade(label="排版", menu=layout_menu)
        spacing_menu = tk.Menu(display_menu, tearoff=0)
        spacing_menu.add_command(label="行距...", command=self.ask_line_spacing)
        spacing_menu.add_command(label="名称与价格间距...", command=self.ask_col_gap)
        display_menu.add_cascade(label="间距", menu=spacing_menu)
        self.top_var = tk.BooleanVar(value=self.config.get("topmost", True))
        self.menu.add_checkbutton(
            label="置顶显示", variable=self.top_var, command=self.toggle_top
        )
        self.menu.add_separator()
        self.menu.add_command(label="退出", command=self.close)

        self.drag_x = 0
        self.drag_y = 0
        self.refresh()
        self.root.after(REFRESH_MS, self.tick)
        self.root.after(500, self.keep_topmost)
        self.root.mainloop()

    def rebuild_labels(self):
        self.render_all()

    def _font(self):
        return tkfont.Font(family="Microsoft YaHei UI", size=self.font_size)

    def _parts(self, symbol):
        item = self.data.get(symbol)
        if item is None:
            return symbol, "...", "", "", self.name_color, self.price_color, self.pct_color, self.price_color
        if item is False:
            return symbol, "获取失败", "", "", self.name_color, "#ffb340", self.pct_color, "#ffb340"
        price, pct = item
        rg = "#3ddc84" if pct > 0 else "#ff6259" if pct < 0 else "#ffffff"
        if self.color_mode == "white":
            name_color = price_color = pct_color = "#ffffff"
        elif self.color_mode == "rg":
            name_color, price_color, pct_color = "#ffffff", rg, rg
        elif self.color_mode == "custom":
            name_color = price_color = pct_color = self.custom_color
        else:
            name_color, price_color, pct_color = (
                self.name_color, self.price_color, self.pct_color,
            )
        pct_color = rg
        pct_text = ""
        if self.show_pct:
            sign = "+" if pct > 0 else ""
            pct_text = f"{sign}{pct:.2f}%"
        if pct > 0:
            arrow, arrow_color = "↑", "#3ddc84"
        elif pct < 0:
            arrow, arrow_color = "↓", "#ff6259"
        else:
            arrow, arrow_color = "", price_color
        return symbol, format_price(price), pct_text, arrow, name_color, price_color, pct_color, arrow_color

    def load_config(self):
        try:
            with open(CONFIG_PATH, "r", encoding="utf-8") as fh:
                return json.load(fh)
        except Exception:
            return {}

    def save_config(self):
        self.config["x"] = self.root.winfo_x()
        self.config["y"] = self.root.winfo_y()
        self.config["topmost"] = bool(self.top_var.get())
        self.config["symbols"] = self.symbols
        self.config["font_size"] = self.font_size
        self.config["show_pct"] = self.show_pct
        self.config["color_mode"] = self.color_mode
        self.config["custom_color"] = self.custom_color
        self.config["layout"] = self.layout
        self.config["line_spacing"] = self.line_spacing
        self.config["col_gap"] = self.col_gap
        self.config["per_row"] = self.per_row
        self.config["show_arrow"] = self.show_arrow
        self.config["name_color"] = self.name_color
        self.config["price_color"] = self.price_color
        self.config["pct_color"] = self.pct_color
        try:
            with open(CONFIG_PATH, "w", encoding="utf-8") as fh:
                json.dump(self.config, fh, ensure_ascii=False)
        except Exception:
            pass

    def add_symbol(self):
        code = simpledialog.askstring(
            "添加代码",
            "美股直接填代码，如 AAPL、NVDA\n"
            "A股填 sh600519 / sz000001\n"
            "港股填 hk00700\n"
            "加密货币填 BTC、ETH 或 XXX-USDT",
            parent=self.root,
        )
        if not code:
            return
        code = code.strip().upper()
        if code in self.symbols:
            messagebox.showinfo("提示", f"{code} 已经在列表里了", parent=self.root)
            return
        self.symbols.append(code)
        self.rebuild_labels()
        self.save_config()
        self.refresh()

    def delete_symbol(self, code):
        if len(self.symbols) <= 1:
            messagebox.showinfo("提示", "至少保留一个代码", parent=self.root)
            return
        self.symbols.remove(code)
        self.rebuild_labels()
        self.save_config()
        self.refresh()

    def move_symbol(self, symbol, action):
        index = self.symbols.index(symbol)
        self.symbols.pop(index)
        if action == "up":
            index = max(0, index - 1)
        elif action == "down":
            index = min(len(self.symbols), index + 1)
        elif action == "first":
            index = 0
        else:
            index = len(self.symbols)
        self.symbols.insert(index, symbol)
        self.render_all()
        self.save_config()

    def ask_order(self):
        text = simpledialog.askstring(
            "手动排序",
            "按想要的顺序填写代码，空格或逗号分隔",
            initialvalue=" ".join(self.symbols),
            parent=self.root,
        )
        if not text:
            return
        codes = [c.strip().upper() for c in re.split(r"[\s,，]+", text) if c.strip()]
        codes = list(dict.fromkeys(codes))
        if not codes:
            return
        self.symbols = codes
        self.render_all()
        self.save_config()
        self.refresh()

    def show_menu(self, event):
        self.delete_menu.delete(0, "end")
        for symbol in self.symbols:
            self.delete_menu.add_command(
                label=symbol, command=lambda s=symbol: self.delete_symbol(s)
            )
        self.sort_menu.delete(0, "end")
        self.sort_menu.add_command(label="手动排序...", command=self.ask_order)
        self.sort_menu.add_separator()
        for symbol in self.symbols:
            sub = tk.Menu(self.sort_menu, tearoff=0)
            sub.add_command(label="上移一位", command=lambda s=symbol: self.move_symbol(s, "up"))
            sub.add_command(label="下移一位", command=lambda s=symbol: self.move_symbol(s, "down"))
            sub.add_command(label="移到最前", command=lambda s=symbol: self.move_symbol(s, "first"))
            sub.add_command(label="移到最后", command=lambda s=symbol: self.move_symbol(s, "last"))
            self.sort_menu.add_cascade(label=symbol, menu=sub)
        self.menu.tk_popup(event.x_root, event.y_root)

    def keep_topmost(self):
        if self.top_var.get():
            try:
                user32 = ctypes.windll.user32
                hwnd = user32.GetAncestor(self.root.winfo_id(), 2)
                if not hwnd:
                    hwnd = self.root.winfo_id()
                user32.SetWindowPos(
                    hwnd, -2, 0, 0, 0, 0, 0x0001 | 0x0002 | 0x0010
                )
                user32.SetWindowPos(
                    hwnd, -1, 0, 0, 0, 0, 0x0001 | 0x0002 | 0x0010 | 0x0040
                )
                user32.BringWindowToTop(hwnd)
            except Exception:
                self.root.attributes("-topmost", False)
                self.root.attributes("-topmost", True)
                self.root.lift()
        self.root.after(500, self.keep_topmost)

    def tick(self):
        self.refresh()
        self.root.after(REFRESH_MS, self.tick)

    def refresh(self):
        threading.Thread(target=self._refresh_worker, daemon=True).start()

    def _refresh_worker(self):
        for symbol in list(self.symbols):
            try:
                self.data[symbol] = fetch_symbol(symbol)
            except Exception:
                self.data[symbol] = False
            self.root.after(0, lambda s=symbol: self.render(s))

    def render(self, symbol):
        self.render_all()

    def render_all(self):
        if not hasattr(self, "canvas"):
            return
        font = self._font()
        rows = [self._parts(symbol) for symbol in self.symbols]
        symbol_w = max(font.measure(r[0]) for r in rows)
        price_w = max(font.measure(r[1]) for r in rows)
        pct_w = max([font.measure(r[2]) for r in rows] + [0])
        arrow_w = font.measure("↑") if self.show_arrow else 0
        block_w = (
            symbol_w + self.col_gap + price_w
            + (self.col_gap + pct_w if self.show_pct else 0)
            + (4 + arrow_w if self.show_arrow else 0)
        )
        cols = max(1, min(self.per_row, len(rows)))
        grid_rows = (len(rows) + cols - 1) // cols
        width = block_w * cols + 12 + 16 * (cols - 1)
        height = self.line_spacing * grid_rows + 4
        self.canvas.config(width=width, height=height)
        self.canvas.delete("all")
        for i, (name, price, pct_text, arrow, name_color, price_color, pct_color, arrow_color) in enumerate(rows):
            x0 = 6 + (i % cols) * (block_w + 16)
            y = 2 + self.line_spacing * (i // cols) + self.line_spacing / 2
            x = x0
            self.canvas.create_text(x, y, text=name, font=font, fill=name_color, anchor="w")
            x += symbol_w + self.col_gap
            self.canvas.create_text(
                x + price_w, y, text=price, font=font, fill=price_color, anchor="e"
            )
            x += price_w
            if self.show_pct:
                x += self.col_gap
                self.canvas.create_text(
                    x + pct_w, y, text=pct_text, font=font, fill=pct_color, anchor="e"
                )
                x += pct_w
            x += 4
            if arrow and self.show_arrow:
                self.canvas.create_text(
                    x, y, text=arrow, font=font, fill=arrow_color, anchor="w"
                )

    def toggle_pct(self):
        self.show_pct = bool(self.pct_var.get())
        self.render_all()
        self.save_config()

    def toggle_arrow(self):
        self.show_arrow = bool(self.arrow_var.get())
        self.render_all()
        self.save_config()

    def set_font_size(self, size):
        self.font_size = size
        self.render_all()
        self.save_config()

    def ask_line_spacing(self):
        value = simpledialog.askinteger(
            "行距", "两排之间的行距（像素，越小越紧）",
            initialvalue=self.line_spacing, minvalue=10, maxvalue=40,
            parent=self.root,
        )
        if value:
            self.line_spacing = value
            self.render_all()
            self.save_config()

    def ask_col_gap(self):
        value = simpledialog.askinteger(
            "列间距", "名称与价格之间的间距（像素，越小越紧）",
            initialvalue=self.col_gap, minvalue=0, maxvalue=40,
            parent=self.root,
        )
        if value is not None:
            self.col_gap = value
            self.render_all()
            self.save_config()

    def set_color_mode(self, mode, color=None):
        self.color_mode = mode
        if color:
            self.custom_color = color
        self.render_all()
        self.save_config()

    def pick_part_color(self, part):
        current = {
            "name": self.name_color,
            "price": self.price_color,
            "pct": self.pct_color,
        }[part]
        title = {"name": "名称颜色", "price": "价格颜色", "pct": "百分比颜色"}[part]
        _, hex_color = colorchooser.askcolor(
            color=current, title=title, parent=self.root
        )
        if hex_color:
            if part == "name":
                self.name_color = hex_color
            elif part == "price":
                self.price_color = hex_color
            else:
                self.pct_color = hex_color
            self.color_mode = "parts"
            self.render_all()
            self.save_config()

    def reset_part_colors(self):
        self.name_color = "#ffffff"
        self.price_color = "#ffd60a"
        self.pct_color = "#64d2ff"
        self.color_mode = "parts"
        self.render_all()
        self.save_config()

    def pick_color(self):
        _, hex_color = colorchooser.askcolor(
            color=self.custom_color, title="选择字体颜色", parent=self.root
        )
        if hex_color:
            self.set_color_mode("custom", hex_color)

    def ask_per_row(self):
        value = simpledialog.askinteger(
            "每行个数", "每行显示几个代码",
            initialvalue=self.per_row, minvalue=1, maxvalue=10,
            parent=self.root,
        )
        if value:
            self.per_row = value
            self.render_all()
            self.save_config()

    def set_layout(self, layout):
        self.layout = layout
        self.render_all()
        self.save_config()

    def toggle_top(self):
        self.root.attributes("-topmost", bool(self.top_var.get()))
        self.save_config()

    def drag_start(self, event):
        self.drag_x = event.x_root - self.root.winfo_x()
        self.drag_y = event.y_root - self.root.winfo_y()

    def drag_move(self, event):
        self.root.geometry(f"+{event.x_root - self.drag_x}+{event.y_root - self.drag_y}")

    def drag_end(self, event):
        self.save_config()

    def close(self):
        self.save_config()
        self.root.destroy()


if __name__ == "__main__":
    if "--once" in sys.argv:
        for symbol in sys.argv[sys.argv.index("--once") + 1:] or ["SPCX", "BTC"]:
            price, pct = fetch_symbol(symbol)
            print(f"{symbol} {format_price(price)} {pct:+.2f}%")
        sys.exit(0)
    lock = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    try:
        lock.bind(("127.0.0.1", 47831))
        lock.listen(1)
    except OSError:
        sys.exit(0)
    FloatWindow()
