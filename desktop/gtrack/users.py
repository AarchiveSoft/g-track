"""Who a phone belongs to: a person (DB login) or a stock location (shared device), with tokens."""

from __future__ import annotations

import hmac
import threading
from collections import Counter
from dataclasses import dataclass
from typing import Callable, Iterable

from .config import Config, new_token


@dataclass(frozen=True)
class User:
    login: str  # as stored in do_stamm.o1_user_name_last_update, e.g. "max.muster"
    name: str  # shown on the phone / web page, e.g. "Max"
    hidden: bool = False  # e.g. "Frontdesk": a shared PC login, not a person → not offered for pairing
    location: str = ""  # home stock location, e.g. "2"; "" = may switch to every location


@dataclass(frozen=True)
class UserSettings:
    """One row of the "Benutzer verwalten" dialog."""

    login: str
    custom_name: str  # "" = automatic name
    default_name: str
    hidden: bool
    location: str
    paired: bool  # has a personal token (a phone was paired at some point)
    galaxus: str = ""  # GALAXUS_ACCESS: "" (off), "optional", "always"


# Galaxus parcels on the phone (several orders, one tracking number; gtrack/galaxus.py):
# "always" = the mode is always available (main logistics person), "optional" = the person can switch
# it on in the app's settings (stand-ins), "" = not shown.
GALAXUS_ACCESS = ("", "optional", "always")


@dataclass(frozen=True)
class Location:
    id: str  # art_proto.p2_lagerort, e.g. "2"
    name: str  # e.g. "Zürich"
    galaxus: str = ""  # GALAXUS_ACCESS of the location's shared phone


def default_name(login: str) -> str:
    """'max.muster' -> 'Max', 'f.mueller' -> 'F. Mueller', 'Frontdesk' -> 'Frontdesk'."""
    first, _, last = login.partition(".")
    if not last:
        return login
    if len(first) == 1:
        return f"{first.upper()}. {last[:1].upper()}{last[1:]}"
    return first[:1].upper() + first[1:]


def _with_last_initial(login: str, name: str) -> str:
    """'Lukas' for 'lukas.beispiel' -> 'Lukas B.' (used when two people share a first name)."""
    _, _, last = login.partition(".")
    return f"{name} {last[:1].upper()}." if last else f"{name} ({login})"


class UserDirectory:
    """Backed by Config.users / Config.locations; `save` persists the config after a new token."""

    def __init__(self, config: Config, save: Callable[[], None]) -> None:
        self._config = config
        self._save = save
        self._lock = threading.Lock()

    # --- people -----------------------------------------------------------------------------

    def display_name(self, login: str) -> str:
        entry = self._config.users.get(login) or {}
        return entry.get("name") or default_name(login)

    def user_for_token(self, token: str) -> str | None:
        return self._match(self._config.users, token)

    def token_for(self, login: str) -> str:
        """Personal token for this login; created and saved on first use."""
        return self._token(self._config.users, login)

    def users(self, extra_logins: Iterable[str] = (), include_hidden: bool = False) -> list[User]:
        """Configured users plus logins seen in the database, sorted by friendly name.
        People with the same first name get their last initial. Hidden ones only on request."""
        logins = set(self._config.users) | {login for login in extra_logins if login}
        names = {login: self.display_name(login) for login in logins}
        clashes = {name for name, count in Counter(names.values()).items() if count > 1}
        users = []
        for login, name in names.items():
            entry = self._config.users.get(login) or {}
            hidden = bool(entry.get("hidden"))
            if hidden and not include_hidden:
                continue
            users.append(User(login, _with_last_initial(login, name) if name in clashes else name,
                              hidden, str(entry.get("location") or "")))
        return sorted(users, key=lambda u: (u.name.casefold(), u.login))

    def home_location(self, login: str) -> str:
        entry = self._config.users.get(login) or {}
        location = str(entry.get("location") or "")
        return location if location in self._config.locations else ""

    def galaxus_access(self, login: str | None) -> str:
        """"always", "optional" or "" for this person."""
        entry = self._config.users.get(login or "") or {}
        value = str(entry.get("galaxus") or "")
        return value if value in GALAXUS_ACCESS else ""

    def settings_rows(self, extra_logins: Iterable[str] = ()) -> list[UserSettings]:
        logins = set(self._config.users) | {login for login in extra_logins if login}
        rows = []
        for login in logins:
            entry = self._config.users.get(login) or {}
            rows.append(UserSettings(
                login=login, custom_name=entry.get("name") or "", default_name=default_name(login),
                hidden=bool(entry.get("hidden")), location=str(entry.get("location") or ""),
                paired=bool(entry.get("token")),
                galaxus=self.galaxus_access(login),
            ))
        # Shown people first, alphabetically; hidden logins at the end.
        return sorted(rows, key=lambda r: (r.hidden, (r.custom_name or r.default_name).casefold()))

    def apply_settings(self, rows: Iterable[UserSettings], location_galaxus: dict[str, str] | None = None) -> None:
        """Store the dialog's rows (and the shared phones' Galaxus access per location). Tokens are
        kept; entries with nothing to remember are dropped."""
        with self._lock:
            for location_id, value in (location_galaxus or {}).items():
                entry = self._config.locations.get(location_id)
                if entry is None:
                    continue
                if value in GALAXUS_ACCESS and value:
                    entry["galaxus"] = value
                else:
                    entry.pop("galaxus", None)
            for row in rows:
                entry = dict(self._config.users.get(row.login) or {})
                galaxus = row.galaxus if row.galaxus in GALAXUS_ACCESS else ""
                for key, value in (("name", row.custom_name.strip()), ("location", row.location),
                                   ("galaxus", galaxus)):
                    if value:
                        entry[key] = value
                    else:
                        entry.pop(key, None)
                if row.hidden:
                    entry["hidden"] = True
                else:
                    entry.pop("hidden", None)
                if entry:
                    self._config.users[row.login] = entry
                else:
                    self._config.users.pop(row.login, None)
            self._save()

    # --- stock locations (shared devices) ---------------------------------------------------

    def location_name(self, location_id: str) -> str:
        entry = self._config.locations.get(location_id) or {}
        return entry.get("name") or f"Lagerort {location_id}"

    def location_names(self) -> dict[str, str]:
        return {loc: self.location_name(loc) for loc in self._config.locations}

    def location_for_token(self, token: str) -> str | None:
        return self._match(self._config.locations, token)

    def token_for_location(self, location_id: str) -> str:
        return self._token(self._config.locations, location_id)

    def location_galaxus_access(self, location_id: str) -> str:
        """"always", "optional" or "" for the location's shared phone."""
        value = str((self._config.locations.get(location_id) or {}).get("galaxus") or "")
        return value if value in GALAXUS_ACCESS else ""

    def locations(self) -> list[Location]:
        return [Location(loc, self.location_name(loc), self.location_galaxus_access(loc))
                for loc in sorted(self._config.locations)]

    # --- helpers ----------------------------------------------------------------------------

    def _match(self, entries: dict[str, dict], token: str) -> str | None:
        if not token:
            return None
        with self._lock:
            candidates = [(key, entry.get("token") or "") for key, entry in entries.items()]
        for key, entry_token in candidates:
            if entry_token and hmac.compare_digest(entry_token.encode(), token.encode()):
                return key
        return None

    def _token(self, entries: dict[str, dict], key: str) -> str:
        with self._lock:
            entry = entries.setdefault(key, {})
            if not entry.get("token"):
                entry["token"] = new_token()
                self._save()
            return entry["token"]
