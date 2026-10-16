
from datetime import timedelta

from django.db import transaction
from django.utils import timezone

from rest_framework import status, viewsets
from rest_framework.decorators import action
from rest_framework.response import Response

from .models import WiFiSession
from .serializers import WiFiSessionSerializer


class WiFiSessionViewSet(viewsets.ModelViewSet):
    queryset = WiFiSession.objects.all().order_by("-created_at")
    serializer_class = WiFiSessionSerializer

    def get_queryset(self):
        sessions = WiFiSession.objects.all().order_by("-created_at")

        # Refresh only active sessions.
        for session in sessions:
            if session.status == WiFiSession.SessionStatus.ACTIVE:
                session.refresh_timer()

        return WiFiSession.objects.all().order_by("-created_at")

    @action(detail=True, methods=["post"])
    @transaction.atomic
    def connect(self, request, pk=None):
        session = WiFiSession.objects.select_for_update().get(pk=pk)

        if session.status == WiFiSession.SessionStatus.ACTIVE:
            session.refresh_timer()
            session.refresh_from_db()
            return Response(WiFiSessionSerializer(session).data)

        if session.status in (
            WiFiSession.SessionStatus.EXPIRED,
            WiFiSession.SessionStatus.COMPLETED,
        ):
            return Response(
                {"error": "This WiFi session has ended. Please create a new session."},
                status=status.HTTP_400_BAD_REQUEST,
            )

        if session.time_remaining_sec <= 0:
            session.status = WiFiSession.SessionStatus.EXPIRED
            session.session_end = timezone.now()
            session.time_remaining_sec = 0
            session.save(
                update_fields=[
                    "status",
                    "session_end",
                    "time_remaining_sec",
                    "updated_at",
                ]
            )
            return Response(
                {"error": "This WiFi session has no remaining time."},
                status=status.HTTP_400_BAD_REQUEST,
            )

        now = timezone.now()

        # On first connect, start the timer now.
        # On reconnect from PAUSED, preserve the time already used.
        if session.session_start is None:
            session.session_start = now
        else:
            elapsed_before_pause = (
                session.minutes_allocated * 60
                - session.time_remaining_sec
            )
            session.session_start = now - timedelta(
                seconds=max(0, elapsed_before_pause)
            )

        session.status = WiFiSession.SessionStatus.ACTIVE
        session.paused_at = None
        session.session_end = None
        session.save(
            update_fields=[
                "status",
                "session_start",
                "paused_at",
                "session_end",
                "updated_at",
            ]
        )

        return Response(WiFiSessionSerializer(session).data)

    @action(detail=True, methods=["post"])
    @transaction.atomic
    def pause(self, request, pk=None):
        session = WiFiSession.objects.select_for_update().get(pk=pk)

        if session.status != WiFiSession.SessionStatus.ACTIVE:
            return Response(
                {"error": "Only active sessions can be paused."},
                status=status.HTTP_400_BAD_REQUEST,
            )

        session.refresh_timer()
        session.refresh_from_db()

        # The timer may have expired during the refresh.
        if session.status != WiFiSession.SessionStatus.ACTIVE:
            return Response(WiFiSessionSerializer(session).data)

        session.status = WiFiSession.SessionStatus.PAUSED
        session.paused_at = timezone.now()
        session.save(
            update_fields=["status", "paused_at", "updated_at"]
        )

        return Response(WiFiSessionSerializer(session).data)

    @action(detail=True, methods=["post"])
    @transaction.atomic
    def resume(self, request, pk=None):
        session = WiFiSession.objects.select_for_update().get(pk=pk)

        if session.status != WiFiSession.SessionStatus.PAUSED:
            return Response(
                {"error": "Only paused sessions can be resumed."},
                status=status.HTTP_400_BAD_REQUEST,
            )

        if session.time_remaining_sec <= 0:
            session.status = WiFiSession.SessionStatus.EXPIRED
            session.time_remaining_sec = 0
            session.session_end = timezone.now()
            session.save(
                update_fields=[
                    "status",
                    "time_remaining_sec",
                    "session_end",
                    "updated_at",
                ]
            )
            return Response(
                {"error": "This WiFi session has no remaining time."},
                status=status.HTTP_400_BAD_REQUEST,
            )

        now = timezone.now()
        elapsed_before_pause = (
            session.minutes_allocated * 60
            - session.time_remaining_sec
        )

        session.session_start = now - timedelta(
            seconds=max(0, elapsed_before_pause)
        )
        session.status = WiFiSession.SessionStatus.ACTIVE
        session.paused_at = None
        session.save(
            update_fields=[
                "session_start",
                "status",
                "paused_at",
                "updated_at",
            ]
        )

        return Response(WiFiSessionSerializer(session).data)

    @action(detail=True, methods=["post"])
    @transaction.atomic
    def end(self, request, pk=None):
        session = WiFiSession.objects.select_for_update().get(pk=pk)

        session.time_remaining_sec = 0
        session.status = WiFiSession.SessionStatus.COMPLETED
        session.session_end = timezone.now()
        session.save(
            update_fields=[
                "time_remaining_sec",
                "status",
                "session_end",
                "updated_at",
            ]
        )

        return Response(WiFiSessionSerializer(session).data)
