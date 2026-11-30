
from django.contrib import messages
from django.contrib.admin.views.decorators import staff_member_required
from django.shortcuts import get_object_or_404, redirect
from django.utils import timezone
from django.views.decorators.http import require_POST

from bookings.models import Booking


@staff_member_required
@require_POST
def process_refund(request, pk):
    booking = get_object_or_404(Booking, pk=pk)

    action = request.POST.get("action")
    admin_note = request.POST.get("admin_note", "").strip()

    if booking.refund_status not in [
        Booking.RefundStatus.REQUESTED,
        Booking.RefundStatus.APPROVED,
    ]:
        messages.error(request, "No pending refund request exists for this booking.")
        return redirect("transport:booking_list")

    if action == "approve":
        booking.refund_status = Booking.RefundStatus.APPROVED
        booking.refund_admin_note = admin_note
        booking.save(update_fields=[
            "refund_status",
            "refund_admin_note",
        ])
        messages.success(request, "Refund request approved.")

    elif action == "reject":
        booking.refund_status = Booking.RefundStatus.REJECTED
        booking.refund_admin_note = admin_note
        booking.refund_processed_at = timezone.now()
        booking.save(update_fields=[
            "refund_status",
            "refund_admin_note",
            "refund_processed_at",
        ])
        messages.success(request, "Refund request rejected.")

    elif action == "mark_refunded":
        booking.refund_status = Booking.RefundStatus.REFUNDED
        booking.refund_admin_note = admin_note
        booking.refund_processed_at = timezone.now()
        booking.save(update_fields=[
            "refund_status",
            "refund_admin_note",
            "refund_processed_at",
        ])
        messages.success(request, "Refund marked as manually processed.")

    else:
        messages.error(request, "Invalid refund action.")

    return redirect("transport:booking_list")
