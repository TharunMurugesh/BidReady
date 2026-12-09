"""HTML -> markdown that keeps what tender pages carry: headings, tables, links, lists and dates.

Standard library only (html.parser), so it runs anywhere the API runs, including serverless. It is not a general
purpose converter: scripts, styles, forms, navigation chrome and hidden elements are dropped, and nested tables are
flattened into the enclosing cell, which is how tender portals lay out their "Latest tenders" blocks.
"""

import re
from html import unescape
from html.parser import HTMLParser
from urllib.parse import urljoin

SKIP = {"script", "style", "noscript", "template", "svg", "canvas", "iframe", "head", "select", "option", "button"}
BLOCK = {"p", "div", "section", "article", "main", "header", "footer", "aside", "nav", "form", "fieldset",
         "address", "figure", "figcaption", "dl", "dt", "dd", "center", "blockquote", "pre"}
VOID = {"br", "hr", "img", "input", "meta", "link", "area", "base", "col", "embed", "source", "track", "wbr"}
_WS = re.compile(r"[ \t\r\f\v ]+")


def _clean(s):
    return _WS.sub(" ", s)


class _Cell:
    __slots__ = ("parts", "header")

    def __init__(self, header):
        self.parts, self.header = [], header


class _Table:
    __slots__ = ("rows", "row", "cell")

    def __init__(self):
        self.rows, self.row, self.cell = [], None, None


class _Converter(HTMLParser):
    def __init__(self, base_url=""):
        super().__init__(convert_charrefs=True)
        self.base = base_url
        self.out = []            # finished markdown chunks
        self.skip = 0            # depth inside SKIP elements
        self.hidden = []         # stack of tags opened with hidden/aria-hidden/display:none
        self.tables = []         # stack of open tables (only the outermost renders; inner ones flatten into its cell)
        self.links = []          # stack of [href, text-start-index]
        self.list_depth = 0
        self.title = ""
        self._in_title = False
        self.pre = 0

    # ----- where text goes -----
    def _sink(self):
        if self.tables and self.tables[0].cell is not None:
            return self.tables[0].cell.parts
        return self.out

    def _emit(self, text):
        self._sink().append(text)

    def _block(self):
        sink = self._sink()
        if sink is self.out:
            sink.append("\n\n")
        else:
            sink.append(" ")

    # ----- parser callbacks -----
    def handle_starttag(self, tag, attrs):
        a = dict(attrs)
        if tag == "title":
            self._in_title = True
            return
        if tag in SKIP:
            if tag not in VOID:
                self.skip += 1
            return
        style = (a.get("style") or "").replace(" ", "").lower()
        if tag not in VOID and ("hidden" in a or a.get("aria-hidden") == "true" or "display:none" in style):
            self.hidden.append(tag)
            return
        if self.skip or self.hidden:
            return
        if tag == "table":
            self.tables.append(_Table())
        elif tag == "tr" and len(self.tables) == 1:
            t = self.tables[0]
            t.row = []
            t.rows.append(t.row)
        elif tag in ("td", "th") and len(self.tables) == 1:
            t = self.tables[0]
            if t.row is None:
                t.row = []
                t.rows.append(t.row)
            t.cell = _Cell(tag == "th")
            t.row.append(t.cell)
        elif tag in ("td", "th"):
            self._emit(" ")
        elif tag in ("h1", "h2", "h3", "h4", "h5", "h6"):
            self._block()
            if self._sink() is self.out:
                self._emit("#" * int(tag[1]) + " ")
        elif tag in ("ul", "ol"):
            self.list_depth += 1
            self._block()
        elif tag == "li":
            if self._sink() is self.out:
                self._emit("\n" + "  " * max(0, self.list_depth - 1) + "- ")
            else:
                self._emit(" ")
        elif tag == "br":
            self._emit("\n" if self._sink() is self.out else " ")
        elif tag == "hr":
            self._emit("\n\n---\n\n")
        elif tag == "a":
            href = (a.get("href") or "").strip()
            if href and not href.lower().startswith(("javascript:", "#", "mailto:")):
                sink = self._sink()
                self.links.append([urljoin(self.base, href), sink, len(sink)])
            else:
                self.links.append(None)
        elif tag in ("strong", "b"):
            self._emit("**")
        elif tag == "pre":
            self.pre += 1
            self._block()
        elif tag in BLOCK:
            self._block()

    def handle_endtag(self, tag):
        if tag == "title":
            self._in_title = False
            return
        if tag in SKIP:
            self.skip = max(0, self.skip - 1)
            return
        if self.hidden:
            if self.hidden[-1] == tag:
                self.hidden.pop()
            return
        if self.skip:
            return
        if tag == "table" and self.tables:
            t = self.tables.pop()
            if not self.tables:
                self._render_table(t)
            else:
                self._emit(" ")
        elif tag in ("td", "th") and len(self.tables) == 1:
            self.tables[0].cell = None
        elif tag == "tr" and len(self.tables) == 1:
            self.tables[0].row = None
        elif tag in ("h1", "h2", "h3", "h4", "h5", "h6"):
            self._block()
        elif tag in ("ul", "ol"):
            self.list_depth = max(0, self.list_depth - 1)
            self._block()
        elif tag == "a" and self.links:
            link = self.links.pop()
            if link and link[1] is self._sink() and link[2] <= len(link[1]):
                sink, start = link[1], link[2]
                text = _clean("".join(sink[start:])).strip()
                del sink[start:]
                sink.append(f"[{text}]({link[0]})" if text else "")
        elif tag in ("strong", "b"):
            self._emit("**")
        elif tag == "pre":
            self.pre = max(0, self.pre - 1)
            self._block()
        elif tag in BLOCK:
            self._block()

    def handle_data(self, data):
        if self._in_title:
            self.title += data
            return
        if self.skip or self.hidden:
            return
        self._emit(data if self.pre else _clean(data))

    # ----- tables -----
    def _render_table(self, t):
        rows = []
        for r in t.rows:
            cells = [_clean("".join(c.parts)).replace("|", "/").replace("\n", " ").strip() for c in r]
            if any(cells):
                rows.append((cells, all(c.header for c in r)))
        if not rows:
            return
        width = max(len(c) for c, _ in rows)
        if width == 1:  # layout table with one column: plain paragraphs read better
            self.out.append("\n\n" + "\n\n".join(c[0] for c, _ in rows if c[0]) + "\n\n")
            return
        norm = [c + [""] * (width - len(c)) for c, _ in rows]
        lines = ["| " + " | ".join(norm[0]) + " |", "|" + "---|" * width]
        lines += ["| " + " | ".join(r) + " |" for r in norm[1:]]
        self.out.append("\n\n" + "\n".join(lines) + "\n\n")


def _tidy(md):
    md = re.sub(r"\*\*\s*\*\*", "", md)
    md = re.sub(r"[ \t]+\n", "\n", md)
    md = re.sub(r"\n[ \t]+(?=[^\s-])", "\n", md)
    md = re.sub(r"\n{3,}", "\n\n", md)
    return md.strip()


def convert(html, base_url=""):
    """-> (title, markdown)"""
    p = _Converter(base_url)
    try:
        p.feed(html or "")
        p.close()
    except Exception:  # malformed markup: keep what was parsed so far
        pass
    while p.tables:  # unclosed tables
        t = p.tables.pop()
        if not p.tables:
            p._render_table(t)
    return _clean(unescape(p.title)).strip(), _tidy("".join(p.out))


def links(markdown):
    """[(text, url)] in document order, for clients that want the page's outgoing links."""
    return re.findall(r"\[([^\]]*)\]\((https?://[^)\s]+)\)", markdown or "")
