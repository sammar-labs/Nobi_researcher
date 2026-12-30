"""
pdf_maker_agent.py — NOBI_RESEARCHER ka PDF Export Module (Styled Renderer)
===========================================================================
Research report (Markdown) ko professionally designed PDF me convert karta hai.

Design features:
- Navy title band (topic + date + branding) — first page par
- Numbered section headings (01, 02, ...) accent color ke saath
- Justified paragraphs, proper line-height aur spacing
- Styled tables: navy header row, zebra striping, auto column widths
- Callout boxes for quotes/notes
- Sources section: clickable blue links ke saath
- Page headers/footers, page numbers

Compatibility: fpdf2 2.4.x se 2.8.x tak tested.
Bohat purane versions par graceful fallback (plain text, latin-1 safe).

Usage (main.py se):
    from nobi_researcher.pdf_maker_agent import save_report_as_pdf
    pdf_path = save_report_as_pdf(report_markdown, topic="Quantum Computing")
"""

from __future__ import annotations

import datetime
import re
from pathlib import Path

import fpdf as _fpdf_module
from fpdf import FPDF

# ------------------------------------------------------------------
# Constants
# ------------------------------------------------------------------

PROJECT_ROOT = Path(__file__).resolve().parents[2]
REPORTS_DIR = PROJECT_ROOT / "reports"

# DejaVu font locations (Kali/Debian par default mojood hote hain)
FONT_DIR = Path("/usr/share/fonts/truetype/dejavu")
FONT_REGULAR = FONT_DIR / "DejaVuSans.ttf"
FONT_BOLD = FONT_DIR / "DejaVuSans-Bold.ttf"
FONT_OBLIQUE = FONT_DIR / "DejaVuSansMono-Oblique.ttf"  # italic fallback (Mono)
FONT_OBLIQUE_ALT = FONT_DIR / "DejaVuSans-Oblique.ttf"

# Color palette (RGB tuples)
ACCENT = (15, 55, 105)        # deep navy — headings, title band
ACCENT_MID = (25, 97, 165)    # medium blue — links, accents
ACCENT_LIGHT = (232, 240, 250)  # light blue — quote box fill
ACCENT_BORDER = (170, 198, 230)  # box borders
TEXT_DARK = (38, 50, 66)      # body text
TEXT_MUTED = (110, 120, 132)  # footer/header text
TABLE_HEADER_BG = ACCENT      # table header fill
TABLE_ZEBRA = (243, 246, 250)  # alternate row fill
GRID = (203, 213, 225)        # table grid lines


def _fpdf_version() -> tuple:
    """fpdf2 ka (major, minor, patch) version tuple."""
    try:
        parts = (_fpdf_module.__version__.split(".") + ["0", "0"])[:3]
        return tuple(int(p) for p in parts)
    except Exception:
        return (99, 0, 0)  # unknown -> naya maan lo


# fpdf2 < 2.5 me TTF unicode fonts khud buggy hain — wahan plain text PDF banega
_UNICODE_FONT_SUPPORTED = _fpdf_version() >= (2, 5)
# fpdf2 >= 2.5.2 me multi_cell/cell ka `markdown=True` param mojood hai
_MARKDOWN_PARAM_SUPPORTED = _fpdf_version() >= (2, 5, 2)
# multi_cell ka `link` param bhi 2.5.2 se aaya (purane versions me sirf write() me hai)
_LINK_IN_MULTICELL = _fpdf_version() >= (2, 5, 2)

# ------------------------------------------------------------------
# Emoji / unsupported characters cleanup
# ------------------------------------------------------------------
_EMOJI_RE = re.compile(
    "["
    "\U0001F000-\U0001FAFF"  # emoji blocks
    "\U00002600-\U000027BF"  # misc symbols
    "\U00002B00-\U00002BFF"  # arrows/stars
    "\U0001F1E6-\U0001F1FF"  # flags
    "\uFE0F\u200D"           # variation selectors / ZWJ
    "]"
)

_EMOJI_TEXT_MAP = {
    "⚠️": "[!]",
    "⚠": "[!]",
    "❌": "[X]",
    "✅": "[OK]",
    "✔️": "[OK]",
    "🛠️": "",
    "🛠": "",
    "🔍": "",
    "📄": "",
    "🗑️": "",
    "🔄": "",
    "💡": "",
    "📌": "",
}


def _sanitize(text: str) -> str:
    """Emoji hatayein aur baqi text ko PDF-safe banayein."""
    for emoji, repl in _EMOJI_TEXT_MAP.items():
        text = text.replace(emoji, repl)
    return _EMOJI_RE.sub("", text)


# ------------------------------------------------------------------
# Markdown block parser — report ko structured blocks me todta hai
# ------------------------------------------------------------------

def _parse_blocks(markdown_text: str) -> list[tuple]:
    """
    Markdown text ko blocks me parse karta hai:
    ("h1"|"h2"|"h3", text) | ("p", text) | ("ul", [items]) | ("ol", [items])
    | ("table", [[cells]]) | ("quote", text) | ("hr", None)
    """
    lines = _sanitize(markdown_text).split("\n")
    blocks: list[tuple] = []
    para: list[str] = []
    list_items: list[str] = []
    list_kind = "ul"
    table_rows: list[list[str]] = []
    quote_buf: list[str] = []

    def flush_para():
        if para:
            text = " ".join(para).strip()
            if text:
                blocks.append(("p", text))
            para.clear()

    def flush_list():
        if list_items:
            blocks.append((list_kind, list(list_items)))
            list_items.clear()

    def flush_table():
        if table_rows:
            blocks.append(("table", [list(r) for r in table_rows]))
            table_rows.clear()

    def flush_quote():
        if quote_buf:
            blocks.append(("quote", " ".join(quote_buf)))
            quote_buf.clear()

    def flush_all():
        flush_para()
        flush_list()
        flush_table()
        flush_quote()

    for raw in lines:
        line = raw.rstrip()

        stripped = line.strip()
        if not stripped:
            flush_all()
            continue

        # Table row
        if stripped.startswith("|") and stripped.endswith("|"):
            flush_para()
            flush_list()
            cells = [c.strip() for c in stripped.strip("|").split("|")]
            # Separator row (|---|---|) skip karein
            if all(re.fullmatch(r":?-{3,}:?", c) for c in cells if c):
                continue
            table_rows.append(cells)
            continue

        # Headings
        m = re.match(r"^(#{1,6})\s+(.*)$", line)
        if m:
            flush_all()
            level = len(m.group(1))
            tag = "h1" if level == 1 else ("h2" if level == 2 else "h3")
            blocks.append((tag, m.group(2).strip()))
            continue

        # Horizontal rule
        if re.fullmatch(r"(-{3,}|\*{3,}|_{3,})", stripped):
            flush_all()
            blocks.append(("hr", None))
            continue

        # Blockquote — consecutive ">" lines ek quote banate hain
        if stripped.startswith(">"):
            flush_para()
            flush_list()
            flush_table()
            quote_buf.append(stripped.lstrip(">").strip())
            continue

        # Unordered list
        m = re.match(r"^[-*+]\s+(.*)$", stripped)
        if m:
            flush_para()
            flush_table()
            if list_kind == "ol" and list_items:
                flush_list()
            list_kind = "ul"
            list_items.append(m.group(1).strip())
            continue

        # Ordered list
        m = re.match(r"^(\d+)[.)]\s+(.*)$", stripped)
        if m:
            flush_para()
            flush_table()
            if list_kind == "ul" and list_items:
                flush_list()
            list_kind = "ol"
            list_items.append(m.group(2).strip())
            continue

        # Normal paragraph text
        flush_list()
        flush_table()
        para.append(stripped)

    flush_all()
    return blocks


# ------------------------------------------------------------------
# Inline markdown helpers
# ------------------------------------------------------------------

_MD_LINK_RE = re.compile(r"\[([^\]]*)\]\(([^)\s]+)\)")
_MD_IMAGE_RE = re.compile(r"!\[[^\]]*\]\([^)]*\)")
_MD_ITALIC_RE = re.compile(r"(?<!\*)\*(?!\*)([^*]+?)\*(?!\*)")
_BARE_URL_RE = re.compile(r"https?://[^\s)\]<>\"']+")


def _strip_links(text: str) -> str:
    """[text](url) -> text  (body text ke liye; URL sources section me aayega)"""
    text = _MD_IMAGE_RE.sub("", text)
    return _MD_LINK_RE.sub(r"\1", text)


def _extract_link(text: str) -> tuple[str, str | None]:
    """Markdown link se (text, url) nikaalta hai; bare URL bhi support karta hai."""
    m = _MD_LINK_RE.search(text)
    if m:
        return m.group(1).strip(), m.group(2).strip()
    m = _BARE_URL_RE.search(text)
    if m:
        url = m.group(0).rstrip(".")
        label = _MD_LINK_RE.sub(r"\1", text).strip() or url
        return label, url
    return _strip_links(text).strip(), None


def _to_fpdf_markdown(text: str) -> str:
    """
    fpdf2 ke markdown=True syntax ke liye inline formatting convert karta hai:
    *italic* -> __italic__  (fpdf2 bold ** waise hi rehta hai)
    """
    text = _strip_links(text)
    text = _MD_ITALIC_RE.sub(r"__\1__", text)
    text = text.replace("`", "")
    return text


def _plain(text: str) -> str:
    """Saara inline markdown hata kar plain text (fallback rendering ke liye)."""
    text = _strip_links(text)
    text = text.replace("**", "").replace("`", "")
    text = re.sub(r"(?<![\w_])_{1,2}(?![\w_])", "", text)
    return _MD_ITALIC_RE.sub(r"\1", text)


# ------------------------------------------------------------------
# PDF class — custom styled renderer
# ------------------------------------------------------------------

class ReportPDF(FPDF):
    """NOBI_RESEARCHER branded, styled PDF renderer."""

    LINE_H = 5.6          # body line height (mm)
    PARA_SPACING = 3.2    # paragraph ke baad gap

    def __init__(self) -> None:
        super().__init__(orientation="P", unit="mm", format="A4")
        self.set_margins(left=17, top=18, right=17)
        self.set_auto_page_break(auto=True, margin=20)
        self._has_unicode_font = self._register_fonts()
        self.section_no = 0
        self.in_sources = False

    # ---------------- fonts ----------------

    def _register_fonts(self) -> bool:
        """DejaVu Unicode font register karein (agar mojood ho)."""
        if not FONT_REGULAR.exists() or not _UNICODE_FONT_SUPPORTED:
            return False
        italic = FONT_OBLIQUE_ALT if FONT_OBLIQUE_ALT.exists() else FONT_OBLIQUE
        for extra in ({}, {"uni": True}):  # purane versions ko uni=True chahiye
            try:
                self.add_font("DejaVu", "", str(FONT_REGULAR), **extra)
                if FONT_BOLD.exists():
                    self.add_font("DejaVu", "B", str(FONT_BOLD), **extra)
                if italic.exists():
                    self.add_font("DejaVu", "I", str(italic), **extra)
                return True
            except Exception as e:
                print(f"[PDF Maker] Font register attempt failed: {e}")
        return False

    def _font_family(self) -> str:
        return "DejaVu" if self._has_unicode_font else "helvetica"

    def _safe_text(self, text: str) -> str:
        """Unicode font na hone par non-latin1 chars ko replace karein."""
        if self._has_unicode_font:
            return text
        # Common special chars pehle readable ASCII equivalents se badlein
        text = text.translate(str.maketrans({
            "—": "-", "–": "-", "‘": "'", "’": "'",
            "“": '"', "”": '"', "•": "-", "…": "...",
        }))
        return text.encode("latin-1", errors="replace").decode("latin-1")

    # ---------------- layout helpers ----------------

    @property
    def usable_width(self) -> float:
        return self.w - self.l_margin - self.r_margin

    def _page_break_trigger(self) -> float:
        return getattr(self, "page_break_trigger", self.h - self.b_margin)

    def _need_space(self, height: float) -> None:
        """Agar itni height nahi bachi to naya page shuru karein."""
        if self.get_y() + height > self._page_break_trigger():
            self.add_page()

    def _est_lines(self, text: str, width: float, font_size: float | None = None) -> int:
        """Text ki estimated wrapped line count (given width par)."""
        if font_size:
            self.set_font(self._font_family(), "", font_size)
        words = text.split()
        if not words:
            return 1
        lines, cur = 1, 0.0
        for word in words:
            ww = self.get_string_width(word) + self.get_string_width(" ")
            if cur + ww > width - 2:
                lines += 1
                cur = ww
            else:
                cur += ww
        return lines

    # ---------------- header / footer ----------------

    def header(self) -> None:
        if self.page_no() == 1:
            return  # first page par title band hota hai
        self.set_font(self._font_family(), "I", 8)
        self.set_text_color(*TEXT_MUTED)
        self.cell(100, 5, self._safe_text("NOBI_RESEARCHER — Research Report"), align="L")
        self.cell(0, 5, datetime.date.today().strftime("%d %b %Y"), align="R")
        self.set_draw_color(*ACCENT_BORDER)
        self.set_line_width(0.3)
        self.line(self.l_margin, self.t_margin + 6, self.w - self.r_margin, self.t_margin + 6)
        self.set_y(self.t_margin + 9)

    def footer(self) -> None:
        self.set_y(-14)
        self.set_draw_color(*ACCENT_BORDER)
        self.set_line_width(0.3)
        self.line(self.l_margin, self.h - 16, self.w - self.r_margin, self.h - 16)
        self.set_font(self._font_family(), "", 7.5)
        self.set_text_color(*TEXT_MUTED)
        half = self.usable_width / 2
        self.cell(half, 8, self._safe_text("Generated by NOBI_RESEARCHER"), align="L")
        self.cell(half, 8, f"Page {self.page_no()}/{{nb}}", align="R")

    # ---------------- title band ----------------

    def draw_title_band(self, title: str) -> None:
        """First page ka navy title band — topic + date + branding."""
        title = self._safe_text(title) or "Research Report"
        self.set_y(0)
        self.set_x(0)

        # Title lines estimate karke band height set karein
        self.set_font(self._font_family(), "B", 17)
        title_lines = self._est_lines(title, self.usable_width - 4, 17)
        band_h = max(34, 26 + title_lines * 8)

        # Navy background (full bleed)
        self.set_fill_color(*ACCENT)
        self.rect(0, 0, self.w, band_h, style="F")
        # Accent stripe (light blue) band ke neeche
        self.set_fill_color(*ACCENT_MID)
        self.rect(0, band_h, self.w, 1.6, style="F")

        # Branding (top) — brand left, date right
        self.set_text_color(255, 255, 255)
        self.set_font(self._font_family(), "B", 8.5)
        self.set_xy(self.l_margin, 7)
        self.cell(100, 5, "N O B I _ R E S E A R C H E R", align="L")
        self.set_font(self._font_family(), "", 8)
        self.cell(0, 5, datetime.date.today().strftime("%d %B %Y"), align="R")

        # Title
        self.set_xy(self.l_margin, 15)
        self.set_font(self._font_family(), "B", 17)
        self.multi_cell(self.usable_width, 8, title, align="L")

        self.set_y(band_h + 8)

    # ---------------- block renderers ----------------

    def render_h1(self, text: str) -> None:
        self._need_space(20)
        self.ln(2)
        self.set_font(self._font_family(), "B", 16)
        self.set_text_color(*ACCENT)
        self.multi_cell(self.usable_width, 8, self._safe_text(text), align="L")
        self.set_draw_color(*ACCENT_MID)
        self.set_line_width(0.8)
        self.line(self.l_margin, self.get_y() + 1, self.l_margin + 42, self.get_y() + 1)
        self.ln(6)

    def render_h2(self, text: str) -> None:
        self.section_no += 1
        self._need_space(22)
        self.ln(2.5)
        # Numbered section: "01 | OVERVIEW" style
        num = f"{self.section_no:02d}"
        self.set_font(self._font_family(), "B", 13.5)
        self.set_text_color(*ACCENT)
        self.cell(12, 7.5, num, align="L")
        self.multi_cell(self.usable_width - 12, 7.5, self._safe_text(text).upper(), align="L")
        # Accent bar + light rule
        y = self.get_y() + 0.5
        self.set_fill_color(*ACCENT_MID)
        self.rect(self.l_margin + 0.2, y, 26, 0.9, style="F")
        self.set_draw_color(*ACCENT_BORDER)
        self.set_line_width(0.3)
        self.line(self.l_margin + 30, y + 0.45, self.w - self.r_margin, y + 0.45)
        self.ln(4.5)

    def render_h3(self, text: str) -> None:
        self._need_space(14)
        self.ln(1.5)
        self.set_font(self._font_family(), "B", 11.5)
        self.set_text_color(*ACCENT_MID)
        self.multi_cell(self.usable_width, 6, self._safe_text(text), align="L")
        self.ln(1.8)

    def render_paragraph(self, text: str) -> None:
        text = self._safe_text(text)
        lines = self._est_lines(_plain(text), self.usable_width)
        self._need_space(lines * self.LINE_H + self.PARA_SPACING)
        self.set_font(self._font_family(), "", 10.5)
        self.set_text_color(*TEXT_DARK)
        md_text = _to_fpdf_markdown(text)
        if _MARKDOWN_PARAM_SUPPORTED:
            try:
                self.multi_cell(0, self.LINE_H, md_text, align="L", markdown=True)
                self.ln(self.PARA_SPACING)
                return
            except Exception:
                pass  # markdown param fail -> plain fallback
        self.multi_cell(0, self.LINE_H, _plain(text), align="L")
        self.ln(self.PARA_SPACING)

    def render_list(self, items: list[str], ordered: bool = False) -> None:
        indent = 9
        for i, item in enumerate(items, 1):
            item = self._safe_text(_strip_links(item))
            lines = self._est_lines(_plain(item), self.usable_width - indent)
            self._need_space(lines * self.LINE_H + 1.5)
            y0 = self.get_y()
            # Marker
            self.set_font(self._font_family(), "B", 10.5)
            self.set_text_color(*ACCENT_MID)
            marker = f"{i}." if ordered else "•"
            self.set_xy(self.l_margin + 2, y0)
            self.cell(5, self.LINE_H, self._safe_text(marker), align="L")
            # Item text
            self.set_xy(self.l_margin + indent, y0)
            self.set_font(self._font_family(), "", 10.5)
            self.set_text_color(*TEXT_DARK)
            md_text = _to_fpdf_markdown(item)
            rendered = False
            if _MARKDOWN_PARAM_SUPPORTED:
                try:
                    self.multi_cell(self.usable_width - indent, self.LINE_H, md_text,
                                    align="L", markdown=True)
                    rendered = True
                except Exception:
                    pass
            if not rendered:
                self.multi_cell(self.usable_width - indent, self.LINE_H, _plain(item), align="L")
            self.ln(1.6)
        self.ln(1.4)

    def render_quote(self, text: str) -> None:
        text = self._safe_text(_strip_links(text))
        inner_w = self.usable_width - 12
        lines = self._est_lines(_plain(text), inner_w - 4)
        box_h = lines * self.LINE_H + 7
        self._need_space(box_h + 3)
        y0 = self.get_y()
        # Light fill box + navy left bar
        self.set_fill_color(*ACCENT_LIGHT)
        self.rect(self.l_margin, y0, self.usable_width, box_h, style="F")
        self.set_fill_color(*ACCENT)
        self.rect(self.l_margin, y0, 1.8, box_h, style="F")
        # Text
        self.set_xy(self.l_margin + 7, y0 + 3.5)
        self.set_font(self._font_family(), "I", 10)
        self.set_text_color(*TEXT_DARK)
        self.multi_cell(inner_w - 4, self.LINE_H, _plain(text), align="L")
        self.set_y(y0 + box_h + 4)

    def render_table(self, rows: list[list[str]]) -> None:
        if not rows:
            return
        ncols = max(len(r) for r in rows)
        rows = [r + [""] * (ncols - len(r)) for r in rows]

        # Column widths: content length based (min 12%)
        lens = [0] * ncols
        for row in rows:
            for i, cell in enumerate(row):
                lens[i] = max(lens[i], len(_plain(cell)))
        total = sum(lens) or ncols
        widths = [max(12, int(100 * l / total)) for l in lens]
        widths[-1] = max(12, widths[-1] + (100 - sum(widths)))
        col_w = [self.usable_width * w / 100 for w in widths]

        font_size = 9.3
        pad = 2.2
        line_h = 4.8

        def draw_row(row: list[str], header: bool, zebra: bool) -> None:
            texts = [self._safe_text(_plain(c)) for c in row]
            line_counts = [
                self._est_lines(t, col_w[i] - 2 * pad, font_size)
                for i, t in enumerate(texts)
            ]
            row_h = max(line_counts) * line_h + 2 * pad
            # Page break: header row dobara draw karein
            if self.get_y() + row_h > self._page_break_trigger():
                self.add_page()
                if not header:
                    self._draw_table_row(rows[0], col_w, True, pad, line_h, font_size)
            self._draw_table_row(row, col_w, header, pad, line_h, font_size, zebra)

        for idx, row in enumerate(rows):
            draw_row(row, header=(idx == 0), zebra=(idx % 2 == 0 and idx > 0))
        self.ln(4)

    def _draw_table_row(self, row, col_w, header, pad, line_h, font_size, zebra=False) -> None:
        y0 = self.get_y()
        x0 = self.l_margin
        texts = [self._safe_text(_plain(c)) for c in row]
        line_counts = [self._est_lines(t, col_w[i] - 2 * pad, font_size) for i, t in enumerate(texts)]
        row_h = max(line_counts) * line_h + 2 * pad

        for i, t in enumerate(texts):
            x = x0 + sum(col_w[:i])
            # Cell background
            if header:
                self.set_fill_color(*TABLE_HEADER_BG)
            elif zebra:
                self.set_fill_color(*TABLE_ZEBRA)
            self.set_draw_color(*GRID)
            self.set_line_width(0.2)
            self.rect(x, y0, col_w[i], row_h, style=("DF" if (header or zebra) else "D"))
            # Text
            self.set_xy(x + pad, y0 + pad)
            self.set_font(self._font_family(), "B" if header else "", font_size)
            self.set_text_color(*(255, 255, 255) if header else TEXT_DARK)
            self.multi_cell(col_w[i] - 2 * pad, line_h, t, align="L")

        self.set_xy(self.l_margin, y0 + row_h)

    def render_sources(self, items: list[str]) -> None:
        """Sources section: clickable links ke saath styled box me."""
        for label, url in [self._extract_source(i) for i in items]:
            # Space check (item + url ~ 12mm)
            self._need_space(14)
            self.set_font(self._font_family(), "B", 9.8)
            self.set_text_color(*TEXT_DARK)
            self.set_x(self.l_margin + 4)
            self.multi_cell(self.usable_width - 8, 5, self._safe_text(label), align="L")
            if url:
                self.set_font(self._font_family(), "", 8.5)
                self.set_text_color(*ACCENT_MID)
                self.set_x(self.l_margin + 8)
                url_text = self._safe_text(url)
                if _LINK_IN_MULTICELL:
                    try:
                        self.multi_cell(self.usable_width - 12, 4.4, url_text,
                                        align="L", link=url)
                    except TypeError:
                        self.write(4.4, url_text, link=url)
                else:
                    # Purane fpdf2: write() ka link param sab versions me chalta hai
                    self.write(4.4, url_text, link=url)
            self.ln(2.4)

    def _extract_source(self, item: str) -> tuple[str, str | None]:
        label, url = _extract_link(item)
        return (label or url or "Source"), url

    def render_hr(self) -> None:
        self.ln(2)
        self.set_draw_color(*ACCENT_BORDER)
        self.set_line_width(0.4)
        y = self.get_y()
        self.line(self.l_margin, y, self.w - self.r_margin, y)
        self.ln(4)

    def render_divider_space(self) -> None:
        self.ln(2)


# ------------------------------------------------------------------
# Public API
# ------------------------------------------------------------------

_SOURCE_HEADINGS = ("source", "sources", "reference", "references")


def _slugify(text: str, max_len: int = 40) -> str:
    slug = re.sub(r"[^\w\s-]", "", text, flags=re.UNICODE)
    slug = re.sub(r"[\s_]+", "_", slug).strip("_").lower()
    return slug[:max_len] or "report"


def _unique_path(directory: Path, base_name: str) -> Path:
    path = directory / f"{base_name}.pdf"
    counter = 1
    while path.exists():
        path = directory / f"{base_name}-{counter}.pdf"
        counter += 1
    return path


def save_report_as_pdf(report_markdown: str, topic: str, output_dir: str | Path | None = None) -> str:
    """
    Markdown research report ko styled PDF file me save karta hai.

    Args:
        report_markdown: `run_research_agent()` ki output (Markdown report).
        topic: Report ka subject — title band aur filename me use hota hai.
        output_dir: Save location (default: <project_root>/reports/).

    Returns:
        Banayi gayi PDF file ka path (str).
    """
    out_dir = Path(output_dir) if output_dir else REPORTS_DIR
    out_dir.mkdir(parents=True, exist_ok=True)

    blocks = _parse_blocks(report_markdown)
    if not blocks:
        blocks = [("p", _sanitize(report_markdown))]

    # Title: topic, warna report ka pehla h1
    title = _strip_links(topic).strip() if topic else ""
    if not title:
        for kind, val in blocks:
            if kind == "h1":
                title = val
                break
    title = title or "Research Report"

    pdf = ReportPDF()
    if not pdf._has_unicode_font:
        # Purana version — title latin-1 safe karein (renderers baqi text
        # khud _safe_text se handle karte hain, structure phir bhi milta hai)
        title = pdf._safe_text(title)

    pdf.add_page()
    pdf.draw_title_band(title)

    # Pehla h1 skip karein (title band me already hai)
    body = list(blocks)
    if body and body[0][0] == "h1":
        body.pop(0)

    for kind, value in body:
        if kind == "h1":
            pdf.render_h1(value)
        elif kind == "h2":
            # Sources heading detect karein
            pdf.in_sources = str(value).strip().lower().startswith(_SOURCE_HEADINGS)
            pdf.render_h2(value)
        elif kind == "h3":
            if str(value).strip().lower().startswith(_SOURCE_HEADINGS):
                pdf.in_sources = True
            pdf.render_h3(value)
        elif kind == "p":
            pdf.render_paragraph(value)
        elif kind == "ul":
            if pdf.in_sources:
                pdf.render_sources(value)
            else:
                pdf.render_list(value, ordered=False)
        elif kind == "ol":
            if pdf.in_sources:
                pdf.render_sources(value)
            else:
                pdf.render_list(value, ordered=True)
        elif kind == "table":
            pdf.render_table(value)
        elif kind == "quote":
            pdf.render_quote(value)
        elif kind == "hr":
            pdf.render_hr()

    base = f"{datetime.date.today():%Y-%m-%d}_{_slugify(topic or title)}"
    path = _unique_path(out_dir, base)
    pdf.output(str(path))
    print(f"[PDF Maker] Report saved: {path}")
    return str(path)


# ------------------------------------------------------------------
# Standalone test:  python -m nobi_researcher.pdf_maker_agent
# ------------------------------------------------------------------

if __name__ == "__main__":
    sample = """
# Quantum Computing — Research Report

## Overview
Quantum computing **classical computing** se bilkul alag paradigm hai. Yeh
*qubits* use karta hai jo superposition ki wajah se 0 aur 1 dono ho sakte hain.
Is technology se cryptography, drug discovery aur optimization problems me
revolution aane ki umeed hai.

### Key Points
- Shor's algorithm RSA encryption tod sakta hai
- Google ka Willow chip error correction me breakthrough hai
- IBM Quantum roadmap 2033 tak 100,000 qubits target karta hai

## Comparison Table

| Company | Qubits | Technology |
|---------|--------|------------|
| IBM | 1,121 | Superconducting |
| Google | 105 | Superconducting |
| IonQ | 36 | Trapped Ion |

## Challenges
Quantum computers aaj bhi fragile hote hain — decoherence aur noise ki wajah
se error rates bohat high hain. Fault-tolerant quantum computing ke liye
thousands of physical qubits chahiye ek single logical qubit banane ke liye.

> Note: Yeh field bohat tezi se evolve kar rahi hai — 2024 me dono Google aur
> IBM ne major milestones achieve kiye.

## Sources
- [Wikipedia — Quantum Computing](https://en.wikipedia.org/wiki/Quantum_computing)
- [IBM Quantum](https://www.ibm.com/quantum)
"""
    saved = save_report_as_pdf(sample, topic="Quantum Computing (Test)", output_dir="/tmp/render")
    print(f"TEST OK -> {saved}")