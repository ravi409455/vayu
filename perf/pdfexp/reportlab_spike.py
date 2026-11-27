"""A rough look-alike of the report drawn straight with ReportLab (no HTML): 150 photos in 3-wide
grids with captions and ~120 small tables. Not our template: only shows how fast a direct PDF
library is, if the templates were rewritten for it.   python reportlab_spike.py [runs]"""
import base64, io, json, re, statistics, sys, threading, time
sys.path.insert(0, "/tmp/pylib")
from reportlab.lib import colors
from reportlab.lib.pagesizes import A4
from reportlab.lib.styles import getSampleStyleSheet
from reportlab.lib.units import mm
from reportlab.platypus import Image, PageBreak, Paragraph, SimpleDocTemplate, Spacer, Table, TableStyle

html = open("/tmp/pdfexp/report.html").read()
photos = [base64.b64decode(m) for m in dict.fromkeys(re.findall(r'src="data:image/jpeg;base64,([A-Za-z0-9+/=]+)"', html))]
runs = int(sys.argv[1]) if len(sys.argv) > 1 else 5
st = getSampleStyleSheet()

def rss():
    for line in open("/proc/self/status"):
        if line.startswith("VmRSS:"):
            return int(line.split()[1]) / 1024
peak = [0.0]
def sample():
    while True:
        peak[0] = max(peak[0], rss()); time.sleep(0.02)
threading.Thread(target=sample, daemon=True).start()

def band(c, doc):
    c.saveState(); c.setFillColor(colors.HexColor("#a3262e")); c.rect(0, A4[1] - 16 * mm, A4[0], 16 * mm, fill=1, stroke=0)
    c.setFillColor(colors.white); c.setFont("Helvetica-Bold", 10); c.drawString(15 * mm, A4[1] - 10 * mm, "CAR C.I.D.")
    c.setFillColor(colors.black); c.setFont("Helvetica", 8); c.drawRightString(A4[0] - 15 * mm, 8 * mm, f"Page {doc.page}")
    c.restoreState()

def build():
    out = io.BytesIO(); doc = SimpleDocTemplate(out, pagesize=A4, topMargin=22 * mm, bottomMargin=14 * mm, leftMargin=15 * mm, rightMargin=15 * mm)
    flow = []
    for sec in range(15):
        flow.append(Paragraph(f"Section {sec + 1}", st["Heading2"]))
        for t in range(8):
            rows = [["CHECK", "RESULT", "CHECK", "RESULT"]] + [[f"Check {i}", "Ok", f"Check {i + 20}", "Not Present"] for i in range(6)]
            tb = Table(rows, colWidths=[55 * mm, 35 * mm, 55 * mm, 35 * mm])
            tb.setStyle(TableStyle([("FONTSIZE", (0, 0), (-1, -1), 8), ("LINEBELOW", (0, 0), (-1, -1), 0.2, colors.lightgrey)]))
            flow += [tb, Spacer(1, 3 * mm)]
        cells = []
        for p in photos[sec * 10:(sec + 1) * 10] or photos[:10]:
            cells.append([Image(io.BytesIO(p), width=59 * mm, height=44 * mm), Paragraph("Driver - Door Sill &nbsp; Minor Scratches", st["BodyText"])])
        grid = [cells[i:i + 3] + [""] * (3 - len(cells[i:i + 3])) for i in range(0, len(cells), 3)]
        flow += [Table(grid, colWidths=[61 * mm] * 3), PageBreak()]
    doc.build(flow, onFirstPage=band, onLaterPages=band)
    return out.getvalue()

t = []
for i in range(runs):
    a = time.monotonic(); pdf = build(); t.append(round(time.monotonic() - a, 2))
open("/tmp/pdfexp/out-reportlab.pdf", "wb").write(pdf)
print(json.dumps({"engine": "reportlab (rough look-alike)", "photos": len(photos), "median_s": statistics.median(t[1:] or t), "all": t,
                  "peak_mb": round(peak[0]), "pdf_mb": round(len(pdf) / 1e6, 1)}))
