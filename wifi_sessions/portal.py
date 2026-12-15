from datetime import timedelta
from hashlib import sha256
from ipaddress import IPv4Address, IPv4Network
import re

from django.db import transaction
from django.db.models import F, Q
from django.utils import timezone
from rest_framework import serializers
from rest_framework.decorators import api_view, permission_classes
from rest_framework.response import Response

from deposits.views import CanSubmitDeviceDeposit
from system_settings.models import SystemSetting
from .models import WiFiSession

HOTSPOT = IPv4Network("10.42.0.0/24")
MAC_PATTERN = r"(?:[a-f0-9]{2}:){5}[a-f0-9]{2}"


class ActionRequest(serializers.Serializer):
    session_id = serializers.IntegerField(min_value=1)
    action = serializers.ChoiceField(choices=("start", "pause", "end"))
    ip = serializers.IPAddressField(protocol="IPv4")
    mac = serializers.RegexField(MAC_PATTERN + r"\Z")


def expiry_period(settings):
    return timedelta(hours=settings.session_expiry_hours if settings else 24)


def remaining(session, now, lifetime):
    seconds = session.time_remaining_sec
    if session.status in {WiFiSession.SessionStatus.COMPLETED, WiFiSession.SessionStatus.EXPIRED}:
        return 0
    if session.status == WiFiSession.SessionStatus.ACTIVE:
        if session.session_start:
            deadline = session.session_start + timedelta(minutes=session.minutes_allocated)
            seconds = max(0, int((deadline - now).total_seconds()))
        seconds = min(seconds, max(0, int((session.created_at + lifetime - now).total_seconds())))
    if session.created_at + lifetime <= now:
        return 0
    return seconds


def session_data(session, now, lifetime):
    seconds = remaining(session, now, lifetime)
    state = session.status
    if not seconds and state in {WiFiSession.SessionStatus.ACTIVE, WiFiSession.SessionStatus.PAUSED}:
        state = WiFiSession.SessionStatus.EXPIRED
    return {
        "id": session.pk,
        "status": state,
        "minutes_allocated": session.minutes_allocated,
        "remaining_seconds": seconds,
        "started": session.session_start is not None,
    }


@api_view(["GET", "POST"])
@permission_classes([CanSubmitDeviceDeposit])
def guest_sessions(request):
    guest = request.headers.get("X-RECon-Guest", "")
    if not re.fullmatch(r"[a-f0-9]{32}", guest):
        return Response({"error": "A valid guest session is required."}, status=400)
    digest = sha256(guest.encode("ascii")).hexdigest()
    sessions = WiFiSession.objects.filter(deposit__guestreservation__guest_digest=digest)
    if request.method == "GET":
        settings = SystemSetting.objects.order_by("id").first()
        now, lifetime = timezone.now(), expiry_period(settings)
        rate = settings.minutes_per_gram if settings else None
        return Response({
            "sessions": [session_data(s, now, lifetime) for s in sessions.order_by("-pk")],
            "reward_policy": {
                "minutes_per_gram": str(rate) if rate is not None else None,
                "minimum_deposit_grams": str(settings.minimum_deposit_grams),
            } if settings else None,
        })

    payload = ActionRequest(data=request.data)
    if not payload.is_valid():
        return Response({"error": "A valid session, action, and hotspot device are required."}, status=400)
    data = payload.validated_data
    ip = IPv4Address(data["ip"])
    if ip not in HOTSPOT or ip in {HOTSPOT.network_address, HOTSPOT.broadcast_address, IPv4Address("10.42.0.1")}:
        return Response({"error": "Join the RECon hotspot to use earned Wi-Fi."}, status=400)

    with transaction.atomic():
        # Make the first SQLite operation a write so two session actions serialize.
        if not sessions.filter(pk=data["session_id"]).update(status=F("status")):
            return Response({"error": "This guest session was not found."}, status=404)
        session = sessions.get(pk=data["session_id"])
        now = timezone.now()
        lifetime = expiry_period(SystemSetting.objects.order_by("id").first())
        seconds = remaining(session, now, lifetime)
        if not seconds:
            return Response({"error": "This Wi-Fi session has expired or ended."}, status=410)

        active = WiFiSession.SessionStatus.ACTIVE
        paused = WiFiSession.SessionStatus.PAUSED
        if session.gateway_ip and session.mac_address != data["mac"]:
            return Response({"error": "This credit is tied to the phone that first used it."}, status=409)

        if data["action"] == "start":
            peers = WiFiSession.objects.select_for_update().filter(status=active).filter(
                Q(gateway_ip=str(ip)) | Q(mac_address=data["mac"])
            ).exclude(pk=session.pk)
            if any(remaining(peer, now, lifetime) for peer in peers):
                return Response({"error": "Pause or end your other active session first."}, status=409)
            if session.status == paused:
                used_seconds = max(0, session.minutes_allocated * 60 - session.time_remaining_sec)
                session.session_start = now - timedelta(seconds=used_seconds)
            session.status = active
            session.paused_at = None
            session.session_end = None
            session.gateway_ip = str(ip)
            session.mac_address = data["mac"]
        elif data["action"] == "pause":
            session.status = paused
            session.time_remaining_sec = seconds
            session.paused_at = now
        else:
            session.status = WiFiSession.SessionStatus.COMPLETED
            session.time_remaining_sec = 0
            session.session_end = now
        session.save()
        return Response({"session": session_data(session, now, lifetime)})


@api_view(["GET"])
@permission_classes([CanSubmitDeviceDeposit])
def gateway_leases(request):
    now = timezone.now()
    lifetime = expiry_period(SystemSetting.objects.order_by("id").first())
    leases = []
    active_sessions = WiFiSession.objects.filter(
        status=WiFiSession.SessionStatus.ACTIVE,
        gateway_ip__isnull=False,
        created_at__gt=now - lifetime,
    )
    for session in active_sessions:
        seconds = remaining(session, now, lifetime)
        if seconds > 1:
            # Short kernel leases expire automatically if polling stops.
            leases.append({
                "ip": session.gateway_ip,
                "mac": session.mac_address,
                "seconds": min(seconds - 1, 6),
            })
    return Response({"leases": leases})
