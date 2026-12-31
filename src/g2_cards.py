"""Cards Clai puts on the Even G2 display, and the pictures some of them need.

The glasses have one font at one size and no colour, so most cards travel as
data and the app lays them out: that is sharp and shows up at once. Big
numbers, line charts and HTML are drawn here as 16-level grey pictures, cut
into the four tiles the display allows. Until a picture is ready the card
shows its `text`.
"""

import asyncio
import base64
import collections
import io
import ipaddress
import logging
import re
import time
from urllib.parse import urlsplit

logger = logging.getLogger("talos.g2.cards")

KINDS = ("text", "list", "table", "bars", "number", "line", "html")
MAX_CARDS = 10
MAX_ROWS = 60
MAX_COLUMNS = 4
WIDTH, HEIGHT = 576, 208  # the picture area between the title and the hint
TILE_W, TILE_H = 288, 104
MAX_PICTURE_PAGES = 4


# ---------------------------------------------------------------------------
# What a card may hold
# ---------------------------------------------------------------------------

def _clip(value, limit: int) -> str:
    if value is None or isinstance(value, (dict, list)):
        return ""
    return re.sub(r"[ \t]+", " ", str(value)).strip()[:limit]


def _line(value, limit: int = 120) -> str:
    return " ".join(_clip(value, limit).split())


def _number(value) -> float | None:
    if isinstance(value, bool):
        return None
    try:
        number = float(re.sub(r"[,%$€£\s]", "", str(value)))
    except ValueError:
        return None
    return number if abs(number) < 1e15 else None  # also refuses nan and inf


def _rows(value, what: str) -> list:
    if not isinstance(value, list) or not value:
        raise ValueError(f"{what} must be a non-empty list")
    return value[:MAX_ROWS]


def make_card(args: dict) -> dict:
    """A clean card from whatever the model sent. ValueError says what to fix."""
    kind = str(args.get("kind") or "text").strip().lower()
    if kind not in KINDS:
        raise ValueError(f"kind must be one of: {', '.join(KINDS)}")
    card = {
        "id": re.sub(r"[^\w-]", "-", _line(args.get("id"), 40)),
        "kind": kind, "title": _line(args.get("title"), 80) or "Clai", "text": _clip(args.get("text"), 1500), "pages": 0,
    }
    if kind == "text":
        if not card["text"]:
            raise ValueError("text is required for a text card")
    elif kind == "list":
        items = []
        for item in _rows(args.get("items"), "items"):
            item = item if isinstance(item, dict) else {"text": item}
            text = _line(item.get("text") or item.get("label"), 200)
            if text:
                items.append({"text": text, "done": bool(item["done"]) if item.get("done") is not None else None})
        if not items:
            raise ValueError('items need text, like [{"text": "Buy milk", "done": false}]')
        card["items"] = items
    elif kind == "table":
        rows = [[_line(c, 60) for c in row[:MAX_COLUMNS]] for row in _rows(args.get("rows"), "rows") if isinstance(row, list)]
        columns = [_line(c, 40) for c in (args.get("columns") or [])[:MAX_COLUMNS]]
        width = max([len(columns), *map(len, rows)], default=0)
        if not rows or not width:
            raise ValueError('rows must be lists of cells, like [["Mon", "12°"], ["Tue", "15°"]]')
        card["columns"] = columns + [""] * (width - len(columns)) if columns else []
        card["rows"] = [row + [""] * (width - len(row)) for row in rows]
    elif kind == "bars":
        items = []
        for item in _rows(args.get("items"), "items"):
            value = _number(item.get("value")) if isinstance(item, dict) else None
            if value is None:
                raise ValueError('each bar needs a number, like {"label": "Disk", "value": 87, "display": "87%"}')
            items.append({"label": _line(item.get("label"), 40), "value": max(0.0, value),
                          "display": _line(item.get("display"), 16) or f"{value:g}"})
        card["items"] = items
        card["max"] = max(_number(args.get("max")) or 0, *(i["value"] for i in items)) or 1
    elif kind == "number":
        card.update(value=_line(args.get("value"), 12), label=_line(args.get("label"), 60), note=_line(args.get("note"), 80))
        if not card["value"]:
            raise ValueError("value is required for a number card")
        card["text"] = card["text"] or "\n".join(filter(None, (f"{card['value']}  {card['label']}".strip(), card["note"])))
    elif kind == "line":
        points = [_number(p) for p in _rows(args.get("points"), "points")]
        if len(points) < 2 or None in points:
            raise ValueError("points must be at least two numbers, oldest first")
        card.update(points=points, label=_line(args.get("label"), 60),
                    start=_line(args.get("start"), 20), end=_line(args.get("end"), 20))
        card["text"] = card["text"] or f"{card['label'] or 'Latest'}: {points[-1]:g}  (low {min(points):g}, high {max(points):g})"
    elif kind == "html":
        card["html"] = str(args.get("html") or "").strip()[:20000]
        if not card["html"]:
            raise ValueError("html is required for an html card")
        card["text"] = card["text"] or "Drawing…"
    return card


# ---------------------------------------------------------------------------
# Drawing
# ---------------------------------------------------------------------------

def _font(size: int):
    from PIL import ImageFont

    return ImageFont.load_default(size)


def _fit(draw, text: str, size: int, width: int):
    """The largest font up to `size` that keeps `text` inside `width`."""
    while size > 18 and draw.textlength(text, font=_font(size)) > width:
        size -= 4
    return _font(size)


def draw_number(card: dict):
    from PIL import Image, ImageDraw

    image = Image.new("L", (WIDTH, HEIGHT))
    draw = ImageDraw.Draw(image)
    below = [t for t in (card["label"], card["note"]) if t]
    draw.text((WIDTH / 2, 62 if below else HEIGHT / 2), card["value"], fill=255, anchor="mm",
              font=_fit(draw, card["value"], 116 if below else 150, WIDTH - 24))
    for i, text in enumerate(below):
        draw.text((WIDTH / 2, 148 + i * 34), text, fill=(210, 140)[i], anchor="mm", font=_fit(draw, text, 28, WIDTH - 24))
    return image


def draw_line(card: dict):
    from PIL import Image, ImageDraw

    points = card["points"]
    low, high = min(points), max(points)
    image = Image.new("L", (WIDTH, HEIGHT))
    draw = ImageDraw.Draw(image)
    left, right, top, bottom = 8, WIDTH - 118, 34, HEIGHT - 32
    draw.text((left, 4), card["label"], fill=170, font=_font(20))
    for y in (top, (top + bottom) // 2, bottom):
        draw.line((left, y, right, y), fill=51)
    span = (high - low) or 1
    xy = [(left + i * (right - left) / (len(points) - 1), bottom - (p - low) / span * (bottom - top) if high > low else (top + bottom) / 2)
          for i, p in enumerate(points)]
    draw.line(xy, fill=255, width=3, joint="curve")
    x, y = xy[-1]
    draw.ellipse((x - 6, y - 6, x + 6, y + 6), fill=255)
    latest = f"{points[-1]:g}"
    draw.text((right + 14, min(max(y, top + 8), bottom - 8)), latest, fill=255, anchor="lm", font=_fit(draw, latest, 34, WIDTH - right - 16))
    # The scale, unless the latest value is written right there.
    for value, at in ((high, top), (low, bottom)):
        if high > low and abs(y - at) > 30:
            draw.text((right + 14, at), f"{value:g}", fill=119, anchor="lm", font=_font(18))
    draw.text((left, HEIGHT - 4), card["start"], fill=140, anchor="ls", font=_font(18))
    draw.text((right, HEIGHT - 4), card["end"], fill=140, anchor="rs", font=_font(18))
    return image


def for_glasses(image):
    """Dark backgrounds become unlit, light pages are inverted, and colours
    turn into greys bright enough to see through."""
    from PIL import Image, ImageOps, ImageStat

    if image.mode in ("RGBA", "LA", "P"):
        image = image.convert("RGBA")
        image = Image.alpha_composite(Image.new("RGBA", image.size, "black"), image)
    grey = image.convert("L")
    if ImageStat.Stat(grey).mean[0] > 128:
        grey = ImageOps.invert(grey)
    return grey.point(lambda v: 0 if v < 38 else min(255, int((v - 38) * 1.35) + 30))


def tiles(image) -> list[list[str | None]]:
    """Pages of four base64 PNGs, left to right and top to bottom. None is a
    tile with nothing on it, which the glasses needn't be sent."""
    from PIL import Image

    pages = []
    count = min(MAX_PICTURE_PAGES, max(1, -(-image.height // HEIGHT)))
    for page in range(count):
        sheet = Image.new("L", (WIDTH, HEIGHT))
        sheet.paste(image.crop((0, page * HEIGHT, WIDTH, min(image.height, (page + 1) * HEIGHT))))
        sheet = sheet.point(lambda v: round(v / 17) * 17)
        page_tiles: list[str | None] = []
        for y in (0, TILE_H):
            for x in (0, TILE_W):
                tile = sheet.crop((x, y, x + TILE_W, y + TILE_H))
                if tile.getbbox() is None:
                    page_tiles.append(None)
                    continue
                out = io.BytesIO()
                tile.save(out, "PNG", optimize=True)
                page_tiles.append(base64.b64encode(out.getvalue()).decode())
        if page == 0 or any(page_tiles):
            pages.append(page_tiles)
    return pages


# -- HTML ---------------------------------------------------------------------

_BROWSER_IDLE_S = 300
_browser: dict = {}
_browser_lock = asyncio.Lock()


def _public_address(url: str) -> bool:
    """Pictures from the web are fine; this machine's own network is not."""
    parts = urlsplit(url)
    if parts.scheme in ("data", "blob", "about"):
        return True
    host = (parts.hostname or "").lower()
    if parts.scheme != "https" or "." not in host or host.endswith((".local", ".internal", ".lan", ".ts.net", ".localhost")):
        return False
    try:
        return ipaddress.ip_address(host).is_global
    except ValueError:
        return True


async def _get_browser():
    """Its own headless browser: never the one agents or the user work in."""
    if _browser.get("browser") and _browser["browser"].is_connected():
        return _browser["browser"]
    await close_browser()
    from playwright.async_api import async_playwright

    import browser_automation

    playwright = await async_playwright().start()
    _browser["playwright"] = playwright
    path = browser_automation._default_chrome_path()
    _browser["browser"] = await playwright.chromium.launch(executable_path=path or None, timeout=20000)
    return _browser["browser"]


async def close_browser() -> None:
    browser, playwright = _browser.pop("browser", None), _browser.pop("playwright", None)
    for close in (browser and browser.close, playwright and playwright.stop):
        try:
            if close:
                await close()
        except Exception:
            pass


async def close_idle_browser() -> None:
    async with _browser_lock:
        if _browser and time.monotonic() - _browser.get("used", 0) > _BROWSER_IDLE_S:
            await close_browser()


async def draw_html(html: str, zoom: float = 1.0):
    from PIL import Image

    async with _browser_lock:
        browser = await _get_browser()
        _browser["used"] = time.monotonic()
        page = await browser.new_page(viewport={"width": round(WIDTH / zoom), "height": round(HEIGHT / zoom)}, device_scale_factor=zoom)
        try:
            page.set_default_timeout(8000)

            async def gate(route):
                await (route.continue_() if _public_address(route.request.url) else route.abort())

            await page.route("**/*", gate)
            await page.set_content(
                "<!doctype html><style>html,body{margin:0;background:#000;color:#fff;font:22px/1.3 sans-serif}</style>" + html,
                wait_until="load")
            await page.wait_for_timeout(250)  # scripts and fonts
            shot = await page.screenshot(full_page=True, animations="disabled")
        finally:
            await page.close()
    image = Image.open(io.BytesIO(shot))
    return image.crop((0, 0, WIDTH, min(image.height, HEIGHT * MAX_PICTURE_PAGES)))


async def draw(card: dict) -> list[list[str | None]]:
    if card["kind"] == "html":
        image = for_glasses(await draw_html(card["html"], card.get("zoom", 1.0)))
    else:
        image = await asyncio.to_thread({"number": draw_number, "line": draw_line}[card["kind"]], card)
    return await asyncio.to_thread(tiles, image)


# -- the widget's face ----------------------------------------------------------

_faces: dict[str, str] = {}


def face(mood: str) -> str:
    """Clai's face as a 64 px PNG: "ready", "working" or "asking"."""
    if mood not in _faces:
        from PIL import Image, ImageDraw

        k = 8
        image = Image.new("L", (64 * k, 64 * k))
        draw = ImageDraw.Draw(image)

        def box(*v):
            return [x * k for x in v]

        draw.arc(box(6, 1, 58, 53), 180, 360, fill=140, width=3 * k)
        draw.rounded_rectangle(box(1, 24, 11, 44), 4 * k, fill=140)
        draw.rounded_rectangle(box(53, 24, 63, 44), 4 * k, fill=140)
        draw.rounded_rectangle(box(9, 10, 55, 54), 10 * k, fill=0, outline=255, width=2 * k)
        for x in (23, 41):
            if mood == "working":  # looking down at the work
                draw.rounded_rectangle(box(x - 6, 30, x + 6, 34), 2 * k, fill=255)
            else:
                draw.ellipse(box(x - 5, 25, x + 5, 35), fill=255)
        if mood == "asking":
            draw.ellipse(box(28, 41, 36, 49), outline=255, width=2 * k)
        else:
            draw.rounded_rectangle(box(25, 43, 39, 46), k, fill=200)
        out = io.BytesIO()
        image.resize((64, 64), Image.LANCZOS).save(out, "PNG", optimize=True)
        _faces[mood] = base64.b64encode(out.getvalue()).decode()
    return _faces[mood]


# ---------------------------------------------------------------------------
# Alerts: handed to the Even app one at a time when it polls
# ---------------------------------------------------------------------------

ALERT_TTL_S = 900


class Alerts:
    def __init__(self):
        self._queue: collections.deque = collections.deque(maxlen=20)
        self._taken: collections.deque = collections.deque(maxlen=200)

    def add(self, alert_id: str, title: str, text: str) -> None:
        self._queue.append({"id": alert_id, "title": _line(title, 100), "description": _clip(text, 600) or _line(title, 100), "ts": time.time()})

    def next(self, received: list, questions: list[dict]) -> dict | None:
        """The oldest alert the glasses haven't confirmed. It stays queued
        until they do, so a lost response only means it is sent again."""
        self._taken.extend(str(i)[:256] for i in received[:64] if str(i) not in self._taken)
        now = time.time()
        # A question comes first: someone is waiting, and it times out.
        waiting = [{"id": f"ask-{q['id']}", "title": "Clai needs an answer", "ts": now,
                    "description": _clip(f"{q['text'] or q['title']}\nOpen Clai to answer.", 600)} for q in questions]
        for alert in [*waiting, *self._queue]:
            if alert["id"] not in self._taken and now - alert["ts"] < ALERT_TTL_S:
                return {k: alert[k] for k in ("id", "title", "description")}
        return None
