"""Cancellation requests from Galaxus: received, kept, mailed until it works, robot stopped."""

from datetime import timedelta
from pathlib import Path

import pytest

from gtrack import edi
from gtrack.canp import CancelAlerts, CancelParseError, cancels_everything, parse_cancel
from gtrack.ordp import OrderInbox, SftpInbox, archived_order, parse_order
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


class NoUpload:
    def upload(self, *args):
        pass


class World:
    """Order inbox, robot queue and alerts wired as in services.py, in "local" mode."""

    def __init__(self, tmp_path):
        self.path = tmp_path
        self.entry, self.clock, self.a3, self.sender, self.events = make(
            tmp_path, ordp_enabled=True, galaxus_supplier_id="611005")
        self.start()

    def start(self):
        self.alerts = CancelAlerts(self.entry.config, self.a3, self.path / "cancel.json", self.path / "canp",
                                   find_order=lambda i: archived_order(self.path / "ordp", i), sender=self.sender,
                                   entry=self.entry, on_event=self.events.append, clock=self.clock)
        self.inbox = OrderInbox(self.entry.config, NoUpload(), self.path / "orders.json", self.path, sftp_inbox=None,
                                sender=self.sender, entry=self.entry, cancels=self.alerts,
                                on_event=self.events.append, clock=self.clock)

    def drop(self, data, name=NAME):
        (self.path / "inbox").mkdir(exist_ok=True)
        (self.path / "inbox" / name).write_bytes(data)
        self.inbox.poll()
        self.inbox.tick()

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
