"""Customer emails: queueing, the 18:00 batch, cancelling, the DPD Classic rule, test mode."""

from __future__ import annotations

import json
import sys
from datetime import datetime
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from gtrack.config import Config  # noqa: E402
from gtrack.database import DemoOrderRepository  # noqa: E402
from gtrack.mail import MAX_ATTEMPTS, MailInfo, MailQueue, recipients, render, skip_reason  # noqa: E402
from gtrack.orders import OrderService  # noqa: E402
from test_receiver import TOKEN, make_api  # noqa: E402

POST = "993700000000000001"
POST_2 = "993700000000000002"
DPD = "01234567890123"


class Clock:
    def __init__(self, hour: int, minute: int = 0) -> None:
        self.now = datetime(2026, 11, 2, hour, minute)

    def __call__(self) -> datetime:
        return self.now

    def at(self, hour: int, minute: int = 0) -> None:
        self.now = self.now.replace(hour=hour, minute=minute)


class Repo:
    def __init__(self) -> None:
        self.info = {"250001": MailInfo("", "kunde@example.com", "d", "Post PRIO")}

    def mail_info(self, order_number):
        return self.info.get(order_number)


class Sender:
    def __init__(self) -> None:
        self.sent = []
        self.error: Exception | None = None

    def send(self, message):
        if self.error:
            raise self.error
        self.sent.append(message)


def make_queue(tmp_path, clock, **config):
    cfg = Config(token=TOKEN, mail_enabled=True, mail_test_mode=False, mail_from="noreply@example.com",
                 mail_reply_to="info@example.com", **config)
    repo, sender, events = Repo(), Sender(), []
    queue = MailQueue(cfg, repo, sender, tmp_path / "mail_queue.json", on_event=events.append, clock=clock)
    return queue, repo, sender, events


def test_collected_until_send_time(tmp_path):
    clock = Clock(10)
    queue, _, sender, _ = make_queue(tmp_path, clock)
    status = queue.request("250001", POST, "max.muster")
    assert status["status"] == "pending" and status["sendAt"] == "2026-11-02T18:00:00"
    clock.at(17, 59)
    queue.tick()
    assert sender.sent == []
    clock.at(18, 0)
    queue.tick()
    assert len(sender.sent) == 1
    message = sender.sent[0]
    assert message["To"] == "kunde@example.com" and message["Reply-To"] == "info@example.com"
    assert "250001" in message["Subject"] and POST in message.get_body(("plain",)).get_content()
    assert queue.status("250001", POST)["status"] == "sent"


def test_assigned_late_in_the_day_still_waits_for_the_batch(tmp_path):
    clock = Clock(17, 29)  # last scan before closing: still gets half an hour to be stopped
    queue, _, sender, _ = make_queue(tmp_path, clock)
    assert queue.request("250001", POST, "x")["sendAt"] == "2026-11-02T18:00:00"


def test_after_send_time_waits_for_the_next_day(tmp_path):
    clock = Clock(18, 30)
    queue, _, sender, _ = make_queue(tmp_path, clock)
    assert queue.request("250001", POST, "x")["sendAt"] == "2026-11-03T18:00:00"
    clock.at(23, 59)
    queue.tick()
    assert sender.sent == []
    clock.now = datetime(2026, 11, 3, 18, 0)
    queue.tick()
    assert len(sender.sent) == 1


def test_one_mail_per_order(tmp_path):
    clock = Clock(9)
    queue, _, sender, _ = make_queue(tmp_path, clock)
    queue.request("250001", POST, "x")
    queue.request("250001", POST_2, "x")
    clock.at(18)
    queue.tick()
    assert len(sender.sent) == 1
    text = sender.sent[0].get_body(("plain",)).get_content()
    assert POST in text and POST_2 in text


def test_cancel_and_no_second_mail(tmp_path):
    clock = Clock(9)
    queue, _, sender, _ = make_queue(tmp_path, clock)
    queue.request("250001", POST, "x")
    assert queue.cancel("250001", POST)["status"] == "cancelled"
    clock.at(17, 59)
    queue.tick()
    assert sender.sent == []

    queue.request("250001", POST_2, "x")
    clock.at(18, 10)
    queue.tick()
    assert len(sender.sent) == 1
    # Assigned again (e.g. "Erneut zuordnen"), or cancelled too late: nothing changes.
    assert queue.request("250001", POST_2, "x")["status"] == "sent"
    assert queue.cancel("250001", POST_2)["status"] == "sent"
    clock.at(19)
    queue.tick()
    assert len(sender.sent) == 1


def test_dpd_only_classic():
    info = lambda shipping: MailInfo("", "a@example.com", "d", shipping)  # noqa: E731
    assert skip_reason(DPD, info("DPD CLASSIC"), "", []) == ""
    assert skip_reason(DPD, info("dpd classic"), "", []) == ""
    assert skip_reason(DPD, info("DPD COMFORT"), "101", ["101"]) == "dpd_comfort"
    assert skip_reason(DPD, info("DPD"), "", []) == "dpd_not_classic"
    assert skip_reason(DPD, info("DPD"), "328", ["101"]) == "dpd_not_classic"
    assert skip_reason(DPD, info("DPD"), "101", ["101"]) == ""
    assert skip_reason(POST, info("Post PRIO"), "", []) == ""
    assert skip_reason("1Z999AA10123456784", info("UPS"), "", []) == "unknown_carrier"
    assert skip_reason(POST, MailInfo("", "", "d", "Post"), "", []) == "no_email"


def test_recipients_prefer_delivery_address():
    assert recipients(MailInfo("empf@example.com", "kunde@example.com", "d", "")) == ["empf@example.com"]
    assert recipients(MailInfo("", "kunde@example.com", "d", "")) == ["kunde@example.com"]
    assert recipients(MailInfo("kein mail", "a@example.com; b@example.com", "d", "")) == [
        "a@example.com", "b@example.com"]
    assert recipients(MailInfo("", "", "d", "")) == []


def test_skipped_right_away_when_no_mail(tmp_path):
    queue, repo, _, _ = make_queue(tmp_path, Clock(9))
    repo.info["250002"] = MailInfo("", "", "d", "Post PRIO")
    assert queue.request("250002", POST, "x") == {"status": "skipped", "sendAt": None, "sentAt": None,
                                                  "reason": "no_email"}


def test_languages():
    assert render("f", "1", [POST])[0] == "Votre commande 1 est en route"
    assert render("e", "1", [POST])[0] == "Your order 1 is on its way"
    assert render("x", "1", [POST])[0] == "Ihre Bestellung 1 ist unterwegs"
    assert 'lang="fr"' in render("f", "1", [POST])[2]


def test_template_shows_only_the_parcels_carriers():
    _, text, page = render("d", "250001", [POST])
    assert page.count("Sendung verfolgen &rarr;") == 1
    assert "Schweizer Post" in page and "DPD" not in page
    assert "99.37.000000.00000001" in page and f"formattedParcelCodes={POST}" in page
    assert "<b>250001</b>" in page and "den folgenden Link" in page
    assert "Schweizer Post 99.37.000000.00000001: https://" in text and "<b>" not in text

    _, _, both = render("d", "250001", [POST, DPD])
    assert both.count("Sendung verfolgen &rarr;") == 2
    assert "DPD Classic" in both and "0123 4567 8901 23" in both and "die folgenden Links" in both


def test_template_escapes_and_shows_test_note():
    _, _, page = render("d", "<script>", [POST], note="TESTMODUS – echte Empfänger: a@example.com")
    assert "<script>" not in page.split("<title>", 1)[1] and "&lt;script&gt;" in page
    assert "TESTMODUS" in page
    assert "TESTMODUS" not in render("d", "1", [POST])[2]


def test_test_mode_sends_only_to_tester(tmp_path):
    clock = Clock(9)
    queue, _, sender, _ = make_queue(tmp_path, clock)
    queue.config.mail_test_mode = True
    queue.config.mail_test_recipient = "tester@example.com"
    queue.request("250001", POST, "x")
    clock.at(18)
    queue.tick()
    message = sender.sent[0]
    assert message["To"] == "tester@example.com" and message["Subject"].startswith("[TEST]")
    assert "kunde@example.com" in message.get_body(("plain",)).get_content()


def test_several_test_recipients(tmp_path):
    clock = Clock(9)
    queue, _, sender, _ = make_queue(tmp_path, clock)
    queue.config.mail_test_mode = True
    queue.config.mail_test_recipient = "tester@example.com, zweite@example.com"
    queue.request("250001", POST, "x")
    clock.at(18)
    queue.tick()
    assert sender.sent[0]["To"] == "tester@example.com, zweite@example.com"


def test_queue_survives_restart(tmp_path):
    clock = Clock(9)
    queue, _, _, _ = make_queue(tmp_path, clock)
    queue.request("250001", POST, "x")
    again, _, sender, _ = make_queue(tmp_path, clock)
    clock.at(18)
    again.tick()
    assert len(sender.sent) == 1


def test_failed_sending_is_retried_then_reported(tmp_path):
    clock = Clock(17, 0)
    queue, _, sender, events = make_queue(tmp_path, clock)
    sender.error = OSError("relay refused")
    queue.request("250001", POST, "x")
    for i in range(MAX_ATTEMPTS):
        clock.now = clock.now.replace(hour=18 + i)
        queue.tick()
    assert queue.status("250001", POST)["status"] == "failed"
    assert any("nicht gesendet" in e for e in events)


def test_disabled_sends_nothing(tmp_path):
    queue, _, _, _ = make_queue(tmp_path, Clock(9))
    queue.config.mail_enabled = False
    assert queue.request("250001", POST, "x")["status"] == "none"


# --- through the HTTP API ---------------------------------------------------------------------

def api_with_mail(tmp_path, clock):
    repo = DemoOrderRepository()
    api, _ = make_api(tmp_path, dry_run=False, repository=repo)
    queue, _, sender, _ = make_queue(tmp_path, clock)
    queue._repository = repo
    api.mail = queue
    return api, queue, sender


def call(api, path, body):
    response = api.handle("POST", path, {}, TOKEN, json.dumps(body).encode(), "10.0.0.9", "")
    return response.status, response.body


def test_api_assign_notify_undo_and_check(tmp_path):
    clock = Clock(9)
    api, queue, sender = api_with_mail(tmp_path, clock)
    status, body = call(api, "/assign", {"orderNumber": "240500", "trackingNumber": POST, "notify": True})
    assert status == 200 and body["mail"]["status"] == "pending"

    status, body = call(api, "/check", {"items": [{"orderNumber": "240500", "trackingNumber": POST}]})
    assert body["results"][0]["mail"]["status"] == "pending"

    status, body = call(api, "/unassign", {"orderNumber": "240500", "trackingNumber": POST})
    assert body["mail"]["status"] == "cancelled"
    clock.at(18)
    queue.tick()
    assert sender.sent == []


def test_api_without_notify_and_cancel_endpoint(tmp_path):
    clock = Clock(9)
    api, queue, sender = api_with_mail(tmp_path, clock)
    _, body = call(api, "/assign", {"orderNumber": "240501", "trackingNumber": POST})
    assert body["mail"]["status"] == "none"

    call(api, "/assign", {"orderNumber": "240502", "trackingNumber": POST_2, "notify": True})
    status, body = call(api, "/mail/cancel", {"orderNumber": "240502", "trackingNumber": POST_2})
    assert status == 200 and body["mail"]["status"] == "cancelled"

    ping = api.handle("GET", "/ping", {}, TOKEN, None, "10.0.0.9", "").body
    assert ping["mail"] == {"enabled": True, "testMode": False}


def test_api_cancel_after_sending_is_refused(tmp_path):
    clock = Clock(17, 30)
    api, queue, sender = api_with_mail(tmp_path, clock)
    call(api, "/assign", {"orderNumber": "240500", "trackingNumber": POST, "notify": True})
    clock.at(18, 0)
    queue.tick()
    status, _ = call(api, "/mail/cancel", {"orderNumber": "240500", "trackingNumber": POST})
    assert status == 409


def test_service_code_reaches_the_rule(tmp_path):
    clock = Clock(9)
    api, queue, _ = api_with_mail(tmp_path, clock)
    queue.config.dpd_classic_service_codes = ["101"]
    # Demo order 240500 ships "UPS Standard": neither Classic nor Comfort, so the code decides.
    _, body = call(api, "/assign", {"orderNumber": "240500", "trackingNumber": DPD, "notify": True,
                                    "serviceCode": "101"})
    assert body["mail"]["status"] == "pending"
    _, body = call(api, "/assign", {"orderNumber": "240501", "trackingNumber": DPD, "notify": True,
                                    "serviceCode": "328"})
    assert body["mail"] == {"status": "skipped", "sendAt": None, "sentAt": None, "reason": "dpd_not_classic"}


def test_dry_run_assignments_mail_only_in_mail_test_mode(tmp_path):
    clock = Clock(9)
    repo = DemoOrderRepository()
    api, _ = make_api(tmp_path, dry_run=True, repository=repo)
    queue, _, _, _ = make_queue(tmp_path, clock)
    queue._repository = repo
    api.mail = queue
    _, body = call(api, "/assign", {"orderNumber": "240500", "trackingNumber": POST, "notify": True})
    assert body["mail"]["status"] == "none"
    queue.config.mail_test_mode = True
    _, body = call(api, "/assign", {"orderNumber": "240501", "trackingNumber": POST, "notify": True})
    assert body["mail"]["status"] == "pending"


def test_order_service_unchanged_without_mail(tmp_path):
    api, _ = make_api(tmp_path, dry_run=False, repository=DemoOrderRepository())
    _, body = call(api, "/assign", {"orderNumber": "240500", "trackingNumber": POST, "notify": True})
    assert body["status"] == "ok" and body["mail"]["status"] == "none"
    assert isinstance(api.orders, OrderService)


def test_order_list_marks_where_a_mail_is_possible(tmp_path):
    api, _, _ = api_with_mail(tmp_path, Clock(9))
    query = {"user": "demo", "trackingNumber": POST}
    orders = api.handle("GET", "/orders", query, TOKEN, None, "10.0.0.9", "").body["orders"]
    marks = {o["orderNumber"]: o["mail"] for o in orders}
    assert marks["240500"] == {"possible": True, "reason": None}
    assert marks["240503"] == {"possible": False, "reason": "no_email"}  # demo customer without address

    query["trackingNumber"] = DPD  # demo orders ship "UPS Standard"/"DHL Paket": not DPD Classic
    orders = api.handle("GET", "/orders", query, TOKEN, None, "10.0.0.9", "").body["orders"]
    assert orders[0]["mail"]["reason"] == "dpd_not_classic"
    assert all("Email" not in key and "email" not in key for key in orders[0])  # addresses stay on the server


def test_order_list_without_number_has_no_marks(tmp_path):
    api, _, _ = api_with_mail(tmp_path, Clock(9))
    orders = api.handle("GET", "/orders", {"user": "demo"}, TOKEN, None, "10.0.0.9", "").body["orders"]
    assert all("mail" not in o for o in orders)


def test_info_from_the_order_saves_the_query(tmp_path):
    queue, repo, _, _ = make_queue(tmp_path, Clock(10))
    repo.mail_info = lambda order_number: (_ for _ in ()).throw(AssertionError("no query expected"))
    info = MailInfo("", "kunde@example.com", "", "Post PRIO")
    assert queue.request("250001", POST, "x", info=info)["status"] == "pending"
    assert queue.request("250002", DPD, "x", info=MailInfo("", "k@example.com", "", "DPD COMFORT"))["status"] == "skipped"


def test_copy_for_checking_is_a_separate_mail(tmp_path):
    clock = Clock(10)
    queue, _, sender, _ = make_queue(tmp_path, clock, mail_copy_to="a@example.com, b@example.com")
    queue.request("250001", POST, "x")
    clock.at(18)
    queue.tick()
    queue.tick()
    customer, copy = sender.sent
    assert customer["To"] == "kunde@example.com" and "KOPIE" not in customer.as_string()
    assert "a@example.com" not in customer.as_string()
    assert copy["To"] == "a@example.com, b@example.com" and copy["Subject"] == "[KOPIE] " + customer["Subject"]
    assert "gesendet an: kunde@example.com" in copy.get_body(("plain",)).get_content()
    assert "gesendet an: kunde@example.com" in copy.get_body(("html",)).get_content()


def test_failed_copy_does_not_repeat_the_customer_mail(tmp_path):
    clock = Clock(10)
    queue, _, sender, _ = make_queue(tmp_path, clock, mail_copy_to="a@example.com")
    real = sender.send

    def send(message):
        if message["Subject"].startswith("[KOPIE]"):
            raise OSError("down")
        return real(message)

    sender.send = send
    queue.request("250001", POST, "x")
    clock.at(18)
    queue.tick()
    queue.tick()
    assert len(sender.sent) == 1 and queue.status("250001", POST)["status"] == "sent"


def test_no_copy_if_the_customer_mail_failed_or_in_test_mode(tmp_path):
    clock = Clock(10)
    queue, _, sender, _ = make_queue(tmp_path, clock, mail_copy_to="a@example.com")
    queue.request("250001", POST, "x")
    clock.at(18)
    sender.error = OSError("down")
    queue.tick()
    assert sender.sent == []
    sender.error = None
    queue.config.mail_test_mode, queue.config.mail_test_recipient = True, "test@example.com"
    clock.at(18, 10)
    queue.tick()
    assert [m["To"] for m in sender.sent] == ["test@example.com"]
