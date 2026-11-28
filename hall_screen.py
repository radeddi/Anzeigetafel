"""Select one active field controller and manage the local Firefox kiosk."""
import os
from pathlib import Path
import re
import socket
import subprocess
import time
from urllib.parse import urlsplit
from uuid import NAMESPACE_DNS, UUID, uuid5


def display_id(port):
    configured = os.environ.get("RADBALL_DISPLAY_ID")
    if configured:
        return UUID(configured).hex
    machine = Path("/etc/machine-id")
    identity = machine.read_text().strip() if machine.is_file() else socket.gethostname()
    return uuid5(NAMESPACE_DNS, f"radball/{identity}/{port}").hex


class Receiver:
    def __init__(self, identity, name, port):
        self.id = identity
        self.name = name[:64]
        self.port = port
        self.sender = None
        self.until = 0

    def accept(self, data, address, now, allow_legacy):
        controller = data.get("controller")
        if controller is None:
            if not allow_legacy or "display" in data:
                return False
            controller = "legacy"
        elif (not isinstance(controller, str) or not re.fullmatch("[0-9a-f]{32}", controller)
              or data.get("display") != self.id or data.get("view") not in ("game", "mirror", "results")):
            return False
        sender = address, controller
        if now < self.until and sender != self.sender:
            return False
        self.sender = sender
        self.until = now + 3
        return True

    def beacon(self, now):
        return {"type": "radball-display/2", "protocols": [2], "modes": ["game", "mirror", "results"], "id": self.id, "name": self.name, "port": self.port,
                "owner": self.sender[1] if now < self.until else ""}


def kiosk_origin(url):
    parts = urlsplit(url)
    if (parts.scheme not in ("http", "https") or not parts.hostname or parts.username is not None or
            parts.password is not None or parts.fragment or parts.query):
        raise ValueError("Ungültige Portaladresse")
    return f"{parts.scheme}://{parts.netloc}"


class Kiosk:
    def __init__(self, identity):
        self.default = os.environ.get("RADBALL_KIOSK_URL", "")
        if self.default and not re.fullmatch(r"/(?:veranstaltungen|vereine)/[1-9][0-9]*/bildschirm/", urlsplit(self.default).path):
            raise ValueError("RADBALL_KIOSK_URL benötigt einen öffentlichen Bildschirm-Link")
        self.origin = kiosk_origin(self.default) if self.default else ""
        if not self.origin and os.environ.get("RADBALL_PORTAL_ORIGIN"):
            self.origin = kiosk_origin(os.environ["RADBALL_PORTAL_ORIGIN"])
        self.profile = Path(os.environ.get("RADBALL_KIOSK_PROFILE", str(
            Path.home() / "snap/firefox/common" / ("radball-kiosk-" + identity))))
        self.process = None
        self.url = ""
        self.stopping = False
        self.retry = 0

    def for_event(self, event_id):
        if type(event_id) is int and 0 < event_id < 2**63 and self.origin:
            return f"{self.origin}/veranstaltungen/{event_id}/bildschirm/"
        return ""

    def show(self, url):
        now = time.monotonic()
        if self.process and self.process.poll() is not None:
            self.retry = 0 if self.stopping else now + 30
            self.process = None
            self.stopping = False
        if self.process:
            if self.url != url and not self.stopping:
                self.process.terminate()
                self.stopping = True
            return self.url == url and not self.stopping
        if url and now >= self.retry:
            try:
                self.profile.mkdir(parents=True, exist_ok=True, mode=0o700)
                self.process = subprocess.Popen(["firefox", "--no-remote", "--profile", str(self.profile),
                                                 "--kiosk", url], stdin=subprocess.DEVNULL)
                self.url = url
                return True
            except OSError as error:
                print(f"Kiosk konnte nicht starten: {error}", flush=True)
                self.retry = now + 30
        return False
