"""Forms of the parent account. Texts are Bulgarian and marked for translation."""

from __future__ import annotations

from typing import Any

from django import forms
from django.contrib.auth.password_validation import validate_password
from django.core.exceptions import ValidationError
from django.utils.translation import gettext_lazy as _

from apps.accounts.legal import LegalTexts
from apps.accounts.models import User, normalize_email

PASSWORD_HINT = _(
    "Поне 15 знака. Най-лесно е фраза от няколко думи с интервали, "
    "например „зелена топка на прозореца“."
)
CONSENT_REQUIRED = _("Без тази отметка не можем да създадем акаунт.")


def _email_field() -> forms.EmailField:
    return forms.EmailField(
        label=_("Имейл"),
        max_length=254,
        widget=forms.EmailInput(attrs={"autocomplete": "email", "autofocus": True}),
    )


def _password_field(label: Any, autocomplete: str, help_text: Any = "") -> forms.CharField:
    return forms.CharField(
        label=label,
        strip=False,
        help_text=help_text,
        widget=forms.PasswordInput(attrs={"autocomplete": autocomplete}),
    )


class RegistrationForm(forms.Form):
    email = _email_field()
    password1 = _password_field(_("Парола"), "new-password", PASSWORD_HINT)
    password2 = _password_field(_("Паролата още веднъж"), "new-password")
    age_confirmed = forms.BooleanField(error_messages={"required": CONSENT_REQUIRED})
    consent = forms.BooleanField(error_messages={"required": CONSENT_REQUIRED})

    def __init__(self, *args: Any, texts: LegalTexts, **kwargs: Any) -> None:
        super().__init__(*args, **kwargs)
        self.fields["age_confirmed"].label = texts.consent.age_label
        self.fields["consent"].label = texts.consent.processing_label

    def clean_email(self) -> str:
        return normalize_email(self.cleaned_data["email"])

    def clean(self) -> dict[str, Any]:
        cleaned = super().clean()
        password1 = cleaned.get("password1")
        password2 = cleaned.get("password2")
        if password1 and password2 and password1 != password2:
            self.add_error("password2", _("Двете пароли не съвпадат."))
        elif password1:
            try:
                validate_password(password1, user=User(email=cleaned.get("email", "")))
            except ValidationError as error:
                self.add_error("password1", error)
        return cleaned


class LoginForm(forms.Form):
    email = _email_field()
    password = _password_field(_("Парола"), "current-password")


class ForgotPasswordForm(forms.Form):
    email = _email_field()


class ConfirmPasswordForm(forms.Form):
    """The parent's password again, before a sensitive action on a child."""

    password = _password_field(_("Парола"), "current-password")


class ChildCodeForm(forms.Form):
    """The 6-digit code. The browser must not remember it (autocomplete off)."""

    code = forms.CharField(
        label=_("Кодът от родителя ти"),
        max_length=16,
        strip=True,
        widget=forms.TextInput(
            attrs={
                "inputmode": "numeric",
                "autocomplete": "off",
                "autocapitalize": "off",
                "spellcheck": "false",
                "autofocus": True,
            }
        ),
    )


class AccountDeleteForm(forms.Form):
    """The last step before the account is gone. The password was asked just before."""

    understood = forms.BooleanField(
        label=_("Разбирам, че това е окончателно и не може да се върне."),
        error_messages={"required": _("Отметнете, че разбирате - иначе нищо не се трие.")},
    )
