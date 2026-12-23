from datetime import datetime, timedelta
from decimal import Decimal

from gtrack.a3entry import (EnteredLine, EnteredOrder, EntryQueue, build_steps, compare, manual_file, parse_order,
                            sendkeys_text)
from gtrack.config import Config

from test_ordp import FakeSender, ordp

ORDER_ID = "71696740"
GALAXUS = "26864"


class Clock:
    def __init__(self):
        self.now = datetime(2026, 12, 3, 9, 0, 0)

    def __call__(self):
        return self.now

    def advance(self, **kw):
        self.now += timedelta(**kw)


class FakeA3:
    """A3 as the robot leaves it: orders by number, each with header and lines."""

    address = ("5610", "Wohlen", "Ferrachstrasse 7")  # as in the sample order

    def __init__(self):
        self.stock = {"EPS-C13S041": Decimal(10), "CAN-1234": Decimal(0)}
        self.orders: dict[str, tuple[EnteredOrder, str]] = {}  # number → (order, saved by)
        self.fail = None

    def enter(self, number="252700", reference=ORDER_ID, status="a", lines=None, user="gtrack.a3", customer=GALAXUS):
        lines = lines if lines is not None else (EnteredLine("EPS-C13S041", Decimal(3), price=Decimal("35.00"),
                                                             discount=Decimal(30)),
                                                 EnteredLine("CAN-1234", Decimal(1), price=Decimal("100.00"),
                                                             discount=Decimal(30)))
        self.orders[number] = (EnteredOrder(number, status, customer, reference, *self.address[:2], lines,
                                             self.address[2]), user)

    def entry_stock(self, articles):
        if self.fail:
            raise self.fail
        return {a: self.stock[a] for a in articles if a in self.stock}

    def entry_orders_with_reference(self, reference, customer_id):
        if self.fail:
            raise self.fail
        return [n for n, (o, _) in sorted(self.orders.items()) if o.reference == reference and o.customer_id == customer_id]

    def entry_orders_saved_by(self, user, since):
        return [n for n, (_, u) in sorted(self.orders.items()) if u == user]

    def entered_order(self, number):
        return self.orders.get(number, (None,))[0]


def make(tmp_path, **extra):
    cfg = Config(a3_entry_enabled=True, ordp_notify_email="r.lang@graphicart.ch", mail_from="noreply@graphicart.ch",
                 **extra)
    folder = tmp_path / "ordp"
    folder.mkdir()
    (folder / f"GORDP_611005_{ORDER_ID}.xml").write_bytes(ordp(ORDER_ID))
    clock, a3, sender, events = Clock(), FakeA3(), FakeSender(), []
    queue = EntryQueue(cfg, a3, tmp_path / "a3_entry.json", folder, sender=sender, on_event=events.append, clock=clock)
    queue.add(ORDER_ID, f"GORDP_611005_{ORDER_ID}.xml")
    return queue, clock, a3, sender, events


def attachments(message):
    return {part.get_filename(): part.get_content() for part in message.iter_attachments()}


# --- keystrokes -------------------------------------------------------------------------------

def test_steps_follow_alexs_galaxus_sequence_and_save():
    order = parse_order(ordp(ORDER_ID))
    steps = build_steps(order, {"2": (Decimal(0), Decimal(1))}, Config(), datetime(2026, 12, 3))
    keys = [s["keys"] for s in steps]
    assert keys[:11] == ["{F6}", "{ENTER}", "03122026", "{ENTER}", "DPD{ENTER}", "0{ENTER}", f"{ORDER_ID}{{ENTER}}",
                         "{ENTER}", "{ENTER}", "a{ENTER}", "Auftrag per G-Track erfasst{ENTER}"]
    first = keys[12:17]
    assert first == ["EPS-C13S041{ENTER}", "3{ENTER}{ENTER}", "", "{ENTER}", "{ENTER}"]
    second = keys[17:23]
    assert second == ["CAN-1234{ENTER}", "1{ENTER}{ENTER}", "{ENTER}0{ENTER}", "", "{ENTER}", "{ENTER}"]
    assert steps[-2:] == [{"keys": "^s", "pause": 3000, "label": "Speichern", "save": True},
                          {"keys": "^w", "pause": 1500, "label": "Auftrag schliessen", "save": True}]
    assert sum(s["save"] for s in steps) == 2


def test_sendkeys_text_escapes_special_characters():
    assert sendkeys_text("A+B (x)\r\n{y}^%~[z]") == "A{+}B {(}x{)} {{}y{}}{^}{%}{~}{[}z{]}"


def test_manual_file_fits_alexs_script():
    name, data = manual_file(parse_order(ordp(ORDER_ID)), datetime(2026, 12, 3))
    assert name == f"GraphicArt_AG_03122026_{ORDER_ID}.csv"
    lines = data.decode("utf-8-sig").splitlines()
    assert len(lines) == 3  # header + 2 items
    a, _, c, d, e, *_ = lines[1].split(";")
    assert (a, c, d, e) == ("EPS-C13S041", "Epson Fotopapier A4", "24.50", "3")


# --- comparing --------------------------------------------------------------------------------

def test_compare_lists_differences():
    order = parse_order(ordp(ORDER_ID))
    ok = EnteredOrder("1", "a", GALAXUS, ORDER_ID, delivery_zip="5610",
                      delivery_street="Ferrachstr. 7", lines=(EnteredLine("EPS-C13S041", Decimal(3)),
                                                          EnteredLine("CAN-1234", Decimal(0), backorder=Decimal(1))))
    assert compare(order, ok, GALAXUS) == []
    bad = EnteredOrder("1", "e", "1", "", lines=(EnteredLine("EPS-C13S041", Decimal(2)), EnteredLine("X", Decimal(1))))
    problems = compare(order, bad, GALAXUS)
    assert len(problems) == 7
    assert "Artikel EPS-C13S041: bestellt 3, in A3 2" in problems
    assert "Artikel CAN-1234 fehlt in A3" in problems


# --- queue ------------------------------------------------------------------------------------

def test_order_is_typed_checked_and_reported(tmp_path):
    queue, clock, a3, sender, events = make(tmp_path)
    job = queue.take()
    assert job["id"] == f"{ORDER_ID}-1" and job["url"] == "a3://adress/edit/26864"
    assert "{ENTER}0{ENTER}" in [s["keys"] for s in job["steps"]]  # CAN-1234: no stock
    assert queue.take() is None  # one at a time

    a3.enter()
    assert queue.report(job["id"], True, "gespeichert")
    queue.tick()
    [entry] = queue.jobs()
    assert (entry.status, entry.a3_order) == ("done", "252700")
    [mail] = sender.messages
    assert mail["Subject"] == f"Neue Galaxus-Bestellung {ORDER_ID} erfasst: A3-Auftrag 252700"
    text = mail.get_body(("plain",)).get_content()
    html = mail.get_body(("html",)).get_content()
    assert "In A3 erfasst als Auftrag 252700" in text and "an die Logistik geben" in text
    assert "3 × EPS-C13S041" in text and "Galaxus 24.50 / A3 24.50" in text
    assert "CAN-1234" in text and "Rückstand (0 an Lager)" in text
    assert "Preis abweichend" not in text  # 35.00 − 30 % = Galaxus's 24.50; CAN-1234 has no Galaxus price
    assert "Papier-Lieferschein verlangt" in text and "Liefertermin:" in text and "08.12.2026" in text
    assert "<table" in html and "35.00 − 30 %" in html and "A3-Auftrag" in html
    assert list(attachments(mail)) == [f"GORDP_611005_{ORDER_ID}.xml"]
    assert any("in A3 erfasst: Auftrag 252700" in e for e in events)
    queue.tick()
    assert len(sender.messages) == 1


def test_missing_article_goes_to_manual_entry_with_file(tmp_path):
    queue, clock, a3, sender, events = make(tmp_path)
    del a3.stock["CAN-1234"]
    assert queue.take() is None
    queue.tick()
    [entry] = queue.jobs()
    assert entry.status == "manual" and "CAN-1234" in entry.reason
    [mail] = sender.messages
    assert mail["Subject"] == f"Galaxus-Bestellung {ORDER_ID}: bitte von Hand in A3 erfassen"
    assert sorted(attachments(mail)) == [f"GORDP_611005_{ORDER_ID}.xml", f"GraphicArt_AG_03122026_{ORDER_ID}.csv"]


def test_order_already_in_a3_is_not_typed_again(tmp_path):
    queue, clock, a3, sender, events = make(tmp_path)
    a3.enter(number="252600", user="reto.lang")
    assert queue.take() is None
    queue.tick()
    assert queue.jobs()[0].status == "skipped"
    assert "schon in A3: Auftrag 252600" in sender.messages[0]["Subject"]


def test_failed_attempt_without_traces_is_retried_once_then_manual(tmp_path):
    queue, clock, a3, sender, events = make(tmp_path)
    job = queue.take()
    queue.report(job["id"], False, "A3 nicht im Vordergrund")
    queue.tick()
    assert queue.jobs()[0].status == "waiting"
    job = queue.take()
    assert job["id"] == f"{ORDER_ID}-2"
    assert not queue.report(f"{ORDER_ID}-1", False, "stale")  # old ID is refused
    queue.report(job["id"], False, "A3 nicht im Vordergrund")
    queue.tick()
    [entry] = queue.jobs()
    assert entry.status == "manual" and "A3 nicht im Vordergrund" in entry.reason
    assert "bitte von Hand in A3 erfassen" in sender.messages[0]["Subject"]


def test_half_finished_order_is_named_and_not_retried(tmp_path):
    queue, clock, a3, sender, events = make(tmp_path)
    job = queue.take()
    a3.enter(number="252701", reference="", status="e", lines=())
    queue.report(job["id"], False, "Fenster verloren")
    queue.tick()
    [entry] = queue.jobs()
    assert entry.status == "manual" and entry.leftovers == ["252701"]
    assert "unvollständiger Auftrag entstanden (252701)" in sender.messages[0].get_body(("plain",)).get_content()


def test_the_robots_previous_order_is_not_a_leftover(tmp_path):
    """Two orders right after each other: the first one is complete and must never be called half-finished."""
    queue, clock, a3, sender, events = make(tmp_path)
    second = "116914612"
    (tmp_path / "ordp" / f"GORDP_611005_{second}.xml").write_bytes(ordp(second))
    queue.add(second, f"GORDP_611005_{second}.xml")
    queue.report(queue.take()["id"], True, "gespeichert")
    a3.enter(number="252861")
    job = queue.take()
    assert job["orderId"] == second
    a3.enter(number="252862", reference=second)
    a3.enter(number="252863", reference="", status="e", lines=())  # a real leftover is still named
    queue.report(job["id"], True, "gespeichert")
    queue.tick()
    entry = next(j for j in queue.jobs() if j.order_id == second)
    assert (entry.status, entry.a3_order, entry.leftovers) == ("done", "252862", ["252863"])


def test_differences_ask_for_a_check(tmp_path):
    queue, clock, a3, sender, events = make(tmp_path)
    job = queue.take()
    a3.enter(lines=(EnteredLine("EPS-C13S041", Decimal(2)),))
    queue.report(job["id"], True, "")
    queue.tick()
    [entry] = queue.jobs()
    assert entry.status == "check"
    body = sender.messages[0].get_body(("plain",)).get_content()
    assert "bitte prüfen" in sender.messages[0]["Subject"]
    assert "Artikel EPS-C13S041: bestellt 3, in A3 2" in body and "Artikel CAN-1234 fehlt in A3" in body


def test_saved_order_is_looked_for_a_few_times(tmp_path):
    queue, clock, a3, sender, events = make(tmp_path)
    job = queue.take()
    queue.report(job["id"], True, "")
    queue.tick()
    assert queue.jobs()[0].status == "checking"
    clock.advance(seconds=20)
    a3.enter()
    queue.tick()
    assert queue.jobs()[0].status == "done"


def test_order_not_fetched_by_the_robot_goes_to_manual(tmp_path):
    queue, clock, a3, sender, events = make(tmp_path)
    clock.advance(minutes=21)
    queue.tick()
    assert queue.jobs()[0].status == "manual"
    assert "nicht abgeholt" in queue.jobs()[0].reason
    assert any("A3-Roboter meldet sich nicht" in e for e in events)
    assert queue.take() is None  # never typed later


def test_robot_that_never_reports_back_is_checked(tmp_path):
    queue, clock, a3, sender, events = make(tmp_path)
    queue.take()
    clock.advance(minutes=11)
    queue.tick()
    assert queue.jobs()[0].status == "waiting"  # nothing in A3 → second try


def test_database_down_when_preparing_waits(tmp_path):
    queue, clock, a3, sender, events = make(tmp_path)
    a3.fail = OSError("no connection")
    assert queue.take() is None
    assert queue.jobs()[0].status == "waiting"


def test_restart_while_typing_checks_a3(tmp_path):
    queue, clock, a3, sender, events = make(tmp_path)
    queue.take()
    again = EntryQueue(queue.config, a3, tmp_path / "a3_entry.json", tmp_path / "ordp", sender=sender, clock=clock)
    assert again.jobs()[0].status == "checking"


def test_mail_failure_is_retried(tmp_path):
    queue, clock, a3, sender, events = make(tmp_path)
    del a3.stock["CAN-1234"]
    sender.fail = OSError("smtp down")
    queue.take()
    queue.tick()
    assert not sender.messages
    sender.fail = None
    queue.tick()
    assert len(sender.messages) == 1


def test_switched_off_does_nothing(tmp_path):
    queue, clock, a3, sender, events = make(tmp_path)
    queue.config.a3_entry_enabled = False
    clock.advance(minutes=30)
    queue.tick()
    assert queue.jobs()[0].status == "waiting" and not sender.messages


# --- hand-over and API ------------------------------------------------------------------------

def test_inbox_hands_new_orders_to_the_robot_instead_of_mailing(tmp_path):
    from test_ordp import make as make_inbox

    box, clock, inbox, uploader, sender, events = make_inbox(tmp_path)
    handed = []

    class Entry:
        enabled = True

        def add(self, order_id, file_name):
            handed.append((order_id, file_name))

    box._entry = Entry()
    inbox.files[f"GORDP_611005_{ORDER_ID}.xml"] = ordp(ORDER_ID)
    box.tick()
    assert handed == [(ORDER_ID, f"GORDP_611005_{ORDER_ID}.xml")]
    assert not sender.messages  # the robot's result mail replaces the "please enter" mail
    assert any("wird vom A3-Roboter erfasst" in e for e in events)
    assert len(uploader.uploads) == 1  # still confirmed to Galaxus at once


def test_robot_api_needs_its_own_token(tmp_path):
    from test_receiver import TOKEN, make_api

    queue, clock, a3, sender, events = make(tmp_path)
    api, _ = make_api(tmp_path, a3_entry_enabled=True, a3_robot_token="robot-secret")
    api.entry = queue

    def call(method, path, token, body=None):
        return api.handle(method, path, {}, token, body, "10.0.0.9", "vrd-01:8765")

    assert call("GET", "/robot/job", TOKEN).status == 401  # the PC token isn't the robot's
    assert call("GET", "/orders", "robot-secret").status == 401  # and the robot's opens nothing else
    response = call("GET", "/robot/job", "robot-secret")
    job = response.body["job"]
    assert response.status == 200 and job["orderId"] == ORDER_ID and response.body["pollSeconds"] == 20
    body = f'{{"id": "{job["id"]}", "ok": true, "message": "gespeichert"}}'.encode()
    assert call("POST", "/robot/result", "robot-secret", body).status == 200
    assert call("POST", "/robot/result", "robot-secret", body).status == 409  # only once
    api.config.a3_entry_enabled = False
    assert call("GET", "/robot/job", "robot-secret").status == 401


def test_compare_reports_another_delivery_address():
    order = parse_order(ordp(ORDER_ID))
    lines = (EnteredLine("EPS-C13S041", Decimal(3)), EnteredLine("CAN-1234", Decimal(1)))
    entered = EnteredOrder("1", "a", GALAXUS, ORDER_ID, "5612", "Villmergen", lines, "Ferroring 23")
    [problem] = compare(order, entered, GALAXUS)
    assert "«Ferrachstrasse 7, 5610 Wohlen»" in problem and "«Ferroring 23, 5612 Villmergen»" in problem
