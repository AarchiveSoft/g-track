"""Order list, assignment with dry run, undo, guards, users and the pairing page."""

from __future__ import annotations

import json
import sys
from pathlib import Path
from urllib.parse import parse_qs, urlsplit

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from gtrack.database import DemoOrderRepository  # noqa: E402
from gtrack.orders import (  # noqa: E402
    FieldFull, OrderNotFound, OrderService, WrongOrder,
    append_number, contains_number, extract_numbers, remove_number,
)
from test_receiver import TOKEN, make_api  # noqa: E402

UPS = "1Z999AA10123456784"


def call(api, method, path, body=None, token=TOKEN, query=None, host="gtrack.firma.local:8765"):
    raw = json.dumps(body).encode() if body is not None else None
    return api.handle(method, path, query or {}, token, raw, "10.0.0.9", host)


def first_order(api):
    response = call(api, "GET", "/orders", query={"user": "demo"})
    assert response.status == 200
    return response.body["orders"][0]


# Real cell contents found in do_stamm.o3_versand_tracking_nr (hand-typed over the years).
REAL_CELLS = [
    "AB per eMail gesendet",
    "AUTO Max",
    "993710424210007312 / 13",
    "0608 0071448937 L",
    "99.37.104242.10008959, 99.37.104242.10008960",
    "996000517300025959      ",
    "1Z 107 4F0 91 9305 7755",
    "993710424210009915/993710424210010272",
]


@pytest.mark.parametrize("cell", REAL_CELLS)
def test_append_never_changes_existing_content(cell):
    new = append_number(cell, "06085106201938")
    assert new == cell.rstrip() + ", 06085106201938"
    assert remove_number(new, "06085106201938") == cell.rstrip()  # undo restores it exactly


def test_append_and_remove_simple_cases():
    assert append_number("", "993710424210010235") == "993710424210010235"
    assert append_number(None, "993710424210010235") == "993710424210010235"
    assert remove_number("993710424210010235", "993710424210010235") == ""
    assert remove_number("A1234567, 993710424210010235, B7654321", "993710424210010235") == "A1234567, B7654321"
    assert remove_number("993710424210010235, B7654321", "993710424210010235") == "B7654321"
    # Typed by hand (with dots) or only a part of another entry: not ours to remove.
    assert remove_number("99.37.104242.10010235", "993710424210010235") is None
    assert remove_number("1993710424210010235", "993710424210010235") is None


def test_contains_number_ignores_dots_and_spaces():
    assert contains_number("99.37.104242.10008959, 99.37.104242.10008960", "993710424210008960")
    assert contains_number("0608 5032 1450 06", "06085032145006")
    assert not contains_number("AB gemailt", "06085032145006")
    assert not contains_number(None, "06085032145006")


def test_extract_numbers_skips_notes_and_shorthand():
    assert extract_numbers("AB per eMail gesendet") == []
    assert extract_numbers("993710424210007312 / 13") == ["993710424210007312"]
    assert extract_numbers("99.37.104242.10008959, 99.37.104242.10008960") == [
        "993710424210008959", "993710424210008960"]
    assert extract_numbers("0608 0071448937 L") == ["06080071448937L"]
    assert extract_numbers(None) == []


def test_assign_keeps_raw_cell_for_the_guard():
    repo = DemoOrderRepository()
    repo.update_tracking("240500", "", "AB gemailt   ")  # trailing blanks as stored in CHAR columns
    service = OrderService(repo, dry_run=False, lookback_days=14)
    assert service.assign("240500", UPS).status == "ok"
    assert repo.get_order("240500").tracking == f"AB gemailt, {UPS}"
    assert service.unassign("240500", UPS).status == "ok"
    assert repo.get_order("240500").tracking == "AB gemailt"


def test_orders_need_a_user_with_pc_token(tmp_path):
    api, _ = make_api(tmp_path)
    assert call(api, "GET", "/orders").status == 400
    orders = call(api, "GET", "/orders", query={"user": "demo"}).body["orders"]
    assert orders and {"orderNumber", "firstName", "lastName", "zip", "trackingNumbers"} <= set(orders[0])
    dates = [o["date"] for o in orders]
    assert dates == sorted(dates, reverse=True)


def test_search_filters_orders(tmp_path):
    api, _ = make_api(tmp_path)
    hits = call(api, "GET", "/orders", query={"user": "demo", "q": "schmitt"}).body["orders"]
    assert [o["lastName"] for o in hits] == ["Schmitt"]


def test_dry_run_writes_nothing_and_prints_statement(tmp_path, caplog):
    repo = DemoOrderRepository()
    api, events = make_api(tmp_path, dry_run=True, repository=repo)
    order = first_order(api)
    response = call(api, "POST", "/assign", {"orderNumber": order["orderNumber"], "trackingNumber": UPS,
                                             "addressId": order["addressId"]})
    assert response.status == 200
    assert response.body["status"] == "dry_run" and response.body["trackingNumbers"] == [UPS]
    assert repo.get_order(order["orderNumber"]).tracking == ""  # unchanged
    out = caplog.text
    assert "DRY RUN" in out and "UPDATE do_stamm" in out and UPS in out
    assert events.order_changes and "[Testmodus]" in events.order_changes[0]


def test_assign_appends_and_is_idempotent_then_undo(tmp_path):
    repo = DemoOrderRepository()
    api, _ = make_api(tmp_path, dry_run=False, repository=repo)
    number = "240502"  # demo order that already holds one number
    existing = repo.get_order(number).tracking
    body = {"orderNumber": number, "trackingNumber": UPS}

    assert call(api, "POST", "/assign", body).body["status"] == "ok"
    assert repo.get_order(number).tracking == f"{existing}, {UPS}"
    # Retry after a lost answer: no second copy.
    assert call(api, "POST", "/assign", body).body["status"] == "already"
    assert repo.get_order(number).tracking == f"{existing}, {UPS}"

    assert call(api, "POST", "/unassign", body).body["status"] == "ok"
    assert repo.get_order(number).tracking == existing
    assert call(api, "POST", "/unassign", body).body["status"] == "not_assigned"


def test_guards(tmp_path):
    repo = DemoOrderRepository()
    api, _ = make_api(tmp_path, dry_run=False, repository=repo)
    assert call(api, "POST", "/assign", {"orderNumber": "999", "trackingNumber": UPS}).status == 404
    wrong_customer = {"orderNumber": "240500", "trackingNumber": UPS, "addressId": "1005"}
    assert call(api, "POST", "/assign", wrong_customer).status == 409
    assert repo.get_order("240500").tracking == ""
    bad = {"orderNumber": "240500'; DROP TABLE x--", "trackingNumber": UPS}
    assert call(api, "POST", "/assign", bad).status == 400
    assert call(api, "POST", "/assign", {"orderNumber": "240500", "trackingNumber": "=1+1"}).status == 400


def test_field_full(tmp_path):
    service = OrderService(DemoOrderRepository(), dry_run=False, lookback_days=14, max_length_override=20)
    service.assign("240500", "JJD000390012345678")  # 18 chars fits
    with pytest.raises(FieldFull):
        service.assign("240500", UPS)


def test_concurrent_change_is_refused(tmp_path):
    repo = DemoOrderRepository()
    service = OrderService(repo, dry_run=False, lookback_days=14)
    original_get = repo.get_order

    def stale_read(number):
        order = original_get(number)
        repo.update_tracking(number, order.tracking, "CHANGED1")  # someone edits in between
        return order

    repo.get_order = stale_read
    with pytest.raises(Exception, match="zwischenzeitlich"):
        service.assign("240500", UPS)
    assert original_get("240500").tracking == "CHANGED1"


def test_order_not_found_class():
    service = OrderService(DemoOrderRepository(), dry_run=True, lookback_days=14)
    with pytest.raises(OrderNotFound):
        service.assign("1", UPS)
    with pytest.raises(WrongOrder):
        service.assign("240500", UPS, address_id="nope")


def test_personal_token_from_web_page(tmp_path):
    api, _ = make_api(tmp_path, users={"max.muster": {"name": "Max"}})
    index = call(api, "GET", "/", token="")
    assert index.status == 200 and "Max" in index.body and "demo" in index.body  # config + DB users

    page = call(api, "GET", "/pair", token="", query={"user": "max.muster"})
    assert page.status == 200 and "<svg" in page.body
    token = api.config.users["max.muster"]["token"]
    assert token and token in page.body

    # The personal token works and binds the user: no ?user= needed.
    ping = call(api, "GET", "/ping", token=token)
    assert ping.body["user"] == "max.muster" and ping.body["userName"] == "Max"
    assert call(api, "GET", "/orders", token=token).status == 200
    assert call(api, "GET", "/pair", token="", query={"user": "nobody"}).status == 404


def test_pairing_link_uses_browser_host(tmp_path, monkeypatch):
    api, _ = make_api(tmp_path, users={"max.muster": {"name": "Max"}})
    links = []
    monkeypatch.setattr("gtrack.web.qr_svg", lambda text: links.append(text) or "<svg/>")
    call(api, "GET", "/pair", token="", query={"user": "max.muster"}, host="gtrack.firma.local:8765")
    call(api, "GET", "/pair", token="", query={"user": "max.muster"}, host="")
    call(api, "GET", "/pair", token="", query={"user": "max.muster"}, host="localhost:8765")
    first, fallback, local = (parse_qs(urlsplit(link).query) for link in links)
    assert local["host"] == ["10.0.0.5"]  # "localhost" would point the phone at itself
    assert first["host"] == ["gtrack.firma.local"] and first["user"] == ["max.muster"]
    assert first["userName"] == ["Max"] and first["token"] == [api.config.users["max.muster"]["token"]]
    assert fallback["host"] == ["10.0.0.5"]  # no Host header: the PC's own address


def test_configured_server_name_wins(tmp_path, monkeypatch):
    api, _ = make_api(tmp_path, users={"max.muster": {"name": "Max"}}, server_name="gtrack.firma.local")
    links = []
    monkeypatch.setattr("gtrack.web.qr_svg", lambda text: links.append(text) or "<svg/>")
    call(api, "GET", "/pair", token="", query={"user": "max.muster"}, host="10.0.0.5:8765")
    call(api, "GET", "/pair", token="", query={"location": "1"}, host="")
    assert len(links) == 2
    assert all(parse_qs(urlsplit(link).query)["host"] == ["gtrack.firma.local"] for link in links)


def test_web_page_can_be_disabled(tmp_path):
    api, _ = make_api(tmp_path, web_page=False)
    assert call(api, "GET", "/", token="").status == 404


def test_users_endpoint(tmp_path):
    api, _ = make_api(tmp_path, users={"f.mueller": {"name": "Franzi"}})
    body = call(api, "GET", "/users").body
    assert [u["name"] for u in body["users"]] == ["demo", "Franzi"]
    assert body["locations"] == [{"id": "1", "name": "Bern"}, {"id": "2", "name": "Zürich"}]


def test_friendly_default_names_and_clashes(tmp_path):
    from gtrack.users import default_name

    assert default_name("max.muster") == "Max"
    assert default_name("f.mueller") == "F. Mueller"
    assert default_name("Frontdesk") == "Frontdesk"
    api, _ = make_api(tmp_path, users={"lukas.beispiel": {}, "lukas.meier": {}, "joerg.b": {"name": "Jörg"}})
    names = [u.name for u in api.users.users()]
    assert names == ["Jörg", "Lukas B.", "Lukas M."]


def test_location_orders_include_mixed(tmp_path):
    api, _ = make_api(tmp_path)
    zurich = call(api, "GET", "/orders", query={"location": "2"}).body
    bern = call(api, "GET", "/orders", query={"location": "1"}).body
    assert zurich["locationName"] == "Zürich"
    zurich_numbers = {o["orderNumber"] for o in zurich["orders"]}
    bern_numbers = {o["orderNumber"] for o in bern["orders"]}
    assert "240502" in zurich_numbers and "240502" in bern_numbers  # mixed order is in both
    mixed = next(o for o in zurich["orders"] if o["orderNumber"] == "240502")
    assert mixed["locations"] == ["Bern", "Zürich"]
    assert call(api, "GET", "/orders", query={"location": "9"}).status == 400


def test_location_token_scopes_orders_and_actor(tmp_path):
    api, events = make_api(tmp_path)
    page = call(api, "GET", "/pair", token="", query={"who": "location:2"})
    assert page.status == 200 and "Zürich" in page.body
    token = api.config.locations["2"]["token"]

    ping = call(api, "GET", "/ping", token=token).body
    assert ping["location"] == "2" and ping["locationName"] == "Zürich" and "user" not in ping
    orders = call(api, "GET", "/orders", token=token, query={"location": "1"}).body  # can't switch scope
    assert orders["location"] == "2"
    first = orders["orders"][0]
    call(api, "POST", "/assign", {"orderNumber": first["orderNumber"], "trackingNumber": UPS}, token=token)
    assert "Gerät Zürich" in events.order_changes[0]


def test_personal_token_can_switch_to_location(tmp_path):
    api, events = make_api(tmp_path, users={"max.muster": {}})
    call(api, "GET", "/pair", token="", query={"user": "max.muster"})
    token = api.config.users["max.muster"]["token"]

    mine = call(api, "GET", "/orders", token=token).body
    assert mine["user"] == "max.muster"
    assert mine["availableLocations"] == [{"id": "1", "name": "Bern"}, {"id": "2", "name": "Zürich"}]
    zurich = call(api, "GET", "/orders", token=token, query={"location": "2"}).body
    assert zurich["location"] == "2" and "user" not in zurich

    first = zurich["orders"][0]
    call(api, "POST", "/assign", {"orderNumber": first["orderNumber"], "trackingNumber": "06085106201938"}, token=token)
    assert "(max.muster)" in events.order_changes[0]  # still logged as the person
    assert "DPD 06085106201938" in events.order_changes[0]


def test_home_location_limits_switch_options(tmp_path):
    api, _ = make_api(tmp_path, users={"max.muster": {"location": "2"}, "kurt.muster": {}})
    for login in ("max.muster", "kurt.muster"):
        call(api, "GET", "/pair", token="", query={"user": login})
    max_token = api.config.users["max.muster"]["token"]
    kurt = api.config.users["kurt.muster"]["token"]

    assert call(api, "GET", "/orders", token=max_token).body["availableLocations"] == [{"id": "2", "name": "Zürich"}]
    assert len(call(api, "GET", "/orders", token=kurt).body["availableLocations"]) == 2  # no home: all


def test_hidden_users_are_not_offered(tmp_path):
    api, _ = make_api(tmp_path, users={"Frontdesk": {"hidden": True}, "max.muster": {}})
    index = call(api, "GET", "/", token="").body
    assert "Frontdesk" not in index and "Max" in index
    assert call(api, "GET", "/pair", token="", query={"user": "Frontdesk"}).status == 404
    assert "Frontdesk" not in [u["login"] for u in call(api, "GET", "/users").body["users"]]


def test_user_settings_roundtrip(tmp_path):
    from gtrack.users import UserSettings

    api, _ = make_api(tmp_path, users={"max.muster": {"token": "abcdef0123456789"}})
    rows = {r.login: r for r in api.users.settings_rows(["Frontdesk", "joerg.beispiel"])}
    assert rows["max.muster"].paired and rows["joerg.beispiel"].default_name == "Joerg"

    api.users.apply_settings([
        UserSettings("max.muster", "", "Max", hidden=False, location="2", paired=True),
        UserSettings("Frontdesk", "", "Frontdesk", hidden=True, location="", paired=False),
        UserSettings("joerg.beispiel", "Jörg", "Joerg", hidden=False, location="1", paired=False),
    ])
    users = api.config.users
    assert users["max.muster"] == {"token": "abcdef0123456789", "location": "2"}  # token kept
    assert users["Frontdesk"] == {"hidden": True}
    assert users["joerg.beispiel"] == {"name": "Jörg", "location": "1"}

    api.users.apply_settings([UserSettings("Frontdesk", "", "Frontdesk", False, "", False)])
    assert "Frontdesk" not in users  # nothing left to remember


def test_location_token_gets_no_switch_options(tmp_path):
    api, _ = make_api(tmp_path)
    call(api, "GET", "/pair", token="", query={"location": "2"})
    token = api.config.locations["2"]["token"]
    assert "availableLocations" not in call(api, "GET", "/orders", token=token).body


def test_carrier_detection_and_links():
    from gtrack.carriers import Carrier, detect_carrier, tracking_url

    assert detect_carrier("993710424210008738") == Carrier.POST
    assert detect_carrier("06085106201938") == Carrier.DPD
    assert detect_carrier("1Z999AA10123456784") == Carrier.UNKNOWN
    assert tracking_url("06085106201938") == (
        "https://www.dpdgroup.com/ch/mydpd/my-parcels/incoming?parcelNumber=06085106201938")
    assert "993710424210008738" in tracking_url("993710424210008738")
    assert tracking_url("ABC") is None


def test_bare_computer_name_falls_back_to_ip(tmp_path, monkeypatch):
    api, _ = make_api(tmp_path, users={"max.muster": {}})
    links = []
    monkeypatch.setattr("gtrack.web.qr_svg", lambda text: links.append(text) or "<svg/>")
    call(api, "GET", "/pair", token="", query={"user": "max.muster"}, host="SERVER01:8765")
    assert parse_qs(urlsplit(links[0]).query)["host"] == ["10.0.0.5"]


def test_order_open_in_the_erp_gets_a_clear_message(tmp_path):
    """SQL Anywhere -210 (row locked) used to reach the phone as "Datenbank nicht erreichbar"."""
    import pyodbc

    from gtrack.database import _explain_lock, locked_message
    from gtrack.orders import OrderLocked

    erp_error = pyodbc.Error("40001", "[40001] [Sybase][ODBC Driver][SQL Anywhere]Benutzer 'org' hat die Zeile "
                                      "in 'do_stamm' gesperrt (-210) (SQLExecDirectW)")
    with pytest.raises(OrderLocked) as caught:
        with _explain_lock("250831"):
            raise erp_error
    assert str(caught.value) == locked_message("250831", str(erp_error))
    assert "250831" in str(caught.value) and "Benutzer org" in str(caught.value)

    with pytest.raises(pyodbc.Error):  # anything else stays a database error
        with _explain_lock("250831"):
            raise pyodbc.Error("08001", "connection failed")

    class LockedRepo(DemoOrderRepository):
        def update_tracking(self, order_number, expected, new):
            raise OrderLocked(locked_message(order_number, str(erp_error)))

    api, _ = make_api(tmp_path, dry_run=False, repository=LockedRepo())
    body = json.dumps({"orderNumber": "240500", "trackingNumber": "993700000000000001"}).encode()
    response = api.handle("POST", "/assign", {}, TOKEN, body, "10.0.0.9", "")
    assert response.status == 409 and "im ERP gerade geöffnet" in response.body["message"]
