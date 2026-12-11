"""Phase 3, task 4: tickets in /files/ paths never reach the access log."""

import io
import logging
import logging.config

import pytest

from ainegmcp.app import log_config, mask_ticket

TICKET = "Zk3xq-Secret_Ticket_Value_1234567890abcdef"


@pytest.mark.parametrize(
    ("path", "masked"),
    [
        (f"/files/up/{TICKET}", "/files/up/***"),
        (f"/files/down/{TICKET}", "/files/down/***"),
        (f"/files/down/{TICKET}?x=1", "/files/down/***?x=1"),
        ("/mcp", "/mcp"),
        ("/healthz", "/healthz"),
        (f"/other/files/up/{TICKET}", f"/other/files/up/{TICKET}"),
    ],
)
def test_mask_ticket(path: str, masked: str) -> None:
    assert mask_ticket(path) == masked


def test_access_log_line_hides_the_ticket() -> None:
    """uvicorn's own logging config, plus the mask, on a real access record."""
    config = log_config()
    config["formatters"]["access"]["use_colors"] = False
    logging.config.dictConfig(config)
    logger = logging.getLogger("uvicorn.access")
    out = io.StringIO()
    handler = logger.handlers[0]
    assert isinstance(handler, logging.StreamHandler)
    handler.setStream(out)
    try:
        for path in (f"/files/up/{TICKET}", f"/files/down/{TICKET}"):
            logger.info(
                '%s - "%s %s HTTP/%s" %d', "127.0.0.1:5000", "GET", path, "1.1", 200
            )
    finally:
        logging.config.dictConfig({"version": 1, "disable_existing_loggers": False})
    lines = out.getvalue()
    assert TICKET not in lines
    assert '"GET /files/up/*** HTTP/1.1" 200' in lines
    assert '"GET /files/down/*** HTTP/1.1" 200' in lines
