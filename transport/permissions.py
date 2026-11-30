from functools import wraps

from django.contrib.auth import logout
from django.contrib.auth.views import redirect_to_login
from django.shortcuts import redirect, render
from django.urls import reverse

from accounts.models import email_is_verified

LOGIN_URL = "/accounts/login/"
VERIFY_SESSION_KEY = "verify_email"


def is_admin_user(user):
    if not user.is_authenticated:
        return False
    return user.is_superuser or user.is_staff or getattr(user, "role", "") == "admin"


def admin_required(view_func):
    @wraps(view_func)
    def wrapper(request, *args, **kwargs):
        if not request.user.is_authenticated:
            return redirect_to_login(request.get_full_path(), login_url=LOGIN_URL)
        if not is_admin_user(request.user):
            return render(request, "transport/forbidden.html", status=403)
        if not email_is_verified(request.user):
            email = request.user.email
            logout(request)
            request.session[VERIFY_SESSION_KEY] = email
            return redirect(reverse("accounts:verify_email"))
        return view_func(request, *args, **kwargs)

    return wrapper
