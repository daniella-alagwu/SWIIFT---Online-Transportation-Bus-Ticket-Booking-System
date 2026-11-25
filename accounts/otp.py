import math
import secrets
import threading
from datetime import timedelta

from django.conf import settings
from django.core.mail import send_mail
from django.db import transaction
from django.utils import timezone
from django.utils.crypto import constant_time_compare, salted_hmac
from django.utils.html import escape

from .models import EmailOTP


def _hash_code(code, user_id, purpose):
    return salted_hmac("swiift.accounts.otp", f"{user_id}:{purpose}:{code}").hexdigest()


def _generate_code():
    length = settings.OTP_LENGTH
    return f"{secrets.randbelow(10 ** length):0{length}d}"


def seconds_until_resend(user, purpose):
    last = EmailOTP.objects.filter(user=user, purpose=purpose).order_by("-created_at").first()
    if last is None:
        return 0
    elapsed = (timezone.now() - last.created_at).total_seconds()
    return max(math.ceil(settings.OTP_RESEND_SECONDS - elapsed), 0)


def _send_code_email(user, code, purpose):
    minutes = settings.OTP_EXPIRY_MINUTES
    if purpose == EmailOTP.Purpose.RESET:
        subject = "Your SWIIFT password reset code"
        intro = "Use this code to reset your SWIIFT password."
    else:
        subject = "Verify your SWIIFT email"
        intro = "Use this code to verify your email and finish creating your SWIIFT account."
    name = user.first_name or "there"
    safe_name = escape(name)
    recipient = user.email
    from_email = settings.DEFAULT_FROM_EMAIL

    text = (
        f"Hi {name},\n\n{intro}\n\nYour code: {code}\n\n"
        f"It expires in {minutes} minutes. If you did not ask for this, you can ignore this email.\n\n"
        "SWIIFT | BASCODETECH Transportation System"
    )
    html = (
        '<div style="background:#b9e5ec;padding:32px 16px;font-family:Georgia,serif;color:#3d231e">'
        '<div style="max-width:440px;margin:0 auto;background:#ffffff;border:1px solid #3d231e;'
        'border-radius:12px;padding:28px">'
        f'<p style="margin:0 0 12px;font-size:18px">Hi {safe_name},</p>'
        f'<p style="margin:0 0 20px;font-size:15px">{intro}</p>'
        '<p style="margin:0 0 20px;text-align:center">'
        '<span style="display:inline-block;background:#ffd33d;border:1px solid #3d231e;border-radius:8px;'
        f'padding:12px 22px;font-size:30px;letter-spacing:8px">{code}</span></p>'
        f'<p style="margin:0 0 8px;font-size:13px">It expires in {minutes} minutes.</p>'
        '<p style="margin:0;font-size:13px">If you did not ask for this, you can ignore this email.</p>'
        '</div></div>'
    )

    def _deliver():
        try:
            send_mail(subject, text, from_email, [recipient], html_message=html)
        except Exception:
            pass

    threading.Thread(target=_deliver, daemon=True).start()


def issue_otp(user, purpose):
    code = _generate_code()
    with transaction.atomic():
        EmailOTP.objects.filter(user=user, purpose=purpose, is_used=False).update(is_used=True)
        EmailOTP.objects.create(
            user=user,
            purpose=purpose,
            code_hash=_hash_code(code, user.pk, purpose),
            expires_at=timezone.now() + timedelta(minutes=settings.OTP_EXPIRY_MINUTES),
        )
    _send_code_email(user, code, purpose)


def verify_otp(user, purpose, code):
    with transaction.atomic():
        otp = (
            EmailOTP.objects.select_for_update()
            .filter(user=user, purpose=purpose, is_used=False)
            .order_by("-created_at")
            .first()
        )
        if otp is None:
            return False, "This code is no longer valid. Request a new one."
        if otp.expires_at <= timezone.now():
            otp.is_used = True
            otp.save(update_fields=["is_used"])
            return False, "This code has expired. Request a new one."
        if otp.attempts >= settings.OTP_MAX_ATTEMPTS:
            otp.is_used = True
            otp.save(update_fields=["is_used"])
            return False, "Too many wrong attempts. Request a new code."
        if not constant_time_compare(otp.code_hash, _hash_code(code, user.pk, purpose)):
            otp.attempts += 1
            left = settings.OTP_MAX_ATTEMPTS - otp.attempts
            if left <= 0:
                otp.is_used = True
            otp.save(update_fields=["attempts", "is_used"])
            if left <= 0:
                return False, "Too many wrong attempts. Request a new code."
            return False, f"Incorrect code. {left} attempt{'s' if left != 1 else ''} left."
        otp.is_used = True
        otp.save(update_fields=["is_used"])
        return True, ""
