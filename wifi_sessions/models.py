from django.db import models
from django.utils import timezone

from deposits.models import Deposit


class WiFiSession(models.Model):
    gateway_ip = models.GenericIPAddressField(protocol="IPv4", null=True, blank=True)

    class SessionStatus(models.TextChoices):
        ACTIVE = 'ACTIVE', 'Active'
        PAUSED = 'PAUSED', 'Paused'
        EXPIRED = 'EXPIRED', 'Expired'
        COMPLETED = 'COMPLETED', 'Completed'

    session_code = models.CharField(
        max_length=50,
        unique=True
    )

    deposit = models.ForeignKey(
        Deposit,
        on_delete=models.PROTECT,
        related_name='wifi_sessions'
    )

    mac_address = models.CharField(
        max_length=17
    )

    minutes_allocated = models.PositiveIntegerField(
        default=0
    )

    time_remaining_sec = models.PositiveIntegerField(
        default=0
    )

    # =========================================================
    # STATUS
    # =========================================================

    # IMPORTANT:
    # New sessions start PAUSED.
    #
    # This means the timer does NOT start when the QR/session
    # is created.
    #
    # The session becomes ACTIVE only when the user presses
    # "Connect to WiFi".
    status = models.CharField(
        max_length=20,
        choices=SessionStatus.choices,
        default=SessionStatus.PAUSED
    )

    session_start = models.DateTimeField(
        null=True,
        blank=True
    )

    session_end = models.DateTimeField(
        null=True,
        blank=True
    )

    paused_at = models.DateTimeField(
        null=True,
        blank=True
    )

    created_at = models.DateTimeField(
        auto_now_add=True
    )

    updated_at = models.DateTimeField(
        auto_now=True
    )

    # =========================================================
    # TIMER
    # =========================================================

    def get_current_remaining_seconds(self):
        """
        Return the current remaining WiFi session time.
        """

        # -----------------------------------------------------
        # COMPLETED
        # -----------------------------------------------------

        if self.status == self.SessionStatus.COMPLETED:
            return 0

        # -----------------------------------------------------
        # EXPIRED
        # -----------------------------------------------------

        if self.status == self.SessionStatus.EXPIRED:
            return 0

        # -----------------------------------------------------
        # PAUSED
        # -----------------------------------------------------

        # A paused session keeps its current remaining time.
        if self.status == self.SessionStatus.PAUSED:
            return max(
                0,
                self.time_remaining_sec
            )

        # -----------------------------------------------------
        # OTHER NON-ACTIVE STATES
        # -----------------------------------------------------

        if self.status != self.SessionStatus.ACTIVE:
            return max(
                0,
                self.time_remaining_sec
            )

        # -----------------------------------------------------
        # ACTIVE WITHOUT START TIME
        # -----------------------------------------------------

        # Normally this should not happen because the CONNECT
        # endpoint sets session_start.
        #
        # If it does happen, do NOT start the timer here.
        if not self.session_start:
            return max(
                0,
                self.time_remaining_sec
            )

        # -----------------------------------------------------
        # ACTIVE TIMER
        # -----------------------------------------------------

        total_seconds = (
            self.minutes_allocated * 60
        )

        elapsed_seconds = int(
            (
                timezone.now() -
                self.session_start
            ).total_seconds()
        )

        remaining = max(
            0,
            total_seconds - elapsed_seconds
        )

        return remaining

    # =========================================================
    # REFRESH TIMER
    # =========================================================

    def refresh_timer(self):
        """
        Refresh and save the current timer.

        ACTIVE:
            Timer counts down.

        PAUSED:
            Timer stays frozen.

        EXPIRED:
            Remaining time stays at 0.

        COMPLETED:
            Remaining time stays at 0.
        """

        # -----------------------------------------------------
        # NON-ACTIVE SESSION
        # -----------------------------------------------------

        if self.status != self.SessionStatus.ACTIVE:

            # Expired and completed sessions must have
            # zero remaining time.
            if self.status in (
                self.SessionStatus.EXPIRED,
                self.SessionStatus.COMPLETED
            ):

                if self.time_remaining_sec != 0:

                    self.time_remaining_sec = 0

                    self.save(
                        update_fields=[
                            'time_remaining_sec',
                            'updated_at',
                        ]
                    )

            # PAUSED sessions simply keep their time.
            return self.time_remaining_sec

        # -----------------------------------------------------
        # ACTIVE WITHOUT START TIME
        # -----------------------------------------------------

        # Do NOT automatically start the timer here.
        #
        # An ACTIVE session should already have a
        # session_start because the CONNECT endpoint
        # creates it.
        if not self.session_start:

            return self.time_remaining_sec

        # -----------------------------------------------------
        # CALCULATE REMAINING TIME
        # -----------------------------------------------------

        remaining = (
            self.get_current_remaining_seconds()
        )

        self.time_remaining_sec = remaining

        # -----------------------------------------------------
        # EXPIRE SESSION
        # -----------------------------------------------------

        if remaining <= 0:

            self.time_remaining_sec = 0

            self.status = (
                self.SessionStatus.EXPIRED
            )

            self.session_end = timezone.now()

            self.save(
                update_fields=[
                    'time_remaining_sec',
                    'status',
                    'session_end',
                    'updated_at',
                ]
            )

            return 0

        # -----------------------------------------------------
        # SAVE CURRENT TIMER
        # -----------------------------------------------------

        self.save(
            update_fields=[
                'time_remaining_sec',
                'updated_at',
            ]
        )

        return self.time_remaining_sec

    # =========================================================
    # SAVE
    # =========================================================

    def save(self, *args, **kwargs):

        # -----------------------------------------------------
        # NEW WIFI SESSION
        # -----------------------------------------------------

        if not self.pk:

            # Give the new session its FULL allocated time.
            #
            # Example:
            # minutes_allocated = 30
            # time_remaining_sec = 1800
            if self.time_remaining_sec <= 0:

                self.time_remaining_sec = (
                    self.minutes_allocated * 60
                )

            # IMPORTANT:
            #
            # DO NOT set session_start here.
            #
            # The timer must only start when the user
            # presses "Connect to WiFi".
            #
            # Therefore session_start remains NULL
            # while the session is waiting.

        super().save(*args, **kwargs)

    # =========================================================
    # STRING REPRESENTATION
    # =========================================================

    def __str__(self):
        return self.session_code
