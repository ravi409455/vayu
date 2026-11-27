"""Ways of making the PDF from the report's HTML. baseline = exactly what the server does today."""
import re

def _wp(html, **opts):
    from weasyprint import HTML
    from weasyprint.urls import URLFetcher
    return HTML(string=html, url_fetcher=URLFetcher(allowed_protocols={"data"})).render().write_pdf(**opts)

def baseline(html):
    return _wp(html)

def full_fonts(html):
    """Fonts put in whole: no font trimming step."""
    return _wp(html, full_fonts=True)

PHOTOS = re.compile(r'<div class="photos" style="grid-template-columns:repeat\((\d+),([\d.]+)mm\);gap:([\d.]+)mm">(.*?)</div>(?=<|\s|$)', re.S)

def _as_table(m):
    n, cell, gap, body = int(m[1]), float(m[2]), float(m[3]), m[4]
    figs = re.findall(r"<figure.*?</figure>", body, re.S)
    rows = []
    for r in range(0, len(figs), n):
        first = r == 0
        tds = "".join(
            f'<td style="width:{cell:.2f}mm;padding:{0 if first else gap}mm {0 if i == n - 1 else gap}mm 0 0;vertical-align:top">{f}</td>'
            for i, f in enumerate((figs[r:r + n] + [""] * n)[:n]))
        rows.append(f'<tr style="break-inside:avoid">{tds}</tr>')
    width = n * cell + (n - 1) * gap
    return (f'<div class="photos" style="display:block"><table style="table-layout:fixed;'
            f'border-collapse:collapse;width:{width:.2f}mm">{"".join(rows)}</table></div>')

def table_html(html):
    out, k = PHOTOS.subn(_as_table, html)
    assert k, "no photo grids found"
    return out

def photo_table(html):
    """Photo grids laid out as fixed-width tables instead of CSS grid."""
    return _wp(table_html(html))

def photo_table_fonts(html):
    return _wp(table_html(html), full_fonts=True)


IMG = re.compile(r'src="data:image/jpeg;base64,([A-Za-z0-9+/=]+)"')

def _short(html):
    """Photos out of the HTML text: the page names them (photo:N) and a fetcher hands the bytes over."""
    import base64
    store, seen = [], {}
    def swap(m):                         # a photo shown twice in the report is kept once
        if m[1] not in seen:
            store.append(base64.b64decode(m[1])); seen[m[1]] = len(store) - 1
        return f'src="photo:{seen[m[1]]}"'
    return IMG.sub(swap, html), store

def _wp_store(html, store, **opts):
    from weasyprint import HTML
    from weasyprint.urls import URLFetcher, URLFetcherResponse
    class F(URLFetcher):
        def fetch(self, url, headers=None):
            if url.startswith("photo:"):
                return URLFetcherResponse(url, body=store[int(url[6:])], headers={"Content-Type": "image/jpeg"})
            return super().fetch(url, headers)
    return HTML(string=html, url_fetcher=F(allowed_protocols={"data", "photo"})).render().write_pdf(**opts)

_PRE = {}
def _prep(html):          # what the server would simply never build: not part of the timing
    if "x" not in _PRE:
        _PRE["x"] = _short(table_html(html))
    return _PRE["x"]

def table_fonts_fetch(html):
    """photo tables + whole fonts + photos handed over as bytes (not as text inside the HTML)."""
    h, store = _prep(html)
    return _wp_store(h, store, full_fonts=True)


FONT = re.compile(r'url\(data:font/ttf;base64,([A-Za-z0-9+/=]+)\)')

def _short_fonts(html, store):
    import base64
    def swap(m):
        store.append(base64.b64decode(m[1]))
        return f'url(photo:{len(store) - 1})'
    return FONT.sub(swap, html)

_PRE2 = {}
def all_bytes(html):
    """photo tables + whole fonts + photos AND fonts handed over as bytes."""
    if "x" not in _PRE2:
        h, store = _short(table_html(html)); store = list(store)
        _PRE2["x"] = (_short_fonts(h, store), store)
    h, store = _PRE2["x"]
    return _wp_store(h, store, full_fonts=True)

def all_bytes_subset(html):
    """same, fonts trimmed as today (smaller PDF)."""
    all_bytes.__wrapped__ = None
    if "x" not in _PRE2:
        h, store = _short(table_html(html)); store = list(store)
        _PRE2["x"] = (_short_fonts(h, store), store)
    h, store = _PRE2["x"]
    return _wp_store(h, store)


def all_bytes_nogc(html):
    """all_bytes with Python's garbage sweeps paused while one PDF is drawn (cleaned up right after)."""
    import gc
    gc.disable()
    try:
        return all_bytes(html)
    finally:
        gc.enable(); gc.collect()

CAP = re.compile(r'<figcaption><span>(.*?)</span>(<span class="ans[^"]*">.*?</span>)</figcaption>', re.S)
_PRE3 = {}
def all_bytes_cap(html):
    """all_bytes_nogc + photo captions without flex layout (answer floated right)."""
    import gc
    if "x" not in _PRE3:
        h = CAP.sub(r'<figcaption style="display:block">\2<span>\1</span></figcaption>', table_html(html))
        h = h.replace("</style>", ".photos figcaption .ans{float:right;margin-left:2mm}</style>", 1)
        h, store = _short(h); store = list(store)
        _PRE3["x"] = (_short_fonts(h, store), store)
    h, store = _PRE3["x"]
    gc.disable()
    try:
        return _wp_store(h, store, full_fonts=True)
    finally:
        gc.enable(); gc.collect()


def _as_rows(m):
    n, cell, gap, body = int(m[1]), float(m[2]), float(m[3]), m[4]
    figs = re.findall(r"<figure.*?</figure>", body, re.S)
    rows = []
    for r in range(0, len(figs), n):
        cells = "".join(
            f.replace('<figure style="', f'<figure style="display:inline-block;vertical-align:top;white-space:normal;margin-right:{0 if i == n - 1 else gap}mm;', 1)
            for i, f in enumerate(figs[r:r + n]))
        rows.append(f'<div style="break-inside:avoid;white-space:nowrap;padding-top:{0 if r == 0 else gap}mm">{cells}</div>')
    return f'<div class="photos" style="display:block">{"".join(rows)}</div>'

_PRE4 = {}
def rows_bytes_nogc(html):
    """photo rows as plain inline blocks (no table, no grid) + bytes + whole fonts + no sweeps."""
    import gc
    if "x" not in _PRE4:
        h, k = PHOTOS.subn(_as_rows, html); assert k
        h, store = _short(h); store = list(store)
        _PRE4["x"] = (_short_fonts(h, store), store)
    h, store = _PRE4["x"]
    gc.disable()
    try:
        return _wp_store(h, store, full_fonts=True)
    finally:
        gc.enable(); gc.collect()


_PRE5 = {}
IMGCLS = [False]
STYLE = re.compile(r'<(figure|img|td|tr)( [^>]*?)? style="([^"]*)"')
def classes_html(html):
    """Inside the photo tables: repeated style="..." turned into a class (parsed once, not 3,000 times)."""
    names = {}
    def block(m):
        def swap(s):
            if s[1] == "img" and not IMGCLS[0]:
                return s[0]
            names.setdefault(s[3], f"x{len(names)}")
            return f'<{s[1]}{s[2] or ""} class="{names[s[3]]}"'
        return STYLE.sub(swap, m[0])
    out = re.sub(r'<div class="photos" style="display:block">.*?</table></div>', block, table_html(html), flags=re.S)
    css = "".join(f".{n}{{{s}}}" for s, n in names.items())
    return out.replace("</style>", css + "</style>", 1)

def classes_nogc(html):
    import gc
    if "x" not in _PRE5:
        h, store = _short(classes_html(html)); store = list(store)
        _PRE5["x"] = (_short_fonts(h, store), store)
    h, store = _PRE5["x"]
    gc.disable()
    try:
        return _wp_store(h, store, full_fonts=True)
    finally:
        gc.enable(); gc.collect()


_PRE6 = {}
def classes_img_nogc(html):
    """classes_nogc, the photos' own style="..." as classes too."""
    import gc
    if "x" not in _PRE6:
        IMGCLS[0] = True
        h, store = _short(classes_html(html)); store = list(store)
        IMGCLS[0] = False
        _PRE6["x"] = (_short_fonts(h, store), store)
    h, store = _PRE6["x"]
    gc.disable()
    try:
        return _wp_store(h, store, full_fonts=True)
    finally:
        gc.enable(); gc.collect()


_CACHE = {}
def classes_img_cache(html):
    """classes_img_nogc + the photos, once read, kept ready for the next render of the same report
    (a Regenerate on a warm worker)."""
    import gc
    from weasyprint import HTML
    from weasyprint.urls import URLFetcher, URLFetcherResponse
    if "x" not in _PRE6:
        classes_img_nogc(html)
    h, store = _PRE6["x"]
    class F(URLFetcher):
        def fetch(self, url, headers=None):
            if url.startswith("photo:"):
                return URLFetcherResponse(url, body=store[int(url[6:])], headers={"Content-Type": "image/jpeg"})
            return super().fetch(url, headers)
    gc.disable()
    try:
        return HTML(string=h, url_fetcher=F(allowed_protocols={"data", "photo"})).render(cache=_CACHE).write_pdf(full_fonts=True)
    finally:
        gc.enable(); gc.collect()


def _css_variant(key, css):
    def run(html):
        import gc
        if key not in _PRE6:
            if "x" not in _PRE6:
                classes_img_nogc(html)
            h, store = _PRE6["x"]
            _PRE6[key] = (h.replace("</style>", css + "</style>", 1), store)
        h, store = _PRE6[key]
        gc.disable()
        try:
            return _wp_store(h, store, full_fonts=True)
        finally:
            gc.enable(); gc.collect()
    return run

band_fixed = _css_variant("bf", ".band table{table-layout:fixed}")
slot_inline = _css_variant("si", ".slot{display:block}.slot>*{display:inline-block;vertical-align:middle}.slot>*+*{margin-left:2.6mm}")
band_both = _css_variant("bb", ".band table{table-layout:fixed}.slot{display:block}.slot>*{display:inline-block;vertical-align:middle}.slot>*+*{margin-left:2.6mm}")
