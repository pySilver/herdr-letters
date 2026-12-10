"""The four letter operations for a Codex session in a Herdr terminal, as MCP tools."""

import os

from mcp.server.fastmcp import Context, FastMCP
from mcp.types import ToolAnnotations
from msgspec.structs import asdict

from herdr_letters.cli.verbs import messages
from herdr_letters.errors import Unanswered
from herdr_letters.hook.command import terminal
from herdr_letters.mailbox import Mailbox
from herdr_letters.seat import NATIVE, canonical
from herdr_letters.wire import TOOL

NAME = "herdr_letters"


def mailbox(context: Context) -> Mailbox:
    """Match the thread attested by Codex to the process registered by SessionStart."""
    meta = context.request_context.meta
    native = (meta.model_extra or {}).get("threadId") if meta else None
    if not isinstance(native, str):
        raise Unanswered(TOOL, "Codex supplied no native thread for this tool call")
    box = Mailbox({**os.environ, NATIVE: canonical(native)})
    _, current = box.service.reader()
    if current.binding.harness != "codex" or current.owner.native != native:
        raise Unanswered(TOOL, "this thread does not own the registered terminal")
    return box


def send(
    context: Context, recipient: str, body: str, delivery: str | None = None
) -> dict[str, object]:
    """Send text to a peer terminal (t7, or machine/t7). Reuse the delivery key to retry."""
    receipt = mailbox(context).send(recipient, body, delivery)
    return asdict(receipt)


def read(context: Context) -> dict[str, object]:
    """Read the pending letters addressed to this native session."""
    return messages(0, (), mailbox(context))


def ack(context: Context, message: str) -> dict[str, object]:
    """Acknowledge this letter after receipt. The sender keeps its receipt."""
    mailbox(context).ack((message,))
    return {"acknowledged": [message]}


def reply(
    context: Context, message: str, body: str, delivery: str | None = None
) -> dict[str, object]:
    """Reply to the sender on record for this letter, also after its acknowledgment."""
    receipt = mailbox(context).reply(message, body, delivery)
    return asdict(receipt)


def serve() -> None:
    """Serve the trusted plugin over its standard streams. Listen on no network port."""
    server = FastMCP(NAME)
    if terminal(os.environ):
        server.add_tool(read, annotations=ToolAnnotations(readOnlyHint=True, openWorldHint=False))
        server.add_tool(ack, annotations=ToolAnnotations(idempotentHint=True, openWorldHint=False))
        for method in (send, reply):
            server.add_tool(method, annotations=ToolAnnotations(destructiveHint=False))
    server.run(transport="stdio")
