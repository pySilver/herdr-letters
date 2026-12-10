"""The tool's folder is the owner's alone, and never reached through a link."""

from typing import TYPE_CHECKING

import pytest

from herdr_letters import home

if TYPE_CHECKING:
    from pathlib import Path


def test_the_state_folder_is_private(tmp_path: Path) -> None:
    made = tmp_path / "made"
    home.folder({"HERDR_LETTERS_HOME": str(made)}, "wake")
    opened = tmp_path / "opened"
    opened.mkdir()
    opened.chmod(0o755)
    home.folder({"HERDR_LETTERS_HOME": str(opened)})
    for folder in (made, made / "wake", opened):
        assert folder.stat().st_mode & 0o777 == 0o700
    (tmp_path / "link").symlink_to(opened)
    with pytest.raises(NotADirectoryError):
        home.folder({"HERDR_LETTERS_HOME": str(tmp_path / "link")})
