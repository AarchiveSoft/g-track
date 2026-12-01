"""Render example emails exactly as G-Track sends them, to check layout and texts in a browser.

Run from desktop\\:  .venv\\Scripts\\python assets\\Mailing\\render_preview.py
Writes tracking_email_preview_<language>.html next to this file (made-up numbers).
"""
import sys
from pathlib import Path

root = Path(__file__).resolve().parent
sys.path.insert(0, str(root.parents[1]))  # desktop\

from gtrack.mail import render  # noqa: E402

POST = "993700000000000001"
DPD = "01234567890123"
examples = {
    "de": ("d", [POST, DPD]),  # two parcels: one Post and one DPD Classic button
    "fr": ("f", [POST]),
    "en": ("e", [DPD]),
}
for name, (language, numbers) in examples.items():
    subject, _, page = render(language, "123456", numbers)
    out = root / f"tracking_email_preview_{name}.html"
    out.write_text(page, encoding="utf-8")
    print(f"{out}  ({subject})")
