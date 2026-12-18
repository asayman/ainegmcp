"""Entry point: check the configuration and serve the app with uvicorn.

`python -m ainegmcp admin ...` runs the admin account CLI instead (ADR-013).
"""

import sys

import uvicorn

from ainegmcp.config import ConfigError, load_settings

# Longer than the 60 s long-poll. See docs/architecture/transport.md.
KEEP_ALIVE_S = 120


def main() -> None:
    if sys.argv[1:2] == ["admin"]:
        from ainegmcp.admin_cli import main as admin_main

        raise SystemExit(admin_main(sys.argv[2:]))
    try:
        settings = load_settings()
    except ConfigError as exc:
        print(f"ainegmcp: {exc}", file=sys.stderr)
        raise SystemExit(2) from None

    from ainegmcp.app import create_app, log_config

    uvicorn.run(
        create_app(settings),
        host=settings.host,
        port=settings.port,
        log_level=settings.log_level,
        log_config=log_config(),  # masks tickets in /files/ paths
        timeout_keep_alive=KEEP_ALIVE_S,
        proxy_headers=True,
        forwarded_allow_ips=settings.forwarded_allow_ips,
    )


if __name__ == "__main__":
    main()
