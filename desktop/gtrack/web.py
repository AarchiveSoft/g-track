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
.reason { display: none; font: inherit; width: 100%; min-height: 40px; padding: 6px 10px; border-radius: 7px;
          background: #0c1f2a; color: #eef6f9; border: 1px solid rgba(120, 197, 222, 0.24); }
.line:has(input[value="nein"]:checked) .reason, form:has(input[value="nein"]:checked) .shared .reason { display: block; }
.line { padding: 0 0 14px; margin-bottom: 14px; border-bottom: 1px solid rgba(120, 197, 222, 0.14); }
.line p { margin: 6px 0 0; } .yes { color: #7fd18b; } .no { color: #f0a59e; }
.choice { display: flex; gap: 22px; margin: 10px 0; } .choice label { cursor: pointer; }
.choice input { width: 18px; height: 18px; vertical-align: -3px; }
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


def render_cancel(view: CancelView, choices: list[str], reasons: list[str], error: str = "", reason: str = "") -> str:
    """The form with one answer per article ("ja" / "nein" / "" = not chosen), or what was answered.
    `reason` is the one for all rejected articles, `reasons` the differing ones of single articles."""
    record = view.record
    if view.documents is None:
        a3 = "konnte nicht gelesen werden"
    else:
        names = {"a": "noch nicht geliefert", "l": "bereits geliefert", "f": "bereits verrechnet"}
        a3 = ", ".join(f"Auftrag {n} ({names.get(s, s)})" for n, s in view.documents) or "kein Auftrag mit dieser Referenz"
    head = f"""
<div class="card">
  <p style="margin:0"><strong>Galaxus-Bestellung {escape(record.order_id)}</strong></p>
  <span class="muted">Galaxus will {"die ganze Bestellung" if view.whole else "nur diese Artikel"} stornieren.
  In A3: {escape(a3)}</span>
</div>"""

    def article(row: tuple[str, str, str, str]) -> str:
        number, name, cancel, total = row
        return (f"<strong>{escape(number)}</strong> <span class='muted'>{escape(cancel)} von {escape(total)} Stück</span>"
                f"<br><span class='muted'>{escape(name)}</span>")

    if record.answer:
        state = {"sent": "Die Antwort wurde an Galaxus gesendet.",
                 "written": "Lokaler Modus: Die Antwort wurde nur als Datei gespeichert, nicht gesendet."}.get(
            record.canr_status, "Galaxus ist gerade nicht erreichbar. G-Track sendet die Antwort automatisch, "
                                "sobald es wieder geht.")
        when = f"{record.answered_at[8:10]}.{record.answered_at[5:7]}. {record.answered_at[11:16]}"
        rows = "".join(
            f'<div class="line">{article(row)}<p class="{"no" if reason else "yes"}">'
            f'{"Abgelehnt: " + escape(reason) if reason else "Stornierung angenommen"}</p></div>'
            for row, reason in zip(view.rows, view.reasons))
        return _page(_CANCEL_TITLE, head + f"""
<div class="card"><p style="margin-top:0"><strong>Stornierung {ANSWER_TEXT[record.answer]}</strong>
  <span class="muted">({when})</span></p>{rows}
  <p>{escape(state)}</p><p><strong>{escape(next_steps(record, view.documents, view.rows, view.whole))}</strong></p></div>""", "Galaxus")

    warnings = [error] if error else []
    if view.shipped:
        warnings.append("Achtung: Der Auftrag ist in A3 schon geliefert oder verrechnet. Nur annehmen, was noch "
                        "gestoppt werden kann.")
    def own_reason(i: int, text: str) -> str:
        if len(view.rows) == 1:
            return ""  # the shared field is enough
        return (f'<input class="reason" name="g{i}" maxlength="{MAX_COMMENT}" list="gruende" value="{escape(text)}" '
                f'aria-label="Anderer Grund für diesen Artikel" placeholder="Anderer Grund (nur falls nötig)">')

    lines = "".join(f"""
<div class="line">{article(row)}
  <div class="choice">
    <label><input type="radio" name="a{i}" value="ja" required{" checked" if choice == "ja" else ""}> Annehmen</label>
    <label><input type="radio" name="a{i}" value="nein"{" checked" if choice == "nein" else ""}> Ablehnen</label>
  </div>
  {own_reason(i, own)}
</div>""" for i, (row, choice, own) in enumerate(zip(view.rows, choices, reasons)))
    return _page(_CANCEL_TITLE, head + "".join(f'<div class="card warn"><p>{escape(w)}</p></div>' for w in warnings) + f"""
<form class="card" action="/storno" method="post">
  <input type="hidden" name="t" value="{escape(record.token)}">{lines}
  <div class="shared"><input class="reason" name="g" maxlength="{MAX_COMMENT}" list="gruende" value="{escape(reason)}"
    aria-label="Grund für Galaxus" placeholder="Grund für {'die Ablehnung' if len(view.rows) == 1 else 'alle abgelehnten Artikel'}, z. B. Bereits versendet"></div>
  <datalist id="gruende"><option>Bereits versendet</option><option>Bereits verpackt</option></datalist>
  <p class="muted"><strong>Annehmen:</strong> wir liefern den Artikel nicht.
  <strong>Ablehnen:</strong> die Bestellung gilt weiter, wir liefern ihn.<br>
  Die Antwort lässt sich danach nicht mehr ändern. Weniger Stück zu stornieren, als Galaxus möchte, geht hier nicht:
  bitte direkt mit Galaxus klären, bevor du antwortest.</p>
  <button type="submit">Antwort an Galaxus senden</button>
</form>""", "Galaxus")
