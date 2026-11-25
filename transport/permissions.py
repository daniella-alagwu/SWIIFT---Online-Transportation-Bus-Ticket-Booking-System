from functools import wraps

from django.contrib.auth.views import redirect_to_login
from django.shortcuts import render

LOGIN_URL = "/accounts/login/"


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
        return view_func(request, *args, **kwargs)

    return wrapper