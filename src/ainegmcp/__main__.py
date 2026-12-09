"""Entry point. The uvicorn server is wired up in Phase 1, task 7."""

import sys

from ainegmcp.config import ConfigError, load_settings


def main() -> None:
    try:
        settings = load_settings()
    except ConfigError as exc:
        print(f"ainegmcp: {exc}", file=sys.stderr)
        raise SystemExit(2) from None
    print(
        f"ainegmcp: configuration ok ({settings.host}:{settings.port}). "
        "Server not implemented yet (Phase 1, task 7).",
        file=sys.stderr,
    )


if __name__ == "__main__":
    main()
