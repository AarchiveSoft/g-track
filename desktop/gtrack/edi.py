"""What all Galaxus EDI documents share: target, folders, schema check and the SFTP connection.

galaxus_target "local" keeps everything on this PC (files are only written, orders come from the
local inbox folder), "test" uses Galaxus's test folders (PIT), "live" the live folders.
"""

from __future__ import annotations

import base64
import hashlib
import logging
import posixpath
from contextlib import contextmanager
from pathlib import Path
from typing import Iterator, Protocol

from resource_utils import resource_path

from .config import Config, config_file

log = logging.getLogger(__name__)

TARGETS = ("local", "test", "live")

OPENTRANS_NS = "http://www.opentrans.org/XMLSchema/2.1"
BMECAT_NS = "http://www.bmecat.org/bmecat/2005"

# Galaxus's schema (help center, "Order Management Automation": Auftragsdaten-xsd-files-v4-2-0.zip),
# bundled so every file is checked before it leaves. galaxus_xsd_path overrides it (a newer version).
BUNDLED_XSD = Path("assets/galaxus-xsd/opentrans_2_1_DG_Subset_v20.xsd")

# Galaxus: upload under this prefix, rename when complete (their importer skips these files).
TEMP_PREFIX = "tmp_"

# Not allowed in Galaxus file names.
FORBIDDEN_CHARS = set(" *?!|\\/'\"{}<>;,^()$~")


def target(config: Config) -> str:
    return config.galaxus_target if config.galaxus_target in TARGETS else "local"


def galaxus_dir(config: Config) -> Path:
    """Root folder for every sent and received Galaxus file (delr/, ordr/, ordp/, inbox/)."""
    return Path(config.galaxus_dir) if config.galaxus_dir.strip() else config_file().with_name("galaxus")


def out_dir(config: Config) -> str:
    """Remote folder for our documents (partner2dg)."""
    return config.sftp_out_test_dir if target(config) == "test" else config.sftp_out_live_dir


def in_dir(config: Config) -> str:
    """Remote folder for Galaxus's documents (dg2partner)."""
    return config.sftp_in_test_dir if target(config) == "test" else config.sftp_in_live_dir


def safe_name(name: str) -> bool:
    return bool(name) and not (set(name) & FORBIDDEN_CHARS)


def xsd_path(config: Config) -> str:
    return config.galaxus_xsd_path.strip() or str(resource_path(BUNDLED_XSD))


def validate(data: bytes, xsd: str) -> list[str]:
    """Schema errors against opentrans_2_1_DG_Subset.xsd; [] if valid."""
    from lxml import etree

    schema = etree.XMLSchema(etree.parse(xsd))
    document = etree.fromstring(data)
    if schema.validate(document):
        return []
    return [f"line {e.line}: {e.message}" for e in schema.error_log]


def check(config: Config, data: bytes) -> list[str]:
    """validate() with the configured schema; a broken schema counts as an error, never as valid."""
    try:
        return validate(data, xsd_path(config))
    except Exception as exc:
        return [f"schema check failed: {exc}"]


def archive(folder: Path, name: str, data: bytes) -> Path | None:
    try:
        folder.mkdir(parents=True, exist_ok=True)
        path = folder / name
        path.write_bytes(data)
        return path
    except OSError as exc:
        log.warning("Could not archive %s: %s", name, exc)
        return None


# --- transport --------------------------------------------------------------------------------

class Uploader(Protocol):
    def upload(self, remote_dir: str, file_name: str, data: bytes) -> None:
        """Puts the file there completely or raises."""


class HostKeyMismatch(Exception):
    pass


def fingerprint(key_bytes: bytes) -> str:
    """OpenSSH style: "SHA256:" + base64 without padding."""
    return "SHA256:" + base64.b64encode(hashlib.sha256(key_bytes).digest()).decode().rstrip("=")


class SftpSession:
    """One open connection; only use inside SftpClient.session()."""

    def __init__(self, sftp) -> None:
        self._sftp = sftp

    def list_files(self, remote_dir: str) -> list[str]:
        """Plain files in the folder, without unfinished uploads."""
        import stat

        return sorted(entry.filename for entry in self._sftp.listdir_attr(remote_dir)
                      if stat.S_ISREG(entry.st_mode or 0) and not entry.filename.startswith(TEMP_PREFIX))

    def read(self, remote_dir: str, name: str) -> bytes:
        with self._sftp.open(posixpath.join(remote_dir, name), "rb") as remote:
            return remote.read()

    def remove(self, remote_dir: str, name: str) -> None:
        self._sftp.remove(posixpath.join(remote_dir, name))

    def upload(self, remote_dir: str, file_name: str, data: bytes) -> None:
        final = posixpath.join(remote_dir, file_name)
        temporary = posixpath.join(remote_dir, TEMP_PREFIX + file_name)
        with self._sftp.open(temporary, "wb") as remote:
            remote.write(data)
        size = self._sftp.stat(temporary).st_size
        if size != len(data):
            self._sftp.remove(temporary)
            raise OSError(f"upload incomplete: {size} of {len(data)} bytes")
        try:
            self._sftp.posix_rename(temporary, final)
        except OSError:  # server without the OpenSSH extension
            self._sftp.rename(temporary, final)


class SftpClient:
    """Galaxus's SFTP server. Checks the host key before sending the password."""

    def __init__(self, config: Config) -> None:
        self.config = config

    @contextmanager
    def session(self) -> Iterator[SftpSession]:
        import paramiko

        c = self.config
        transport = paramiko.Transport((c.sftp_host, c.sftp_port))
        try:
            transport.start_client(timeout=30)
            self._check_host_key(transport.get_remote_server_key())
            transport.auth_password(c.sftp_user, c.sftp_password)
            sftp = paramiko.SFTPClient.from_transport(transport)
            try:
                yield SftpSession(sftp)
            finally:
                sftp.close()
        finally:
            transport.close()

    def upload(self, remote_dir: str, file_name: str, data: bytes) -> None:
        with self.session() as session:
            session.upload(remote_dir, file_name, data)

    def _check_host_key(self, key) -> None:
        got = fingerprint(key.asbytes())
        expected = self.config.sftp_host_key_sha256.strip()
        if not expected:
            raise HostKeyMismatch(f"sftp_host_key_sha256 is not set; the server's key is {got}. "
                                  "Check it and put it into config.json.")
        if got != expected:
            raise HostKeyMismatch(f"SFTP host key changed: got {got}, expected {expected}")
