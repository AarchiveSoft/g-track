"""Cancellation requests from Galaxus: received, kept, mailed until it works, robot stopped."""

import re
import xml.etree.ElementTree as ET
from datetime import datetime, timedelta
from pathlib import Path
from urllib.parse import urlencode

import pytest

from gtrack import edi
from gtrack.api import Api
from gtrack.canp import CancelAlerts, CancelParseError, build_canr, cancels_everything, parse_cancel
from gtrack.ordp import LocalInbox, OrderInbox, SftpInbox, archived_order, parse_order
from test_a3entry import make
from test_ordp import ordp

ID = "71696740"
XSD = str(Path(__file__).resolve().parent.parent / edi.BUNDLED_XSD)
SAMPLE = Path(__file__).resolve().parents[2] / "robot/test/GCANP_611005_999000001_20261218150000.xml"
NAME = f"GCANP_611005_{ID}_20261203100000.xml"


def canp(second="1"):
    text = SAMPLE.read_text(encoding="utf-8").replace("999000001", ID)
    return (text.replace("K6389", "EPS-C13S041").replace("K4132", "CAN-1234")
            .replace("<QUANTITY>1<", "<QUANTITY>3<").replace("<QUANTITY>2<", f"<QUANTITY>{second}<")).encode()


class Server:
    """Galaxus's SFTP server."""

    def __init__(self):
        self.files, self.fail = [], None

    def upload(self, folder, name, data):
        if self.fail:
            raise self.fail
        self.files.append((folder, name, data))

    @property
    def canr(self):
        return [f for f in self.files if "GCANR" in f[1]]


class World:
    """Order inbox, robot queue and alerts wired as in services.py, in "local" mode."""

    def __init__(self, tmp_path):
        self.path = tmp_path
        self.entry, self.clock, self.a3, self.sender, self.events = make(
            tmp_path, ordp_enabled=True, galaxus_supplier_id="611005")
        self.server = Server()
        self.start()

    def start(self):
        self.alerts = CancelAlerts(self.entry.config, self.a3, self.path / "cancel.json", self.path / "canp",
                                   find_order=lambda i: archived_order(self.path / "ordp", i), sender=self.sender,
                                   entry=self.entry, uploader=self.server, link_base=lambda: "http://vrd:8765",
                                   on_event=self.events.append, clock=self.clock)
        self.api = Api(self.entry.config, None, None, None, None, lambda: "", cancels=self.alerts)
        self.inbox = OrderInbox(self.entry.config, self.server, self.path / "orders.json", self.path,
                                sftp_inbox=LocalInbox(self.path / "inbox"),
                                sender=self.sender, entry=self.entry, cancels=self.alerts,
                                on_event=self.events.append, clock=self.clock)

    def drop(self, data, name=NAME):
        (self.path / "inbox").mkdir(exist_ok=True)
        (self.path / "inbox" / name).write_bytes(data)
        self.inbox.poll()
        self.inbox.tick()

    @property
    def token(self):
        return self.alerts.records()[-1].token

    def get(self, **query):
        return self.api.handle("GET", "/storno", {"t": self.token, **query}, "", None, "10.0.0.9", "")

    def post(self, a=None, grund="", **form):
        """One answer for both articles, unless a0/g0/a1/g1 say otherwise."""
        if a:
            form = {"a0": a, "g0": grund, "a1": a, "g1": grund, **form}
        body = urlencode({"t": self.token, **form}).encode()
        return self.api.handle("POST", "/storno", {}, "", body, "10.0.0.9", "")

    def text(self, i=-1):
        return self.sender.messages[i].get_body(("plain",)).get_content()


@pytest.fixture
def world(tmp_path):
    return World(tmp_path)


def test_sample_matches_galaxus_schema():
    assert edi.validate(SAMPLE.read_bytes(), XSD) == []
    assert edi.validate(canp(), XSD) == []


def test_parse_and_scope():
    request, order = parse_cancel(canp()), parse_order(ordp(ID))
    assert request.order_id == ID and [i.article for i in request.items] == ["EPS-C13S041", "CAN-1234"]
    assert cancels_everything(request, order)
    assert not cancels_everything(parse_cancel(canp(second="0")), order)
    assert not cancels_everything(request, None)


@pytest.mark.parametrize("data", [b"no xml", ordp(ID), canp(second="x"), canp(second="NaN"),
                                  canp().replace(f"<ORDER_ID>{ID}".encode(), b"<ORDER_ID>")])
def test_unusable_files_are_refused(data):
    with pytest.raises(CancelParseError):
        parse_cancel(data)


def test_waiting_order_is_not_typed_and_one_mail_goes_out(world):
    world.drop(canp())
    assert not list((world.path / "inbox").iterdir()) and (world.path / "canp" / NAME).is_file()
    assert world.entry.take() is None
    world.entry.tick()
    [mail] = world.sender.messages
    assert "STORNIERUNG" in mail["Subject"] and ID in mail["Subject"] and mail["To"] == "r.lang@graphicart.ch"
    assert "ganze Bestellung" in world.text() and "nicht mehr automatisch erfasst" in world.text()
    assert "3 von 3 × EPS-C13S041  Epson Fotopapier A4" in world.text()
    assert [p.get_filename() for p in mail.iter_attachments()] == [NAME]
    assert "<table" in mail.get_body(("html",)).get_content()


def test_partial_cancellation_leaves_the_robot_alone(world):
    world.drop(canp(second="0"))
    assert "Teil der Bestellung" in world.text()
    assert world.entry.take() is not None


@pytest.mark.parametrize("status, advice", [("a", "sofort die Logistik informieren"),
                                            ("l", "schon geliefert"), ("f", "schon geliefert")])
def test_mail_says_how_far_the_order_is(world, status, advice):
    world.a3.enter(status=status)
    world.drop(canp())
    assert "252700" in world.text() and advice in world.text()


def test_unreachable_a3_still_alerts(world):
    world.a3.fail = RuntimeError("down")
    world.drop(canp())
    assert "A3 war nicht erreichbar" in world.text()


def test_failed_mail_is_repeated_even_after_a_restart(world):
    send, world.sender.send = world.sender.send, lambda m: (_ for _ in ()).throw(OSError("smtp down"))
    world.drop(canp())
    for _ in range(50):  # never gives up
        world.clock.advance(minutes=6)
        world.alerts.tick()
    assert world.alerts.records()[0].mail_attempts == 51
    assert sum("nicht gesendet" in e for e in world.events) == 1
    world.sender.send = send
    world.start()
    world.clock.advance(minutes=6)
    world.inbox.tick()
    world.inbox.tick()
    assert len(world.sender.messages) == 1


def test_unreadable_file_is_mailed(world):
    world.drop(b"<broken")
    assert "nicht lesbar" in world.sender.messages[0]["Subject"] and NAME in world.text()


def test_same_file_again_is_not_mailed_twice_but_changed_one_is(world):
    world.drop(canp())
    world.drop(canp())
    assert len(world.sender.messages) == 1
    world.drop(canp(second="0"))
    assert len(world.sender.messages) == 2 and len(list((world.path / "canp").iterdir())) == 2


def test_file_stays_in_the_inbox_if_it_cannot_be_kept(world):
    (world.path / "canp").write_text("in the way")
    world.drop(canp())
    assert (world.path / "inbox" / NAME).is_file() and world.sender.messages == []


def test_order_and_cancellation_in_one_poll(world):
    new = "71696999"
    (world.path / "inbox").mkdir()
    (world.path / "inbox" / f"GORDP_611005_{new}.xml").write_bytes(ordp(new))
    world.drop(canp().replace(ID.encode(), new.encode()), NAME.replace(ID, new))
    assert {j.order_id: j.status for j in world.entry.jobs()} == {ID: "waiting", new: "skipped"}


def test_cancelled_while_typing_is_reported_not_sent_to_logistics(world):
    job = world.entry.take()
    world.drop(canp())
    assert "erfasst die Bestellung gerade" in world.text()
    world.a3.enter()
    world.entry.report(job["id"], True, "")
    world.clock.advance(seconds=1)
    world.entry.tick()
    assert "bitte prüfen" in world.sender.messages[-1]["Subject"]
    assert "Auftrag in A3 löschen" in world.text() and "an die Logistik geben" not in world.text()


def test_cancelled_while_typing_is_not_tried_again(world):
    job = world.entry.take()
    world.drop(canp())
    world.entry.report(job["id"], False, "A3 hängt")
    for _ in range(10):
        world.clock.advance(seconds=20)
        world.entry.tick()
    assert world.entry.take() is None and len(world.sender.messages) == 1


def test_sftp_fetches_orders_and_cancellations_only():
    class Session:
        def __enter__(self): return self
        def __exit__(self, *a): return False
        def list_files(self, folder): return ["GORDP_1_2.xml", NAME, "GRETP_1_2.xml", "GCANP_1_2.tmp"]
        def read(self, folder, name): return b"x"

    class Client:
        def session(self): return Session()

    from gtrack.config import Config
    assert [n for n, _ in SftpInbox(Config(), Client()).fetch()] == ["GORDP_1_2.xml", NAME]


# --- the answer (CANR) ------------------------------------------------------------------------

O = "{%s}" % edi.OPENTRANS_NS


def values(data, tag):
    return [e.text for e in ET.fromstring(data).iter() if e.tag.endswith("}" + tag)]


def test_canr_matches_the_documentation_and_schema():
    request, order = parse_cancel(canp()), parse_order(ordp(ID))
    now = datetime(2026, 12, 22, 9, 30)
    yes, no = build_canr(request, order, ["", ""], now), build_canr(request, order, ["Bereits versendet"] * 2, now)
    assert edi.validate(yes, XSD) == [] and edi.validate(no, XSD) == []
    assert values(yes, "ORDER_ID") == [ID] and values(yes, "QUANTITY") == ["3", "1"]
    assert values(yes, "SUPPLIER_PID") == ["EPS-C13S041", "CAN-1234"]
    assert all(len(g) == 14 for g in values(yes, "INTERNATIONAL_PID")) and len(values(yes, "INTERNATIONAL_PID")) == 2
    assert values(yes, "REQUESTACCEPTED") == ["true", "true"] and values(yes, "RESPONSECOMMENT") == []
    assert values(no, "REQUESTACCEPTED") == ["false", "false"]
    assert values(no, "RESPONSECOMMENT") == ["Bereits versendet"] * 2


def test_galaxus_example_request_can_be_answered_without_the_order():
    data = canp().replace(b"</bmecat:SUPPLIER_PID>", b"</bmecat:SUPPLIER_PID><bmecat:INTERNATIONAL_PID "
                          b"type='gtin'>9783404175109</bmecat:INTERNATIONAL_PID><bmecat:BUYER_PID>64</bmecat:BUYER_PID>")
    canr = build_canr(parse_cancel(data), None, ["", ""], datetime(2026, 12, 22))
    assert values(canr, "INTERNATIONAL_PID") == ["09783404175109"] * 2 and values(canr, "BUYER_PID") == ["64"] * 2
    with pytest.raises(ValueError):
        build_canr(parse_cancel(canp()), None, ["", ""], datetime(2026, 12, 22))


def test_buttons_lead_to_the_page_and_opening_it_answers_nothing(world):
    world.entry.config.galaxus_target = "test"
    world.drop(canp())
    html = world.sender.messages[0].get_body(("html",)).get_content()
    links = re.findall(r'href="([^"]+)"', html)
    assert [link[-5:] for link in links] == [";a=ja", "=nein"]
    assert all(link.startswith(f"http://vrd:8765/storno?t={world.token}&amp;a=") for link in links)
    for query in ({}, {"a": "ja"}, {"a": "nein"}):
        assert world.get(**query).status == 200
    assert world.server.canr == [] and world.alerts.records()[0].answer == ""


def test_accepting_sends_one_canr_and_a_result_mail(world):
    world.entry.config.galaxus_target = "test"
    world.a3.enter()
    world.drop(canp())
    page = world.post(a="ja")
    assert page.status == 200 and "angenommen" in page.body and "an Galaxus gesendet" in page.body
    [(folder, name, data)] = world.server.canr
    assert folder == "/OrderData_CH/Test/partner2dg/" and name.startswith(f"GCANR_611005_{ID}_GT{ID}_")
    assert edi.validate(data, XSD) == [] and set(values(data, "REQUESTACCEPTED")) == {"true"}
    again = world.post(a="nein", grund="doch nicht")
    assert "angenommen" in again.body and len(world.server.canr) == 1
    world.inbox.tick()
    world.inbox.tick()
    assert len(world.sender.messages) == 2
    assert world.sender.messages[1]["Subject"] == f"Stornierung {ID} angenommen"
    assert "252700 löschen" in world.text()


def test_rejecting_needs_a_reason_and_brings_the_order_back(world):
    world.entry.config.galaxus_target = "test"
    world.drop(canp())
    assert world.entry.take() is None
    for bad in ("", "   ", "x" * 101):
        assert "Grund" in world.post(a="nein", grund=bad).body
    assert world.server.canr == [] and world.alerts.records()[0].answer == ""
    page = world.post(a="nein", grund="Bereits <versendet>")
    assert "Bereits &lt;versendet&gt;" in page.body and "wieder automatisch" in page.body
    assert values(world.server.canr[0][2], "RESPONSECOMMENT") == ["Bereits <versendet>"] * 2
    assert world.entry.take()["orderId"] == ID


def test_accepted_order_stays_out_of_the_robots_queue(world):
    world.drop(canp())
    world.post(a="ja")
    assert world.entry.take() is None


def test_failed_upload_is_repeated_warned_about_and_survives_a_restart(world):
    world.entry.config.galaxus_target = "test"
    world.server.fail = OSError("sftp down")
    world.drop(canp())
    assert "nicht erreichbar" in world.post(a="ja").body
    for _ in range(10):
        world.clock.advance(minutes=11)
        world.alerts.tick()
    assert [m["Subject"] for m in world.sender.messages[1:]] == [f"Antwort zur Stornierung {ID} NICHT gesendet"]
    assert "sftp down" in world.text()
    world.server.fail = None
    world.start()
    world.clock.advance(minutes=11)
    world.alerts.tick()
    world.alerts.tick()
    assert len(world.server.canr) == 1 and world.sender.messages[-1]["Subject"].endswith("angenommen")
    assert len(world.sender.messages) == 3


def test_local_mode_only_writes_the_answer(world):
    world.drop(canp())
    assert "nur als Datei" in world.post(a="ja").body
    assert world.server.files == [] and len(list((world.path / "canr").iterdir())) == 1


def test_wrong_links_and_missing_choice(world):
    world.drop(canp())
    assert world.post(t="wrong", a="ja").status == 404 and world.post(t="", a="ja").status == 404
    assert world.post().status == 400 and world.alerts.records()[0].answer == ""


def test_unanswerable_request_points_to_the_portal(world):
    world.entry.config.galaxus_supplier_id = ""
    world.drop(canp())
    assert "Partner-Portal beantworten" in world.text() and "/storno" not in world.text()
    assert "Partner-Portal" in world.post(a="ja").body and world.alerts.records()[0].answer == ""


def test_shipped_order_warns_before_accepting(world):
    world.a3.enter(status="l")
    world.drop(canp())
    assert "schon geliefert" in world.get(a="ja").body
    assert 'value="Bereits versendet"' in world.get(a="nein").body
    page = world.post(a="nein", grund="Bereits versendet").body
    assert "252700 bleibt bestehen" in page and "automatisch in A3" not in page


# --- one answer per article -------------------------------------------------------------------

def test_mixed_answer_sends_both_and_the_robot_enters_only_the_rest(world):
    world.entry.config.galaxus_target = "test"
    world.drop(canp())
    page = world.post(a0="ja", a1="nein", g1="Bereits verpackt").body
    assert "teilweise angenommen" in page and "ohne die stornierten" in page
    [(_, _, data)] = world.server.canr
    assert edi.validate(data, XSD) == []
    assert values(data, "REQUESTACCEPTED") == ["true", "false"] and values(data, "RESPONSECOMMENT") == ["Bereits verpackt"]
    world.inbox.tick()
    assert "angenommen  3 × EPS-C13S041" in world.text() and "ABGELEHNT   1 × CAN-1234" in world.text()
    assert "Bereits verpackt" in world.text()

    keys = [step["keys"] for step in world.entry.take()["steps"]]
    assert "CAN-1234{ENTER}" in keys and not any("EPS-C13S041" in k for k in keys)
    world.a3.enter(lines=[line for line in _a3_lines(world) if line.article == "CAN-1234"])
    world.entry.report(f"{ID}-1", True, "")
    world.clock.advance(seconds=1)
    world.entry.tick()
    assert "erfasst" in world.sender.messages[-1]["Subject"] and "bitte prüfen" not in world.sender.messages[-1]["Subject"]
    assert "EPS-C13S041" not in world.text() and "Galaxus storniert" in world.text()


def _a3_lines(world):
    world.a3.enter()
    return world.a3.orders.pop("252700")[0].lines


def test_mixed_answer_without_robot_goes_out_by_hand_without_the_cancelled_article(world):
    world.drop(canp())
    world.post(a0="ja", a1="nein", g1="Bereits verpackt")
    world.clock.advance(minutes=25)
    world.entry.tick()
    mail = world.sender.messages[-1]
    [csv] = [p.get_content() for p in mail.iter_attachments() if p.get_filename().endswith(".csv")]
    assert "von Hand" in mail["Subject"] and "CAN-1234" in csv and "EPS-C13S041" not in csv


def test_mixed_answer_while_typing_is_reported_as_too_many(world):
    job = world.entry.take()
    world.drop(canp())
    world.post(a0="ja", a1="nein", g1="Bereits verpackt")
    world.a3.enter()
    world.entry.report(job["id"], True, "")
    world.clock.advance(seconds=1)
    world.entry.tick()
    assert "bitte prüfen" in world.sender.messages[-1]["Subject"] and "EPS-C13S041" in world.text()


def test_mixed_answer_names_the_a3_order(world):
    world.a3.enter()
    world.drop(canp())
    assert "A3-Auftrag 252700 anpassen: EPS-C13S041 löschen. Alles andere" in world.post(a0="ja", a1="nein", g1="x").body


def test_incomplete_answers_keep_what_was_entered(world):
    world.drop(canp())
    page = world.post(a0="nein", g0="Bereits verpackt", a1="nein", g1=" ")
    assert page.status == 400 and 'value="Bereits verpackt"' in page.body and page.body.count(" checked") == 2
    assert world.post(a0="ja").status == 400 and world.post(a0="ja", a1="vielleicht").status == 400
    assert world.alerts.records()[0].answer == ""


def test_one_reason_is_enough_for_all_rejected_articles(world):
    world.entry.config.galaxus_target = "test"
    world.drop(canp())
    assert world.post(a0="nein", a1="nein", g=" ").status == 400
    assert 'name="g" maxlength="100" list="gruende" value="Bereits verpackt"' in world.post(a0="nein", g="Bereits verpackt").body
    assert world.post(a0="nein", a1="nein", g="Bereits verpackt").status == 200
    assert values(world.server.canr[0][2], "RESPONSECOMMENT") == ["Bereits verpackt"] * 2


def test_an_article_can_have_its_own_reason(world):
    world.entry.config.galaxus_target = "test"
    world.drop(canp())
    assert world.post(a0="nein", a1="nein", g="Bereits verpackt", g1="Bereits versendet").status == 200
    assert values(world.server.canr[0][2], "RESPONSECOMMENT") == ["Bereits verpackt", "Bereits versendet"]


def test_accepted_articles_ignore_the_reason(world):
    world.entry.config.galaxus_target = "test"
    world.drop(canp())
    assert world.post(a0="ja", a1="ja", g="Bereits verpackt").status == 200
    assert values(world.server.canr[0][2], "REQUESTACCEPTED") == ["true", "true"]


def test_same_article_twice_needs_the_same_answer(world):
    world.drop(canp().replace(b"CAN-1234", b"EPS-C13S041"))
    assert "mehrfach" in world.post(a0="ja", a1="nein", g1="x").body and world.alerts.records()[0].answer == ""
    assert world.post(a="ja").status == 200


def test_answer_from_1_5_still_waiting_to_be_sent(world):
    world.entry.config.galaxus_target = "test"
    world.server.fail = OSError("down")
    world.drop(canp())
    world.post(a="nein", grund="Bereits versendet")
    [record] = world.alerts.records()
    record.reasons, record.comment = [], "Bereits versendet"
    world.server.fail = None
    world.clock.advance(minutes=11)
    world.alerts.tick()
    assert values(world.server.canr[0][2], "RESPONSECOMMENT") == ["Bereits versendet"] * 2


def test_records_from_before_the_answer_page_still_load(world):
    world.drop(canp())
    path = world.path / "cancel.json"
    import json
    old = {k: v for k, v in json.loads(path.read_text(encoding="utf-8"))[0].items()
           if k in ("file_name", "archive_name", "received_at", "order_id", "mailed_at", "robot")}
    path.write_text(json.dumps([old]), encoding="utf-8")
    world.start()
    world.inbox.tick()
    assert len(world.sender.messages) == 1 and world.get(t="").status == 404


def test_cancellations_have_their_own_recipients(world):
    world.entry.config.cancel_notify_email = "storno@example.ch"
    world.drop(canp())
    world.post(a="ja")
    world.inbox.tick()
    assert [m["To"] for m in world.sender.messages] == ["storno@example.ch"] * 2


# --- as in Galaxus's own test of 2026-12-23 ---------------------------------------------------

def one_line(article, line_id, quantity, gtin=""):
    """A request for one article, whose line number needn't be the order's."""
    text = canp().decode()
    first, last = text.index("<CANCELREQUEST_ITEM>"), text.rindex("</CANCELREQUEST_ITEM>") + len("</CANCELREQUEST_ITEM>")
    pid = f"<bmecat:INTERNATIONAL_PID>{gtin}</bmecat:INTERNATIONAL_PID>" if gtin else ""
    item = (f"<CANCELREQUEST_ITEM><LINE_ITEM_ID>{line_id}</LINE_ITEM_ID><PRODUCT_ID><bmecat:SUPPLIER_PID>{article}"
            f"</bmecat:SUPPLIER_PID>{pid}</PRODUCT_ID><QUANTITY>{quantity}</QUANTITY>"
            "<bmecat:ORDER_UNIT>C62</bmecat:ORDER_UNIT></CANCELREQUEST_ITEM>")
    return (text[:first] + item + text[last:]).encode()


def test_the_article_counts_not_the_line_number(world):
    world.entry.config.galaxus_target = "test"
    order = archived_order(world.path / "ordp", ID)
    first, second = order.items
    world.drop(one_line(second.supplier_pid, first.line_id, 1))
    assert f"1 von {second.quantity:f} × {second.supplier_pid}" in world.text() and first.description not in world.text()
    assert world.post(a0="ja").status == 200
    [sent] = values(world.server.canr[0][2], "INTERNATIONAL_PID")
    assert sent.endswith(second.gtin.lstrip("0")) and not sent.endswith(first.gtin.lstrip("0"))


def test_swapped_line_numbers_still_cancel_the_whole_order(world):
    data = canp().decode().replace("<LINE_ITEM_ID>1<", "<LINE_ITEM_ID>x<").replace("<LINE_ITEM_ID>2<", "<LINE_ITEM_ID>1<")
    world.drop(data.replace("<LINE_ITEM_ID>x<", "<LINE_ITEM_ID>2<").encode())
    assert "ganze Bestellung" in world.text() and world.entry.take() is None
    world.post(a0="ja", a1="nein", g="Bereits verpackt")  # the robot must drop the accepted article, not the other
    keys = [s["keys"] for s in world.entry.take()["steps"]]
    assert "CAN-1234{ENTER}" in keys and "EPS-C13S041{ENTER}" not in keys


def test_unknown_article_is_not_mixed_up_with_an_order_line(world):
    world.drop(one_line("OTHER-1", "1", 1, gtin="4006381333931"))
    assert "1 von – × OTHER-1" in world.text() and "Epson" not in world.text()
    world.drop(one_line("OTHER-1", "1", 1), name="GCANP_611005_2.xml")  # no GTIN: never the other line's
    assert "Partner-Portal beantworten" in world.text()


def test_part_of_a_quantity_says_what_remains(world):
    world.a3.enter()
    world.drop(one_line("EPS-C13S041", "1", 2))
    page = world.post(a0="ja").body
    assert "A3-Auftrag 252700 anpassen: EPS-C13S041 von 3 auf 1 Stück ändern. Alles andere bleibt" in page
    assert "löschen" not in page
    world.inbox.tick()
    assert "EPS-C13S041 von 3 auf 1 Stück ändern" in world.text()
