"""A console email backend for local work that a person can read.

Django's console backend prints the raw MIME message. With Cyrillic in the
body Django encodes it as base64, so links and text are unreadable. This one
prints sender, recipients, subject and the plain body. Used only with DEBUG on;
real email goes through SMTP and is not affected.
"""

from __future__ import annotations

from django.core.mail import EmailMessage
from django.core.mail.backends.console import EmailBackend


class ReadableConsoleBackend(EmailBackend):
    def write_message(self, message: EmailMessage) -> None:
        self.stream.write(
            f"From: {message.from_email}\n"
            f"To: {', '.join(message.to)}\n"
            f"Subject: {message.subject}\n\n"
            f"{message.body}\n"
        )
        self.stream.write("-" * 79 + "\n")
