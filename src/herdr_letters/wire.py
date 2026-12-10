"""Herdr Core's own versioned documents. One compare-and-set binds a receipt to its payload."""

from typing import TYPE_CHECKING

import msgspec

from herdr_letters.core import CORE, decoded, environment, output
from herdr_letters.errors import Unanswered

if TYPE_CHECKING:
    from collections.abc import Mapping

TOOL = "herdr-letters"


class Problem(msgspec.Struct, frozen=True):
    message: str
    detail: dict[str, object] = msgspec.field(name="data", default_factory=dict)


class Reply(msgspec.Struct, frozen=True):
    body: msgspec.Raw = msgspec.field(name="result", default=msgspec.Raw(b"null"))
    error: Problem | None = None


class Conflict(Exception):
    """Another writer won this version."""


type Arguments = dict[str, object]


class Wire:
    def __init__(self, environ: Mapping[str, str]) -> None:
        self.environ = environment(environ)

    def call[Response](self, method: str, arguments: Arguments, shape: type[Response]) -> Response:
        frame = {"jsonrpc": "2.0", "id": 1, "method": method, "params": arguments}
        line = b"".join((msgspec.json.encode(frame), b"\n"))
        reply = output(self.environ, CORE, "connect", payload=line)
        answer = decoded(reply, Reply, CORE)
        if answer.error is not None:
            if answer.error.detail.get("kind") == "conflict":
                raise Conflict
            raise Unanswered(TOOL, answer.error.message)
        if bytes(answer.body) == b"null":
            raise Unanswered(TOOL, f"{method} returned no result")
        return decoded(bytes(answer.body), shape, CORE)
