

from django.conf import settings
from django.contrib import messages
from django.contrib.auth import get_user_model
from django.core.mail import send_mail
from django.shortcuts import redirect, render

from .permissions import admin_required


User = get_user_model()


@admin_required
def email_passengers(request):
    passengers = User.objects.filter(
        is_active=True,
        is_staff=False,
        is_superuser=False,
    ).exclude(
        email__isnull=True,
    ).exclude(
        email="",
    ).order_by("first_name", "username")

    if request.method == "POST":
        recipient_ids = request.POST.getlist("recipients")
        subject = request.POST.get("subject", "").strip()
        message = request.POST.get("message", "").strip()

        if not recipient_ids:
            messages.error(
                request,
                "Select at least one passenger."
            )

        elif not subject or not message:
            messages.error(
                request,
                "Subject and message are required."
            )

        else:
            selected_passengers = passengers.filter(
                pk__in=recipient_ids
            )

            sent_count = 0
            failed_count = 0

            for passenger in selected_passengers:
                try:
                    result = send_mail(
                        subject,
                        message,
                        settings.DEFAULT_FROM_EMAIL,
                        [passenger.email],
                        fail_silently=False,
                    )

                    if result == 1:
                        sent_count += 1
                    else:
                        failed_count += 1

                except Exception as e:
                    print(
                        f"EMAIL ERROR for {passenger.email}: {e}"
                    )
                    failed_count += 1

            if sent_count:
                messages.success(
                    request,
                    f"Email successfully sent to {sent_count} passenger(s).",
                )

            if failed_count:
                messages.warning(
                    request,
                    f"Email could not be sent to {failed_count} passenger(s).",
                )

            if sent_count:
                return redirect("transport:email_passengers")

            if not failed_count:
                messages.error(
                    request,
                    "No eligible passengers were found."
                )

    return render(
        request,
        "transport/email_passengers.html",
        {"passengers": passengers},
    )
