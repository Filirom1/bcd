import asyncio
import json
import logging
import threading
from unittest.mock import MagicMock

from fastapi.exceptions import RequestValidationError

from src.bcd_api.core import exception_handlers
from src.bcd_api.core.exceptions import ValidationError


def _run_async(coro):
    result = []
    error = []

    def runner():
        try:
            result.append(asyncio.run(coro))
        except BaseException as exc:
            error.append(exc)

    thread = threading.Thread(target=runner)
    thread.start()
    thread.join()
    if error:
        raise error[0]
    return result[0]


def test_bcd_exception_handler_returns_structured_response(caplog):
    logger = logging.getLogger("src.bcd_api.core.exception_handlers")
    logger.addHandler(caplog.handler)
    try:
        with caplog.at_level(logging.ERROR, logger=logger.name):
            response = _run_async(
                exception_handlers.bcd_exception_handler(MagicMock(), ValidationError("bad input"))
            )
    finally:
        logger.removeHandler(caplog.handler)
    assert response.status_code == 422
    assert response.body
    assert "BCD exception" in caplog.text
    assert caplog.records[-1].levelno == logging.ERROR


def test_validation_exception_handler_returns_422(caplog):
    exc = RequestValidationError(
        [{"type": "missing", "loc": ("body", "title"), "msg": "required", "input": {}}]
    )
    logger = logging.getLogger("src.bcd_api.core.exception_handlers")
    logger.addHandler(caplog.handler)
    try:
        with caplog.at_level(logging.ERROR, logger=logger.name):
            response = _run_async(exception_handlers.validation_exception_handler(MagicMock(), exc))
    finally:
        logger.removeHandler(caplog.handler)
    assert response.status_code == 422
    assert json.loads(response.body)["error_code"] == "VALIDATION_ERROR"
    assert "Request validation failed" in caplog.text
    assert caplog.records[-1].levelno == logging.ERROR
