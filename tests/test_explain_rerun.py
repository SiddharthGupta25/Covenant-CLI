"""Tests for the rerun command of an explained case run (#42, B.4)."""

from __future__ import annotations

from pathlib import Path

import pytest

from covenance.services.explain_rerun import rerun_command


@pytest.mark.parametrize(
    ("case_run", "case_id", "every_row"),
    [
        ("refund", "refund", False),
        ("refund--1", "refund", True),
        ("refund--12", "refund", True),
        ("a--b", "a--b", False),
        ("a--b--2", "a--b", True),
        ("refund-2", "refund-2", False),
    ],
)
def test_rerun_command_names_the_case_not_the_row(
    case_run: str, case_id: str, every_row: bool
) -> None:
    rerun = rerun_command(Path("."), case_run)

    assert rerun.command == f"vow trial run --case {case_id}"
    assert rerun.every_row is every_row


def test_rerun_command_includes_a_project_folder_that_is_not_current() -> None:
    project = Path("agents") / "refund"

    rerun = rerun_command(project, "a")

    assert rerun.command == f"vow trial run {project} --case a"


@pytest.mark.parametrize(
    ("folder", "quoted"),
    [
        ("my agent", '"my agent"'),
        ("a&b", '"a&b"'),
        ("a$b", "'a$b'"),
    ],
)
def test_rerun_command_quotes_an_unsafe_project_folder(folder: str, quoted: str) -> None:
    rerun = rerun_command(Path(folder), "a")

    assert rerun.command == f"vow trial run {quoted} --case a"
