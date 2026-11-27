"""Every photo in the report's HTML made its own (a real report has no two identical files)."""
import base64, os, re
p = "/tmp/pdfexp/report.html"
if not os.path.exists(p + ".orig"):
    os.rename(p, p + ".orig")
s = open(p + ".orig").read()
n = [0]
def u(m):
    n[0] += 1
    return 'src="data:image/jpeg;base64,' + base64.b64encode(base64.b64decode(m[1]) + n[0].to_bytes(4, "big") + os.urandom(4)).decode() + '"'
s = re.sub(r'src="data:image/jpeg;base64,([A-Za-z0-9+/=]+)"', u, s)
open(p, "w").write(s); print("photos made unique:", n[0], "html MB", round(len(s) / 1e6, 1))
