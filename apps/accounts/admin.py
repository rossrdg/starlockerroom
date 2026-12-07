"""Parents and consents in the admin.

Consent records are evidence: read-only, no adding, no deleting here (they go
when the account goes). The same for what is left of them after a deletion
(ConsentProof): read-only, with nothing in it that names a person; `cleanup`
removes it after CONSENT_PROOF_MAX_AGE. Attempt records are not in the admin at all - they are
hashes that mean nothing to a person and live for a day. Children are shown
under their parent, read-only and without the link or the code hash: staff
have no reason to get in as a child.
"""

from __future__ import annotations

from typing import Any

from django import forms
from django.contrib import admin
from django.contrib.auth.admin import UserAdmin as BaseUserAdmin
from django.contrib.auth.forms import AdminUserCreationForm, UserChangeForm

from apps.accounts.models import Child, ConsentProof, ConsentRecord, User


class UserCreationForm(AdminUserCreationForm):
    class Meta:
        model = User
        fields = ("email",)


class UserEditForm(UserChangeForm):
    class Meta:
        model = User
        fields = "__all__"
        field_classes: dict[str, type[forms.Field]] = {}


class ConsentInline(admin.TabularInline):
    model = ConsentRecord
    extra = 0
    can_delete = False
    fields = ("kind", "consent_version", "policy_version", "email", "accepted_at")
    readonly_fields = fields

    def has_add_permission(self, request: Any, obj: Any = None) -> bool:
        return False


class ChildInline(admin.TabularInline):
    model = Child
    extra = 0
    can_delete = False
    fields = ("nickname", "created_at", "last_seen_on")
    readonly_fields = fields

    def has_add_permission(self, request: Any, obj: Any = None) -> bool:
        return False


@admin.register(User)
class UserAdmin(BaseUserAdmin):
    form = UserEditForm
    add_form = UserCreationForm
    ordering = ("email",)
    list_display = ("email", "is_verified", "is_active", "is_staff", "date_joined", "last_login")
    list_filter = ("is_active", "is_staff", "is_superuser")
    search_fields = ("email",)
    readonly_fields = (
        "date_joined",
        "last_login",
        "email_verified_at",
        "last_seen_on",
        "inactivity_warned_on",
    )
    inlines = (ChildInline, ConsentInline)
    fieldsets = (
        (None, {"fields": ("email", "password")}),
        (
            "Състояние",
            {
                "fields": (
                    "is_active",
                    "email_verified_at",
                    "date_joined",
                    "last_login",
                    "last_seen_on",
                    "inactivity_warned_on",
                )
            },
        ),
        ("Права", {"fields": ("is_staff", "is_superuser", "groups", "user_permissions")}),
    )
    add_fieldsets = (
        (
            None,
            {
                "classes": ("wide",),
                "fields": ("email", "usable_password", "password1", "password2"),
            },
        ),
    )

    @admin.display(boolean=True, description="потвърден")
    def is_verified(self, obj: User) -> bool:
        return obj.is_verified


@admin.register(ConsentRecord)
class ConsentRecordAdmin(admin.ModelAdmin):
    list_display = ("email", "kind", "consent_version", "policy_version", "accepted_at")
    list_filter = ("kind", "consent_version", "policy_version")
    search_fields = ("email",)

    def has_add_permission(self, request: Any) -> bool:
        return False

    def has_change_permission(self, request: Any, obj: Any = None) -> bool:
        return False

    def has_delete_permission(self, request: Any, obj: Any = None) -> bool:
        return False


@admin.register(ConsentProof)
class ConsentProofAdmin(admin.ModelAdmin):
    """Found by address in `manage.py shell`: services.consent_proofs_for(email)."""

    list_display = ("kind", "consent_version", "policy_version", "account_deleted_at", "reason")
    list_filter = ("kind", "reason")

    def has_add_permission(self, request: Any) -> bool:
        return False

    def has_change_permission(self, request: Any, obj: Any = None) -> bool:
        return False

    def has_delete_permission(self, request: Any, obj: Any = None) -> bool:
        return False
