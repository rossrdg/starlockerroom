"""The local console email backend prints readable text, not base64."""

from __future__ import annotations

import io

from django.core.mail import EmailMessage

from config.mail import ReadableConsoleBackend


def test_cyrillic_body_and_links_are_printed_as_they_are() -> None:
    stream = io.StringIO()
    message = EmailMessage(
        "Потвърдете имейла си",
        "Здравейте,\n\nhttp://127.0.0.1:8000/verify/abc:def/\n",
        "StarLockerRoom <no-reply@localhost>",
        ["parent@example.com"],
    )
    assert ReadableConsoleBackend(stream=stream).send_messages([message]) == 1
    output = stream.getvalue()
    assert "Subject: Потвърдете имейла си" in output
    assert "To: parent@example.com" in output
    assert "Здравейте," in output
    assert "http://127.0.0.1:8000/verify/abc:def/" in output


def test_settings_use_it_only_with_debug_on() -> None:
    import os
    import subprocess
    import sys

    code = (
        "import django; django.setup(); from django.conf import settings as s; "
        "print(s.MAILERS['default']['BACKEND'])"
    )
    for debug, expected in (("true", "config.mail.ReadableConsoleBackend"), ("false", "smtp")):
        environment = {
            **os.environ,
            "DJANGO_DEBUG": debug,
            "DJANGO_SETTINGS_MODULE": "config.settings",
        }
        out = subprocess.run(
            [sys.executable, "-c", code],
            env=environment,
            capture_output=True,
            text=True,
            check=True,
        ).stdout
        assert expected in out
