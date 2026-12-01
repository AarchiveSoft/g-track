"""Which carrier a tracking number belongs to, and the matching public tracking link.

Used for the customer emails (gtrack/mail.py) and the window's activity list. The tracking cell in
the database only holds the numbers, so the carrier is derived from the number's format when it's needed.
The same rules exist in the Android app (TrackingNumberParser).
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from enum import Enum


class Carrier(Enum):
    POST = "post"
    DPD = "dpd"
    UNKNOWN = "unknown"


@dataclass(frozen=True)
class CarrierInfo:
    name: str
    # o2_spedition values of this carrier start with this (e.g. "Post PRIO", "DPD COMFORT").
    shipping_prefix: str
    # {number} is replaced by the tracking number. Check a link by hand after changing it.
    tracking_url: str


CARRIERS: dict[Carrier, CarrierInfo] = {
    Carrier.POST: CarrierInfo("Post", "Post", "https://www.post.ch/swisspost-tracking?formattedParcelCodes={number}"),
    # DPD Switzerland's tracking (checked 2026-11-04). tracking.dpd.de is DPD Germany and only shows a
    # "go to your destination country" page for Swiss parcels.
    Carrier.DPD: CarrierInfo("DPD", "DPD",
                             "https://www.dpdgroup.com/ch/mydpd/my-parcels/incoming?parcelNumber={number}"),
}

# Swiss Post domestic parcels: 18 digits starting with 99 (ours start with 9937, e.g. 993710424210008738).
_POST = re.compile(r"^99\d{16}$")
# DPD parcel numbers: 14 digits (e.g. 06085106201938).
_DPD = re.compile(r"^\d{14}$")


def detect_carrier(number: str) -> Carrier:
    number = number.strip()
    if _POST.match(number):
        return Carrier.POST
    if _DPD.match(number):
        return Carrier.DPD
    return Carrier.UNKNOWN


def tracking_url(number: str) -> str | None:
    info = CARRIERS.get(detect_carrier(number))
    return info.tracking_url.format(number=number) if info else None
