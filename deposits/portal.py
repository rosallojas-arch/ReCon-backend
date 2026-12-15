from datetime import timedelta
from hashlib import sha256
import re

from django.db import transaction
from django.db.models import F
from django.utils import timezone
from rest_framework import serializers
from rest_framework.decorators import api_view, authentication_classes, permission_classes
from rest_framework.permissions import AllowAny
from rest_framework.response import Response

from bins.models import Bin
from .models import GuestReservation
from .serializers import DepositSerializer

RESERVATION_DURATION = timedelta(seconds=90)


class ReservationRequest(serializers.Serializer):
    bin_code = serializers.CharField(max_length=50)


def reservation_data(reservation, now):
    if reservation is None:
        return {"state": "idle"}
    if reservation.deposit_id:
        return {
            "state": "completed",
            "deposit": DepositSerializer(reservation.deposit).data,
        }
    return {
        "state": "waiting" if reservation.expires_at > now else "expired",
        "expires_at": reservation.expires_at.isoformat(),
    }


@api_view(["GET", "POST"])
@authentication_classes([])
@permission_classes([AllowAny])
def guest_reservation(request):
    guest = request.headers.get("X-RECon-Guest", "")
    if not re.fullmatch(r"[a-f0-9]{32}", guest):
        return Response({"error": "A valid guest session is required."}, status=400)
    guest_digest = sha256(guest.encode("ascii")).hexdigest()

    if request.method == "GET":
        reservation = (
            GuestReservation.objects.filter(guest_digest=guest_digest)
            .select_related("deposit")
            .order_by("-id")
            .first()
        )
        return Response(reservation_data(reservation, timezone.now()))

    payload = ReservationRequest(data=request.data)
    if not payload.is_valid():
        return Response({"error": "A valid bin code is required."}, status=400)
    bin_code = payload.validated_data["bin_code"]

    with transaction.atomic():
        # Serialize reservation and device writes on this bin, including on SQLite.
        if not Bin.objects.filter(bin_code=bin_code).update(status=F("status")):
            return Response({"error": "This kiosk bin code is not configured in Django."}, status=400)
        bin_obj = Bin.objects.get(bin_code=bin_code)
        if bin_obj.status != Bin.BinStatus.READY:
            return Response({"error": "This bin is full. Please try another kiosk."}, status=409)

        now = timezone.now()
        attempts = GuestReservation.objects.filter(bin=bin_obj, active=True)
        attempts.filter(expires_at__lte=now).update(active=False)
        active = attempts.first()
        if active is not None:
            if active.guest_digest == guest_digest:
                return Response(reservation_data(active, now))
            return Response({"error": "The tray is busy. Try again shortly."}, status=409)

        reservation = GuestReservation.objects.create(
            bin=bin_obj,
            guest_digest=guest_digest,
            started_at=now,
            expires_at=now + RESERVATION_DURATION,
        )
        return Response(reservation_data(reservation, now), status=201)
