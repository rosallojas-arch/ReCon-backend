
import uuid
from datetime import timedelta
from decimal import Decimal, ROUND_FLOOR

from django.db import transaction
from django.db.models import F
from django.utils import timezone
from rest_framework import serializers, status, viewsets
from rest_framework.authtoken.models import Token
from rest_framework.decorators import action
from rest_framework.permissions import BasePermission
from rest_framework.response import Response

from bins.models import Bin
from system_settings.models import REJECT_WEIGHT_GRAMS, SystemSetting
from .models import Deposit, GuestReservation
from .serializers import DepositSerializer
from wifi_sessions.models import WiFiSession


OVERWEIGHT_MESSAGE = "Deposit rejected as too heavy. No Wi-Fi session created."


def calculate_minutes(weight, settings):
    """Calculate whole Wi-Fi minutes using the RECon tier formula."""

    if weight < settings.minimum_deposit_grams or weight >= REJECT_WEIGHT_GRAMS:
        return 0

    if weight < settings.tier_one_max_grams:
        minutes = weight * settings.tier_one_multiplier

    elif weight < settings.tier_two_max_grams:
        minutes = (
            Decimal(settings.tier_two_base_minutes)
            + (weight - settings.tier_one_max_grams)
            * settings.tier_two_multiplier
        )

    else:
        minutes = Decimal(
            settings.maximum_minutes_per_transaction
        )

    minutes = min(
        minutes,
        Decimal(settings.maximum_minutes_per_transaction),
    )

    return int(minutes.to_integral_value(rounding=ROUND_FLOOR))


class CanSubmitDeviceDeposit(BasePermission):
    def has_permission(self, request, view):
        return (
            isinstance(request.auth, Token)
            and not request.user.is_staff
            and request.user.has_perm("deposits.add_deposit")
        )


class DepositSubmissionSerializer(serializers.Serializer):
    event_id = serializers.UUIDField()
    bin = serializers.IntegerField(min_value=1)
    weight_grams = serializers.DecimalField(
        max_digits=10, decimal_places=2, min_value=Decimal("0"),
    )
    material_validated = serializers.BooleanField()
    captured_at = serializers.DateTimeField(required=False)


class DepositViewSet(viewsets.ModelViewSet):
    queryset = Deposit.objects.all().order_by("-created_at")
    serializer_class = DepositSerializer

    def get_permissions(self):
        if self.action == "create":
            return [CanSubmitDeviceDeposit()]
        return super().get_permissions()

    @transaction.atomic
    def create(self, request, *args, **kwargs):
        if "material_validated" not in request.data:
            raise serializers.ValidationError(
                {"material_validated": "This field is required."}
            )
        submission = DepositSubmissionSerializer(data=request.data)
        submission.is_valid(raise_exception=True)
        event = submission.validated_data
        bin_id = event["bin"]
        weight = event["weight_grams"]
        material_validated = event["material_validated"]
        captured_at = event.get("captured_at")
        now = timezone.now()
        if captured_at and captured_at > now + timedelta(seconds=5):
            return Response({"error": "The Pi clock is ahead of Django. Synchronize the clocks."}, status=400)

        # A full UUID fits the existing unique deposit_code field.
        event_id = event["event_id"]
        code = f"DEP-{event_id.hex.upper()}"
        # Acquire the same bin write lock used by the guest portal.
        if not Bin.objects.filter(pk=bin_id).update(status=F("status")):
            return Response(
                {"error": "The selected bin does not exist."},
                status=status.HTTP_400_BAD_REQUEST,
            )
        bin_obj = Bin.objects.get(pk=bin_id)

        existing = Deposit.objects.filter(deposit_code=code).first()
        if existing is not None:
            return self.replay_deposit(existing, event)

        if bin_obj.status != Bin.BinStatus.READY:
            return Response(
                {"error": "This bin is FULL and cannot accept deposits."},
                status=status.HTTP_400_BAD_REQUEST,
            )

        reservation = None
        if captured_at:
            reservation = (
                GuestReservation.objects.filter(
                    bin=bin_obj,
                    started_at__lte=min(captured_at, now),
                    expires_at__gt=captured_at,
                    deposit__isnull=True,
                )
                .order_by("-id")
                .first()
            )

        minutes = 0
        if not material_validated or weight >= REJECT_WEIGHT_GRAMS:
            deposit_status = Deposit.DepositStatus.INVALID
        else:
            settings_obj = SystemSetting.objects.order_by("id").first()
            if settings_obj is None:
                return Response(
                    {"error": "System settings have not been configured."},
                    status=status.HTTP_503_SERVICE_UNAVAILABLE,
                )
            if weight < settings_obj.minimum_deposit_grams:
                deposit_status = Deposit.DepositStatus.TOO_LIGHT
            else:
                deposit_status = Deposit.DepositStatus.VALID
                if reservation or captured_at is None:
                    minutes = calculate_minutes(weight, settings_obj)

        deposit, created = Deposit.objects.get_or_create(
            deposit_code=code,
            defaults={
                "bin": bin_obj,
                "weight_grams": weight,
                "status": deposit_status,
                "minutes_earned": minutes,
            },
        )
        if not created:
            return self.replay_deposit(deposit, event)

        if reservation:
            reservation.deposit = deposit
            reservation.active = False
            reservation.save(update_fields=["deposit", "active"])

        session = None
        if deposit_status == Deposit.DepositStatus.VALID:
            if minutes:
                session = WiFiSession.objects.create(
                    session_code=f"WFX-{uuid.uuid4().hex[:8].upper()}",
                    deposit=deposit,
                    mac_address="00:00:00:00:00:00",
                    minutes_allocated=minutes,
                    time_remaining_sec=minutes * 60,
                    status=WiFiSession.SessionStatus.PAUSED,
                    session_start=None,
                )
            bin_obj.cumulative_waste_grams += weight
            bin_obj.save(update_fields=["cumulative_waste_grams", "updated_at"])

        return self.deposit_response(deposit, session, event_id, status.HTTP_201_CREATED)

    def replay_deposit(self, deposit, event):
        material_validated = deposit.status != Deposit.DepositStatus.INVALID
        # An overweight rejection has the same outcome regardless of the material flag.
        rejected_by_weight = not material_validated and deposit.weight_grams >= REJECT_WEIGHT_GRAMS
        if (
            deposit.bin_id != event["bin"]
            or deposit.weight_grams != event["weight_grams"]
            or (not rejected_by_weight and material_validated != event["material_validated"])
        ):
            return Response(
                {"error": "This event_id already belongs to a different deposit payload."},
                status=status.HTTP_409_CONFLICT,
            )
        session = deposit.wifi_sessions.order_by("id").first()
        return self.deposit_response(deposit, session, event["event_id"], status.HTTP_200_OK)

    def deposit_response(self, deposit, session, event_id, response_status):
        messages = {
            Deposit.DepositStatus.VALID: "Deposit accepted. Wi-Fi session recorded.",
            Deposit.DepositStatus.INVALID: "Material rejected. No Wi-Fi session created.",
            Deposit.DepositStatus.TOO_LIGHT: "Deposit rejected as too light. No Wi-Fi session created.",
        }
        message = messages[deposit.status]
        if deposit.status == Deposit.DepositStatus.VALID and session is None:
            message = "Deposit recorded without a Wi-Fi session."
        if deposit.status == Deposit.DepositStatus.INVALID and deposit.weight_grams >= REJECT_WEIGHT_GRAMS:
            message = OVERWEIGHT_MESSAGE
        return Response(
            {
                "event_id": str(event_id),
                "deposit": DepositSerializer(deposit).data,
                "session": {
                    "id": session.id,
                    "session_code": session.session_code,
                    "minutes_allocated": session.minutes_allocated,
                    "time_remaining_sec": session.time_remaining_sec,
                    "status": session.status,
                } if session else None,
                "message": message,
            },
            status=response_status,
        )

    @action(detail=False, methods=['post'])
    def preview(self, request):
        """Calculate reward without saving a deposit or creating a session."""

        raw_weight = request.data.get('weight_grams')

        try:
            weight = Decimal(str(raw_weight))
            if not weight.is_finite() or weight < 0:
                raise ValueError
        except (ValueError, TypeError, ArithmeticError):
            return Response(
                {'error': 'Provide a valid non-negative weight_grams value.'},
                status=status.HTTP_400_BAD_REQUEST,
            )

        if weight >= REJECT_WEIGHT_GRAMS:
            return Response({
                "weight_grams": str(weight),
                "status": Deposit.DepositStatus.INVALID,
                "minutes_earned": 0,
                "session_will_be_created": False,
                "message": OVERWEIGHT_MESSAGE,
            })

        settings_obj = SystemSetting.objects.order_by('id').first()
        if settings_obj is None:
            return Response(
                {'error': 'System settings have not been configured.'},
                status=status.HTTP_503_SERVICE_UNAVAILABLE,
            )

        minutes = calculate_minutes(weight, settings_obj)

        return Response({
            'weight_grams': str(weight),
            'status': (
                Deposit.DepositStatus.TOO_LIGHT
                if weight < settings_obj.minimum_deposit_grams
                else Deposit.DepositStatus.VALID
            ),
            'minutes_earned': minutes,
            'session_will_be_created': (
                weight >= settings_obj.minimum_deposit_grams
            ),
        })
