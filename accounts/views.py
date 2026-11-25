from django.conf import settings
from django.contrib import messages
from django.contrib.auth import login, logout
from django.contrib.auth.decorators import login_required
from django.contrib.auth.models import User
from django.shortcuts import redirect, render
from django.urls import reverse
from django.utils.http import url_has_allowed_host_and_scheme
from django.views.decorators.http import require_POST

from transport.permissions import is_admin_user

from .forms import ForgotPasswordForm, LoginForm, OTPForm, ProfileUpdateForm, RegisterForm, ResetPasswordForm
from .models import EmailOTP, PasswordHistory, email_is_verified, mark_email_verified
from .otp import issue_otp, seconds_until_resend, verify_otp

VERIFY_SESSION_KEY = "verify_email"
RESET_SESSION_KEY = "reset_email"
RESET_VERIFIED_KEY = "reset_otp_verified"

PURPOSE_CONFIG = {
    EmailOTP.Purpose.VERIFY: {"session_key": VERIFY_SESSION_KEY, "page": "accounts:verify_email"},
    EmailOTP.Purpose.RESET: {"session_key": RESET_SESSION_KEY, "page": "accounts:verify_reset_otp"},
}


def _mask_email(email):
    name, _, domain = email.partition("@")
    visible = name[:2] if len(name) > 2 else name[:1]
    return f"{visible}{'*' * max(len(name) - len(visible), 3)}@{domain}"


def _find_user(email):
    return User.objects.filter(email__iexact=email).order_by("-is_active", "id").first()


def _display_name(user):
    return user.first_name or user.get_username()


def _next_url(request, user):
    target = request.POST.get("next") or request.GET.get("next") or ""
    if target and url_has_allowed_host_and_scheme(
        target, allowed_hosts={request.get_host()}, require_https=request.is_secure()
    ):
        return target
    if is_admin_user(user):
        return reverse("transport:route_list")
    return reverse("dashboard:home")


def register_view(request):
    if request.user.is_authenticated:
        return redirect("dashboard:home")
    form = RegisterForm(request.POST or None)
    if request.method == "POST" and form.is_valid():
        user = form.save()
        issue_otp(user, EmailOTP.Purpose.VERIFY)
        request.session[VERIFY_SESSION_KEY] = user.email
        messages.success(request, "Account created. We sent a verification code to your email.")
        return redirect("accounts:verify_email")
    return render(request, "accounts/register.html", {"form": form})


def verify_email_view(request):
    email = request.session.get(VERIFY_SESSION_KEY)
    user = _find_user(email) if email else None
    if user is None:
        messages.error(request, "Start by creating an account or signing in.")
        return redirect("accounts:login")
    if email_is_verified(user):
        request.session.pop(VERIFY_SESSION_KEY, None)
        return redirect("accounts:login")

    form = OTPForm(request.POST or None)
    if request.method == "POST" and form.is_valid():
        ok, error = verify_otp(user, EmailOTP.Purpose.VERIFY, form.cleaned_data["code"])
        if ok:
            mark_email_verified(user)
            request.session.pop(VERIFY_SESSION_KEY, None)
            messages.success(request, "Email verified! Please sign in to access your dashboard.")
            return redirect("accounts:login")
        form.add_error("code", error)

    context = {
        "form": form,
        "masked_email": _mask_email(user.email),
        "resend_wait": seconds_until_resend(user, EmailOTP.Purpose.VERIFY),
        "otp_minutes": settings.OTP_EXPIRY_MINUTES,
    }
    return render(request, "accounts/verify_email.html", context)


@require_POST
def resend_otp_view(request, purpose):
    config = PURPOSE_CONFIG.get(purpose)
    if config is None:
        return redirect("home")
    email = request.session.get(config["session_key"])
    if not email:
        messages.error(request, "Your session expired. Please start again.")
        return redirect("accounts:login")

    user = _find_user(email)
    if user is not None and purpose == EmailOTP.Purpose.VERIFY and email_is_verified(user):
        return redirect("accounts:login")

    if user is not None:
        wait = seconds_until_resend(user, purpose)
        if wait > 0:
            messages.error(request, f"Please wait {wait} seconds before asking for another code.")
            return redirect(config["page"])
        issue_otp(user, purpose)
    messages.success(request, "A new code has been sent to your email.")
    return redirect(config["page"])


def login_view(request):
    if request.user.is_authenticated:
        return redirect("dashboard:home")
    form = LoginForm(request.POST or None, request=request)
    if request.method == "POST" and form.is_valid():
        if form.unverified_user is not None:
            unverified = form.unverified_user
            if seconds_until_resend(unverified, EmailOTP.Purpose.VERIFY) == 0:
                issue_otp(unverified, EmailOTP.Purpose.VERIFY)
            request.session[VERIFY_SESSION_KEY] = unverified.email
            messages.error(request, "Email not verified. Please enter the code sent to your email.")
            return redirect("accounts:verify_email")

        user = form.user
        login(request, user)
        messages.success(request, f"Welcome back, {_display_name(user)}.")
        return redirect(_next_url(request, user))
    return render(request, "accounts/login.html", {"form": form, "next": request.GET.get("next", "")})


def logout_view(request):
    if request.method == "POST":
        logout(request)
        messages.success(request, "You have been logged out.")
        return redirect("home")
    return render(request, "accounts/logout_confirm.html")



def forgot_password_view(request):
    if request.user.is_authenticated:
        return redirect("dashboard:home")
    form = ForgotPasswordForm(request.POST or None)
    if request.method == "POST" and form.is_valid():
        email = form.cleaned_data["email"]
        user = _find_user(email)
        if user is not None and user.is_active and seconds_until_resend(user, EmailOTP.Purpose.RESET) == 0:
            issue_otp(user, EmailOTP.Purpose.RESET)
        request.session[RESET_SESSION_KEY] = email
        request.session[RESET_VERIFIED_KEY] = False
        messages.success(request, "If an account exists for that email, a reset code is on its way.")
        return redirect("accounts:verify_reset_otp")
    return render(request, "accounts/forgot_password.html", {"form": form})


def verify_reset_otp_view(request):
    email = request.session.get(RESET_SESSION_KEY)
    if not email:
        messages.error(request, "Enter your email first to get a reset code.")
        return redirect("accounts:forgot_password")

    user = _find_user(email)
    if user is not None and not user.is_active:
        user = None

    form = OTPForm(request.POST or None)
    if request.method == "POST" and form.is_valid():
        if user is None:
            form.add_error("code", "Invalid or expired code. Request a new one.")
        else:
            ok, error = verify_otp(user, EmailOTP.Purpose.RESET, form.cleaned_data["code"])
            if ok:
                request.session[RESET_VERIFIED_KEY] = True
                messages.success(request, "Code verified. Enter your new password.")
                return redirect("accounts:reset_password")
            form.add_error("code", error)

    context = {
        "form": form,
        "masked_email": _mask_email(email),
        "resend_wait": seconds_until_resend(user, EmailOTP.Purpose.RESET) if user else settings.OTP_RESEND_SECONDS,
        "otp_minutes": settings.OTP_EXPIRY_MINUTES,
    }
    return render(request, "accounts/verify_reset_otp.html", context)


def reset_password_view(request):
    email = request.session.get(RESET_SESSION_KEY)
    is_verified = request.session.get(RESET_VERIFIED_KEY, False)
    if not email or not is_verified:
        messages.error(request, "Verify your reset code before setting a new password.")
        return redirect("accounts:forgot_password")

    user = _find_user(email)
    if user is None or not user.is_active:
        messages.error(request, "Session invalid. Please start again.")
        return redirect("accounts:forgot_password")

    form = ResetPasswordForm(request.POST or None, user=user)
    if request.method == "POST" and form.is_valid():
        new_password = form.cleaned_data["password1"]
        user.set_password(new_password)
        user.save(update_fields=["password"])
        PasswordHistory.objects.create(user=user, password_hash=user.password)
        mark_email_verified(user)
        EmailOTP.objects.filter(user=user, is_used=False).update(is_used=True)
        request.session.pop(RESET_SESSION_KEY, None)
        request.session.pop(RESET_VERIFIED_KEY, None)
        messages.success(request, "Password updated! Sign in with your new password.")
        return redirect("accounts:login")

    return render(request, "accounts/reset_password.html", {"form": form, "masked_email": _mask_email(email)})


@login_required
def profile_view(request):
    form = ProfileUpdateForm(request.POST or None, user=request.user)
    if request.method == "POST" and form.is_valid():
        form.save()
        messages.success(request, "Your profile has been updated.")
        return redirect("accounts:profile")
    return render(request, "accounts/profile.html", {"form": form})
