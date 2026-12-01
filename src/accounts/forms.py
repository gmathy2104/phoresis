"""Forms for the accounts app."""

from django import forms
from django.contrib.auth.forms import AuthenticationForm, SetPasswordForm
from django.contrib.auth.models import Group
from django.contrib.auth.password_validation import validate_password
from django.db import transaction

from .models import User
from .permissions import ALL_GROUPS


class PhoresisLoginForm(AuthenticationForm):
    """Phase 1: vanilla AuthenticationForm. Tailwind styling lands in Phase 3."""


# ───────────────────────── accounts, managed by a superuser (accounts/users.py) ─────────────────────────

_INPUT = (
    "w-full rounded-md border border-border bg-surface px-3 py-2 text-sm "
    "focus:border-accent-500 focus:outline-none focus:ring-2 focus:ring-accent-500/20"
)
_CHECKBOX = "h-4 w-4 rounded border-border"
_PASSWORD_RULES = "At least 12 characters, not a common password, not only digits, not close to the name or email."

# Lowest first: a role includes the ones before it (accounts.permissions).
ROLE_CHOICES = [("", "No role"), *((name, name) for name in ALL_GROUPS)]


class _AccountForm(forms.ModelForm):
    """What a superuser decides about an account: who it is, what it may do, whether it may sign in."""

    role = forms.ChoiceField(
        choices=ROLE_CHOICES,
        required=False,
        help_text="Reviewer includes Lab User; Admin includes both.",
    )
    is_superuser = forms.BooleanField(
        label="Superuser",
        required=False,
        help_text="Every right, including these account pages and the Django admin.",
    )

    class Meta:
        model = User
        fields = ["username", "email", "first_name", "last_name", "is_active"]
        labels = {"is_active": "May sign in"}
        help_texts = {
            "username": "Letters, digits and @ . + - _ only. Sign-in accepts it or the email.",
            "is_active": "Untick instead of deleting: the account's gels and analyses stay.",
        }

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields["email"].required = True  # sign-in accepts it, and it must name one account
        for field in self.fields.values():
            checkbox = isinstance(field.widget, forms.CheckboxInput)
            field.widget.attrs["class"] = _CHECKBOX if checkbox else _INPUT
        if self.instance.pk:
            self.fields["is_superuser"].initial = self.instance.is_superuser
            held = set(self.instance.groups.values_list("name", flat=True))
            self.fields["role"].initial = next((name for name in reversed(ALL_GROUPS) if name in held), "")
        else:
            self.fields["role"].initial = ALL_GROUPS[0]

    def clean_email(self) -> str:
        email = self.cleaned_data["email"].strip()
        if User.objects.filter(email__iexact=email).exclude(pk=self.instance.pk).exists():
            raise forms.ValidationError("Another account already has this email.")
        return email

    def save(self, commit: bool = True) -> User:
        if not commit:
            raise ValueError("an account is saved with its role, in one go")
        user = super().save(commit=False)
        superuser = self.cleaned_data["is_superuser"]
        if superuser != user.is_superuser:
            # The Django admin opens to staff: staff follows the superuser box, and only when that
            # box moves, so a staff member who is not a superuser stays one.
            user.is_superuser = user.is_staff = superuser
        with transaction.atomic():
            user.save()
            role = self.cleaned_data["role"]
            user.groups.remove(*Group.objects.filter(name__in=ALL_GROUPS).exclude(name=role))
            if role:
                user.groups.add(Group.objects.get_or_create(name=role)[0])
        return user


class AccountCreateForm(_AccountForm):
    """A new account, with its first password (checked by AUTH_PASSWORD_VALIDATORS)."""

    password1 = forms.CharField(
        label="Password",
        strip=False,
        widget=forms.PasswordInput(attrs={"autocomplete": "new-password"}),
        help_text=_PASSWORD_RULES,
    )
    password2 = forms.CharField(
        label="Password, again",
        strip=False,
        widget=forms.PasswordInput(attrs={"autocomplete": "new-password"}),
    )

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        for name in ("password1", "password2"):
            self.fields[name].widget.attrs["class"] = _INPUT

    def _post_clean(self) -> None:
        super()._post_clean()  # fills self.instance, which the similarity rule compares the password to
        password = self.cleaned_data.get("password1")
        if password and password != self.cleaned_data.get("password2"):
            self.add_error("password2", "The two passwords are not the same.")
        elif password:
            try:
                validate_password(password, self.instance)
            except forms.ValidationError as error:
                self.add_error("password1", error)

    def save(self, commit: bool = True) -> User:
        self.instance.set_password(self.cleaned_data["password1"])
        return super().save(commit)


class AccountEditForm(_AccountForm):
    """An existing account. A superuser cannot shut themselves out: someone else has to do it, so a
    superuser who may sign in is always left."""

    def __init__(self, *args, acting_user: User, **kwargs):
        super().__init__(*args, **kwargs)
        if self.instance.pk == acting_user.pk:
            for name in ("is_active", "is_superuser"):
                self.fields[name].disabled = True
                self.fields[name].help_text = "Your own account: another superuser can change this."


class AccountPasswordForm(SetPasswordForm):
    """A new password for someone else's account. Their sessions end (Django's session hash)."""

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        for field in self.fields.values():
            field.widget.attrs["class"] = _INPUT
        self.fields["new_password1"].help_text = _PASSWORD_RULES
        self.fields["new_password2"].label = "New password, again"
        self.fields["new_password2"].help_text = ""
