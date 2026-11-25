from django.conf import settings
from django.contrib.auth.hashers import check_password
from django.db import models


class Profile(models.Model):
    user = models.OneToOneField(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name="profile")
    phone = models.CharField(max_length=20, blank=True)
    is_email_verified = models.BooleanField(default=True)

    def __str__(self):
        return f"Profile of {self.user.get_username()}"


class PasswordHistory(models.Model):
    user = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name="password_history")
    password_hash = models.CharField(max_length=255)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["-created_at"]


class EmailOTP(models.Model):
    class Purpose(models.TextChoices):
        VERIFY = "verify", "Email verification"
        RESET = "reset", "Password reset"

    user = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name="otps")
    purpose = models.CharField(max_length=10, choices=Purpose.choices)
    code_hash = models.CharField(max_length=64)
    created_at = models.DateTimeField(auto_now_add=True)
    expires_at = models.DateTimeField()
    attempts = models.PositiveSmallIntegerField(default=0)
    is_used = models.BooleanField(default=False)

    class Meta:
        ordering = ["-created_at"]
        indexes = [models.Index(fields=["user", "purpose", "-created_at"])]

    def __str__(self):
        return f"{self.user.get_username()} / {self.purpose} / {self.created_at:%Y-%m-%d %H:%M}"


def email_is_verified(user):
    profile = Profile.objects.filter(user=user).first()
    return profile is None or profile.is_email_verified


def mark_email_verified(user):
    profile, _ = Profile.objects.get_or_create(user=user)
    profile.is_email_verified = True
    profile.save(update_fields=["is_email_verified"])


def is_previous_password(user, raw_password):
    if user is None:
        return False
    if check_password(raw_password, user.password):
        return True
    return any(check_password(raw_password, entry.password_hash) for entry in user.password_history.all()[:10])
