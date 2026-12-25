"""One error type for every surface. REST and MCP both serialise it to the same structure."""

import json
from typing import Any


class DomainError(Exception):
    def __init__(self, code: str, message: str, *, status: int = 400, **details: Any):
        super().__init__(message)
        self.code, self.message, self.status, self.details = code, message, status, details

    def as_dict(self) -> dict[str, Any]:
        return {"code": self.code, "message": self.message, "details": self.details}


def error_of(result: Any) -> dict[str, Any] | None:
    """The {code, message, details} of a failed MCP call. None if bad arguments stopped it before the tool ran."""
    try:
        return json.loads(result.content[0].text)["error"]
    except (IndexError, AttributeError, KeyError, TypeError, ValueError):
        return None
