"""Internal web page where each user gets their personal pairing QR code (company network only)."""

from __future__ import annotations

from html import escape

import qrcode
from qrcode.constants import ERROR_CORRECT_M

from .users import Location, User

_STYLE = """
:root { color-scheme: dark; }
* { box-sizing: border-box; }
body { margin: 0; min-height: 100vh; background: #071017; color: #eef6f9;
       font: 15px/1.5 "Segoe UI", system-ui, sans-serif; }
main { max-width: 560px; margin: 0 auto; padding: 32px 16px; }
header { display: flex; align-items: center; gap: 12px; margin-bottom: 24px; }
h1 { font-size: 22px; margin: 0; font-weight: 800; }
.card { background: rgba(10, 26, 36, 0.98); border: 1px solid rgba(120, 197, 222, 0.14);
        border-radius: 10px; padding: 20px; margin-bottom: 16px; }
.muted { color: #8fa6b0; font-size: 13px; }
select, button, .button { font: inherit; border-radius: 7px; min-height: 40px; }
select { width: 100%; padding: 6px 10px; background: #0c1f2a; color: #eef6f9;
         border: 1px solid rgba(120, 197, 222, 0.24); margin: 8px 0 14px; }
button, .button { display: inline-block; padding: 8px 18px; color: #fff; border: 1px solid rgba(120,197,222,.18);
         background: linear-gradient(#087a9b, #05617d); font-weight: 650; cursor: pointer; text-decoration: none; }
.qr { background: #fff; border-radius: 10px; padding: 12px; width: min(320px, 100%); margin: 8px auto 16px; }
.qr svg { display: block; width: 100%; height: auto; }
dl { display: grid; grid-template-columns: auto 1fr; gap: 4px 14px; margin: 0; }
dt { color: #8fa6b0; } dd { margin: 0; font-family: Consolas, monospace; word-break: break-all; }
ol { padding-left: 20px; } a { color: #78c5de; }
"""


def _page(title: str, body: str) -> str:
    return f"""<!doctype html>
<html lang="de"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<meta name="robots" content="noindex">
<title>{escape(title)}</title><style>{_STYLE}</style></head>
<body><main><header><h1>G-Track</h1><span class="muted">Handy verbinden</span></header>
{body}</main></body></html>"""


def qr_svg(text: str) -> str:
    qr = qrcode.QRCode(error_correction=ERROR_CORRECT_M, border=4)
    qr.add_data(text)
    qr.make(fit=True)
    matrix = qr.get_matrix()
    size = len(matrix)
    cells = "".join(f"M{x},{y}h1v1h-1z" for y, row in enumerate(matrix) for x, dark in enumerate(row) if dark)
    return (f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 {size} {size}" shape-rendering="crispEdges">'
            f'<rect width="{size}" height="{size}" fill="#fff"/><path d="{cells}" fill="#071017"/></svg>')


def render_index(locations: list[Location], users: list[User]) -> str:
    location_options = "".join(
        f'<option value="location:{escape(loc.id)}">{escape(loc.name)}</option>' for loc in locations)
    user_options = "".join(f'<option value="user:{escape(u.login)}">{escape(u.name)}</option>' for u in users)
    body = f"""
<div class="card">
  <form action="/pair" method="get">
    <label for="who"><strong>Wer nutzt das Handy?</strong></label>
    <select id="who" name="who" required>
      <optgroup label="Persönliches Handy">{user_options}</optgroup>
      <optgroup label="Gemeinsames Gerät pro Standort">{location_options}</optgroup>
    </select>
    <button type="submit">QR-Code anzeigen</button>
  </form>
</div>
<p class="muted"><strong>Persönlich:</strong> das Handy zeigt die Aufträge, die du zuletzt gespeichert hast.<br>
<strong>Standort:</strong> das Handy zeigt alle Aufträge mit Artikeln an diesem Lagerort, egal wer sie
erfasst hat (für ein gemeinsames Firmenhandy).</p>
<p class="muted">Codes nicht weitergeben und nicht ausdrucken.</p>"""
    return _page("G-Track · Handy verbinden", body)


def render_pair(title: str, subtitle: str, uri: str, host: str, port: int, token: str) -> str:
    body = f"""
<div class="card">
  <p><strong>{escape(title)}</strong> <span class="muted">({escape(subtitle)})</span></p>
  <div class="qr">{qr_svg(uri)}</div>
  <ol>
    <li>G-Track auf dem Handy öffnen, Tab <em>Scannen</em>.</li>
    <li>Diesen Code scannen und <em>Verbinden</em> tippen.</li>
  </ol>
</div>
<details class="card"><summary class="muted">Manuelle Einrichtung</summary>
  <dl style="margin-top:12px"><dt>PC-Adresse</dt><dd>{escape(host)}</dd><dt>Port</dt><dd>{port}</dd>
  <dt>Token</dt><dd>{escape(token)}</dd></dl>
</details>
<a class="button" href="/">Zurück</a>"""
    return _page(f"G-Track · {title}", body)


def render_message(title: str, text: str) -> str:
    return _page(title, f'<div class="card"><p>{escape(text)}</p><a class="button" href="/">Zurück</a></div>')
