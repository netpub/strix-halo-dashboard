from __future__ import annotations

import ipaddress
import logging

import uvicorn

from halo_dash.app import create_app
from halo_dash.config import load_config

log = logging.getLogger("halo_dash")


def main() -> None:
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s")
    config = load_config()
    if not config.auth_user and not _is_loopback(config.host):
        log.warning(
            "No authentication configured and listening on %s. "
            "Set HALO_AUTH_USER and HALO_AUTH_PASSWORD or restrict access in front of the dashboard.",
            config.host,
        )
    uvicorn.run(create_app(config), host=config.host, port=config.port, log_level="info")


def _is_loopback(host: str) -> bool:
    if host == "localhost":
        return True
    try:
        return ipaddress.ip_address(host.strip("[]")).is_loopback
    except ValueError:
        return False


if __name__ == "__main__":
    main()
