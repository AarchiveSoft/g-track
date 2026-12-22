"""Internal web page where each user gets their personal pairing QR code (company network only)."""

from __future__ import annotations

from html import escape

import qrcode
from qrcode.constants import ERROR_CORRECT_M

from .canp import ANSWER_TEXT, MAX_COMMENT, CancelView, next_steps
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
button.danger { background: linear-gradient(#b3392f, #8a2720); }
input { font: inherit; width: 100%; min-height: 40px; padding: 6px 10px; border-radius: 7px; background: #0c1f2a;
        color: #eef6f9; border: 1px solid rgba(120, 197, 222, 0.24); margin: 8px 0 14px; }
table { width: 100%; border-collapse: collapse; margin-top: 14px; }
th, td { text-align: left; padding: 6px 8px 6px 0; border-top: 1px solid rgba(120, 197, 222, 0.14); }
th { color: #8fa6b0; font-weight: 400; font-size: 13px; }
.warn { border-left: 4px solid #e0a030; }
ol { padding-left: 20px; } a { color: #78c5de; }
"""


def _page(title: str, body: str, subtitle: str = "Handy verbinden") -> str:
    return f"""<!doctype html>
<html lang="de"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<meta name="robots" content="noindex">
<title>{escape(title)}</title><style>{_STYLE}</style></head>
<body><main><header><h1>G-Track</h1><span class="muted">{escape(subtitle)}</span></header>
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


# --- answer to a Galaxus cancellation (gtrack/canp.py) ------------------------------------------

_CANCEL_TITLE = "Stornierung beantworten"


def render_cancel_unknown() -> str:
    return _page(_CANCEL_TITLE, '<div class="card"><p>Diesen Link gibt es nicht (mehr).</p></div>', "Galaxus")


def render_cancel(view: CancelView, choice: str, error: str = "") -> str:
    """The request with the chosen confirm form ("ja" / "nein", else both links), or its answer."""
    record = view.record
    if view.documents is None:
        a3 = "konnte nicht gelesen werden"
    else:
        names = {"a": "noch nicht geliefert", "l": "bereits geliefert", "f": "bereits verrechnet"}
        a3 = ", ".join(f"Auftrag {n} ({names.get(s, s)})" for n, s in view.documents) or "kein Auftrag mit dieser Referenz"
    rows = "".join(f"<tr><td>{escape(article)}<br><span class='muted'>{escape(name)}</span></td>"
                   f"<td>{escape(cancel)} von {escape(total)}</td></tr>" for article, name, cancel, total in view.rows)
    body = f"""
<div class="card">
  <p style="margin-top:0"><strong>Galaxus-Bestellung {escape(record.order_id)}</strong>
  <span class="muted">({"ganze Bestellung" if view.whole else "nur diese Positionen"})</span></p>
  <span class="muted">In A3: {escape(a3)}</span>
  <table><tr><th>Artikel</th><th>Stornieren</th></tr>{rows}</table>
</div>"""
    if error and not record.answer:
        body += f'<div class="card warn"><p>{escape(error)}</p></div>'
    if record.answer:
        state = {"sent": "Die Antwort wurde an Galaxus gesendet.",
                 "written": "Lokaler Modus: Die Antwort wurde nur als Datei gespeichert, nicht gesendet."}.get(
            record.canr_status, "Galaxus ist gerade nicht erreichbar. G-Track sendet die Antwort automatisch, "
                                "sobald es wieder geht.")
        reason = f"<p>Grund: {escape(record.comment)}</p>" if record.comment else ""
        when = f"{record.answered_at[8:10]}.{record.answered_at[5:7]}. {record.answered_at[11:16]}"
        body += (f'<div class="card"><p style="margin-top:0"><strong>Stornierung {ANSWER_TEXT[record.answer]}</strong> '
                 f'<span class="muted">({when})</span></p>{reason}<p>{escape(state)}</p>'
                 f'<p><strong>{escape(next_steps(record, view.documents))}</strong></p></div>')
        return _page(_CANCEL_TITLE, body, "Galaxus")

    link = f"/storno?t={escape(record.token)}&amp;a="
    hidden = f'<input type="hidden" name="t" value="{escape(record.token)}">'
    if choice == "ja":
        if view.shipped:
            body += ('<div class="card warn"><p>Achtung: Der Auftrag ist in A3 schon geliefert oder verrechnet. '
                     'Nur annehmen, wenn die Sendung noch gestoppt werden kann.</p></div>')
        body += f"""
<div class="card"><p style="margin-top:0">Die Stornierung <strong>annehmen</strong>? Wir liefern diese Positionen
  dann nicht. Das kann man nicht rückgängig machen.</p>
  <form action="/storno" method="post">{hidden}<input type="hidden" name="a" value="ja">
  <button type="submit">Ja, annehmen</button></form></div>
<p><a href="{link}nein">Stattdessen ablehnen</a></p>"""
    elif choice == "nein":
        body += f"""
<div class="card"><p style="margin-top:0">Die Stornierung <strong>ablehnen</strong>? Die Bestellung gilt dann weiter.
  Das kann man nicht rückgängig machen.</p>
  <form action="/storno" method="post">{hidden}<input type="hidden" name="a" value="nein">
  <label for="grund">Grund für Galaxus</label>
  <input id="grund" name="grund" required maxlength="{MAX_COMMENT}" value="{"Bereits versendet" if view.shipped else ""}"
         placeholder="z. B. Bereits versendet">
  <button type="submit" class="danger">Ja, ablehnen</button></form></div>
<p><a href="{link}ja">Stattdessen annehmen</a></p>"""
    else:
        body += (f'<a class="button" href="{link}ja">Annehmen</a> '
                 f'<a class="button" href="{link}nein">Ablehnen</a>')
    return _page(_CANCEL_TITLE, body, "Galaxus")
