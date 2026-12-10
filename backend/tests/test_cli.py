"""Operator CLI helpers."""

import io

from app.cli import read_password_line


def test_password_from_stdin_drops_line_ending_and_bom():
    assert read_password_line(io.StringIO("﻿Dev-Secret-Phrase-1\r\n")) == "Dev-Secret-Phrase-1"
    assert read_password_line(io.StringIO("plain-passphrase-42\n")) == "plain-passphrase-42"
