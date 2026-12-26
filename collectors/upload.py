"""Send an explicitly opted-in reading to Home Assistant without a HA token."""

import ipaddress
import json
import os
import re
from urllib.parse import urlsplit, urlunsplit
from urllib.request import HTTPRedirectHandler, ProxyHandler, Request, build_opener

KEY = re.compile(r"[A-Za-z0-9_-]{32,128}\Z")
INGEST_PATH = "/api/spectrum_observatory/power"
# Same ceiling as CollectorView. Keep the standalone tools independent of Core.
MAX_BODY = 128 * 1024


def collector_url(base: str, allow_insecure_loopback=False) -> str:
    if any(ord(char) <= 32 or ord(char) == 127 for char in base):
        raise ValueError("URL contains whitespace or a control character")
    url = urlsplit(base)
    if (
        not url.hostname
        or url.username is not None
        or url.password is not None
        or url.path not in ("", "/")
        or "?" in base
        or "#" in base
    ):
        raise ValueError("Use only the origin of the Home Assistant server")
    if url.port is not None and not 1 <= url.port <= 65535:
        raise ValueError("Invalid port")
    if url.scheme != "https":
        try:
            is_local = ipaddress.ip_address(url.hostname).is_loopback
        except ValueError:
            is_local = False
        if not (allow_insecure_loopback and is_local and url.scheme == "http"):
            raise ValueError(
                "Use HTTPS; plain HTTP is allowed only on an explicitly opted-in loopback address"
            )
    return urlunsplit((url.scheme, url.netloc, INGEST_PATH, "", ""))


class _NoRedirect(HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None


def add_output_args(parser, *, value_action="store", flag_action="store_true"):
    dest = parser.add_mutually_exclusive_group(required=True)
    dest.add_argument(
        "--ha-url", action=value_action, help="Home Assistant HTTPS origin"
    )
    dest.add_argument(
        "--stdout",
        action=flag_action,
        help="Print JSON lines without making network requests",
    )
    parser.add_argument(
        "--allow-insecure-loopback",
        action=flag_action,
        help="Allow HTTP to a literal loopback address for local tests",
    )


def _encode(data):
    return json.dumps(data, allow_nan=False, separators=(",", ":")).encode("utf-8")


def make_output(args, *, smaller_frames=None):
    if args.stdout:
        return lambda data: print(
            json.dumps(data, allow_nan=False, separators=(",", ":")), flush=True
        )
    url = collector_url(args.ha_url, args.allow_insecure_loopback)
    key = os.getenv("SPECTRUM_COLLECTOR_KEY", "")
    if not KEY.fullmatch(key):
        raise ValueError("Set SPECTRUM_COLLECTOR_KEY to the configured collector key")
    client = build_opener(ProxyHandler({}), _NoRedirect())

    def post(data):
        body = _encode(data)
        if smaller_frames is not None and len(body) > MAX_BODY:
            for frame in smaller_frames(data):
                body = _encode(frame)
                if len(body) <= MAX_BODY:
                    break
            else:
                raise OSError("Collector report exceeds the 128 KiB upload limit")
        request = Request(
            url,
            data=body,
            headers={"Content-Type": "application/json", "X-Spectrum-Key": key},
            method="POST",
        )
        with client.open(request, timeout=4) as response:
            if response.status != 202:
                raise OSError(f"Unexpected collector response: HTTP {response.status}")

    return post
