"""Assemble le dashboard web autonome : web/template.html + données + moteur -> results/dashboard.html

    python scripts/export_web_data.py && python web/build_dashboard.py
"""
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
html = (ROOT / "web" / "template.html").read_text(encoding="utf-8")
data = (ROOT / "results" / "web_data.json").read_text(encoding="utf-8").replace("</", "<\\/")
html = html.replace("<script>/*DATA*/</script>", f"<script>window.WEB_DATA={data};</script>", 1)
html = html.replace("<script>/*COAST*/</script>", "<script>" + (ROOT / "web" / "coast.js").read_text(encoding="utf-8") + "</script>", 1)
html = html.replace("<script>/*ENGINE*/</script>", "<script>" + (ROOT / "web" / "engine.js").read_text(encoding="utf-8") + "</script>", 1)
out = ROOT / "results" / "dashboard.html"
out.write_text(html, encoding="utf-8")
print(out, out.stat().st_size, "octets")
