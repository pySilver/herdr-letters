"""A native MCP call must match the thread already registered on its physical terminal."""

from typing import TYPE_CHECKING
from unittest.mock import Mock, patch
from uuid import uuid4

import pytest
from mcp.server.fastmcp import Context
from mcp.types import RequestParams

from herdr_letters.cli import mcp
from herdr_letters.errors import Unanswered
from herdr_letters.seat import NATIVE

if TYPE_CHECKING:
    from collections.abc import Mapping


def context(metadata: Mapping[str, str]) -> Context:
    call = Mock(spec=Context)
    call.request_context.meta = RequestParams.Meta.model_validate(metadata)
    return call


def test_a_letter_tool_requires_the_registered_thread_and_harness() -> None:
    native = str(uuid4())
    box = Mock()
    current = Mock()
    current.owner.native = native
    current.binding.harness = "codex"
    box.service.reader.return_value = (Mock(), current)
    with patch.object(mcp, "Mailbox", return_value=box) as connect:
        for missing in ({}, {"sessionId": native}, {"threadId": "not-a-thread"}):
            with pytest.raises(Unanswered):
                mcp.mailbox(context(missing))
        connect.assert_not_called()
        assert mcp.mailbox(context({"threadId": native})) is box
        assert connect.call_args.args[0][NATIVE] == native
        with pytest.raises(Unanswered):
            mcp.mailbox(context({"threadId": str(uuid4())}))
        current.binding.harness = "worker"
        with pytest.raises(Unanswered):
            mcp.mailbox(context({"threadId": native}))


def test_the_codex_plugin_names_the_server_and_its_command() -> None:
    import json
    from pathlib import Path

    root = Path(__file__).parent.parent
    plugin = json.loads((root / ".codex-plugin" / "plugin.json").read_text())
    servers = json.loads((root / plugin["mcpServers"]).read_text())["mcpServers"]
    assert servers == {
        mcp.NAME: {
            "command": "herdr-letters",
            "args": ["mcp"],
            "env_vars": ["HC_TERMINAL_ID", "HC_TERMINAL_SOCKET", "PATH"],
        }
    }
