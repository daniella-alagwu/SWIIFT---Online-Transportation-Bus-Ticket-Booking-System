from django import forms
from django.conf import settings
from django.contrib.auth import authenticate, password_validation
from django.contrib.auth.models import User
from django.core.validators import RegexValidator

from .models import PasswordHistory, Profile, email_is_verified, is_previous_password

INPUT_CLASS = (
    "w-full rounded-lg border border-dark-cocoa/40 bg-white px-3 py-2.5 text-sm "
    "focus:border-dark-cocoa focus:outline-none focus:ring-2 focus:ring-solar-yellow"
)

OTP_INPUT_CLASS = (
    "w-full rounded-lg border border-dark-cocoa/40 bg-white px-3 py-3 text-center text-2xl "
    "tracking-[0.5em] focus:border-dark-cocoa focus:outline-none focus:ring-2 focus:ring-solar-yellow"
)

phone_validator = RegexValidator(
    r"^\+?[0-9]{10,15}$",
    "Enter a valid phone number, for example 08012345678 or +2348012345678.",
)


def _password_field(label, autocomplete, help_text=""):
    return forms.CharField(
        label=label,
        strip=False,
        help_text=help_text,
        widget=forms.PasswordInput(attrs={"class": INPUT_CLASS, "autocomplete": autocomplete}),
    )


class RegisterForm(forms.Form):
    full_name = forms.CharField(
        label="Full name",
        max_length=150,
        widget=forms.TextInput(attrs={"class": INPUT_CLASS, "placeholder": "e.g. Ada Okafor", "autocomplete": "name"}),
    )
    email = forms.EmailField(
        label="Email address",
        widget=forms.EmailInput(attrs={"class": INPUT_CLASS, "placeholder": "you@example.com", "autocomplete": "email"}),
    )
    phone = forms.CharField(
        label="Phone number",
        max_length=20,
        validators=[phone_validator],
        widget=forms.TextInput(attrs={"class": INPUT_CLASS, "placeholder": "e.g. 08012345678", "autocomplete": "tel"}),
    )
    password1 = _password_field("Password", "new-password", "At least 8 characters. Avoid common passwords and all-number passwords.")
    password2 = _password_field("Confirm password", "new-password")

    def clean_full_name(self):
        return " ".join(self.cleaned_data["full_name"].split())

    def clean_phone(self):
        return self.cleaned_data["phone"].replace(" ", "")

    def clean_email(self):
        email = self.cleaned_data["email"].strip().lower()
        if len(email) > 150:
            raise forms.ValidationError("This email address is too long.")

        existing = User.objects.filter(email__iexact=email).first()
        if existing is not None:
            if not email_is_verified(existing):
                raise forms.ValidationError("Email already registered.")
            raise forms.ValidationError("An account with this email already exists. Try signing in.")

        if User.objects.filter(username__iexact=email).exists():
            raise forms.ValidationError("Email already registered.")
        return email

    def clean(self):
        cleaned = super().clean()
        p1 = cleaned.get("password1")
        p2 = cleaned.get("password2")
        if p1 and p2 and p1 != p2:
            self.add_error("password2", "The two passwords do not match.")
        elif p1:
            first, _, last = cleaned.get("full_name", "").partition(" ")
            candidate = User(username=cleaned.get("email", ""), email=cleaned.get("email", ""), first_name=first, last_name=last)
            try:
                password_validation.validate_password(p1, candidate)
            except forms.ValidationError as error:
                self.add_error("password1", error)
        return cleaned

    def save(self):
        data = self.cleaned_data
        first, _, last = data["full_name"].partition(" ")
        user = User(username=data["email"], email=data["email"])
        user.first_name = first[:150]
        user.last_name = last[:150]
        user.set_password(data["password1"])
        user.is_active = True
        user.save()
        PasswordHistory.objects.create(user=user, password_hash=user.password)
        profile, _ = Profile.objects.get_or_create(user=user)
        profile.phone = data["phone"]
        profile.is_email_verified = False
        profile.save()
        return user


class LoginForm(forms.Form):
    email = forms.EmailField(
        label="Email address",
        widget=forms.EmailInput(attrs={"class": INPUT_CLASS, "placeholder": "you@example.com", "autocomplete": "email", "autofocus": True}),
    )
    password = _password_field("Password", "current-password")

    def __init__(self, *args, request=None, **kwargs):
        super().__init__(*args, **kwargs)
        self.request = request
        self.user = None
        self.unverified_user = None

    def clean(self):
        cleaned = super().clean()
        email = cleaned.get("email")
        password = cleaned.get("password")
        if email and password:
            for candidate in User.objects.filter(email__iexact=email.strip()).order_by("id"):
                if not email_is_verified(candidate) and candidate.check_password(password):
                    self.unverified_user = candidate
                    return cleaned
                auth_user = authenticate(self.request, username=candidate.get_username(), password=password)
                if auth_user is not None:
                    self.user = auth_user
                    break
            if self.user is None and self.unverified_user is None:
                raise forms.ValidationError("Incorrect email or password.")
        return cleaned


class OTPForm(forms.Form):
    code = forms.CharField(
        label="Verification code",
        widget=forms.TextInput(
            attrs={
                "class": OTP_INPUT_CLASS,
                "inputmode": "numeric",
                "autocomplete": "one-time-code",
                "placeholder": "000000",
                "maxlength": settings.OTP_LENGTH,
                "autofocus": True,
            }
        ),
    )

    def clean_code(self):
        code = self.cleaned_data["code"].strip().replace(" ", "")
        if not code.isdigit() or len(code) != settings.OTP_LENGTH:
            raise forms.ValidationError(f"Enter the {settings.OTP_LENGTH}-digit code from your email.")
        return code


class ForgotPasswordForm(forms.Form):
    email = forms.EmailField(
        label="Email address",
        widget=forms.EmailInput(attrs={"class": INPUT_CLASS, "placeholder": "you@example.com", "autocomplete": "email", "autofocus": True}),
    )

    def clean_email(self):
        return self.cleaned_data["email"].strip().lower()


class ResetPasswordForm(forms.Form):
    password1 = _password_field("New password", "new-password", "At least 8 characters. Avoid common passwords and all-number passwords.")
    password2 = _password_field("Confirm new password", "new-password")

    def __init__(self, *args, user=None, **kwargs):
        super().__init__(*args, **kwargs)
        self.user = user

    def clean(self):
        cleaned = super().clean()
        p1 = cleaned.get("password1")
        p2 = cleaned.get("password2")
        if p1 and p2 and p1 != p2:
            self.add_error("password2", "The two passwords do not match.")
        elif p1:
            if is_previous_password(self.user, p1):
                self.add_error("password1", "You cannot reuse a previous password. Choose a new password.")
            else:
                try:
                    password_validation.validate_password(p1, self.user)
                except forms.ValidationError as error:
                    self.add_error("password1", error)
        return cleaned


class ProfileUpdateForm(forms.Form):
    full_name = forms.CharField(
        label="Full name",
        max_length=150,
        widget=forms.TextInput(attrs={"class": INPUT_CLASS, "autocomplete": "name"}),
    )
    phone = forms.CharField(
        label="Phone number",
        max_length=20,
        validators=[phone_validator],
        widget=forms.TextInput(attrs={"class": INPUT_CLASS, "autocomplete": "tel"}),
    )

    def __init__(self, *args, user=None, **kwargs):
        super().__init__(*args, **kwargs)
        self.user = user
        if user and not self.is_bound:
            profile = Profile.objects.filter(user=user).first()
            full_name = f"{user.first_name} {user.last_name}".strip() or user.get_username()
            self.initial = {
                "full_name": full_name,
                "phone": profile.phone if profile else "",
            }

    def clean_full_name(self):
        return " ".join(self.cleaned_data["full_name"].split())

    def clean_phone(self):
        return self.cleaned_data["phone"].replace(" ", "")

    def save(self):
        first, _, last = self.cleaned_data["full_name"].partition(" ")
        self.user.first_name = first[:150]
        self.user.last_name = last[:150]
        self.user.save(update_fields=["first_name", "last_name"])
        profile, _ = Profile.objects.get_or_create(user=self.user)
        profile.phone = self.cleaned_data["phone"]
        profile.save(update_fields=["phone"])
        return self.user
