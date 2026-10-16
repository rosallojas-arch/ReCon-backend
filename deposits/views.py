
import uuid
from decimal import Decimal, ROUND_FLOOR

from django.db import transaction
from rest_framework import status, viewsets
from rest_framework.decorators import action
from rest_framework.response import Response

from bins.models import Bin
from system_settings.models import SystemSetting
from .models import Deposit
from .serializers import DepositSerializer
from wifi_sessions.models import WiFiSession


def calculate_minutes(weight, settings):
    """Calculate whole Wi-Fi minutes using the RECon tier formula."""

    if weight < settings.minimum_deposit_grams:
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


class DepositViewSet(viewsets.ModelViewSet):
    queryset = Deposit.objects.all().order_by('-created_at')
    serializer_class = DepositSerializer

    @transaction.atomic
    def create(self, request, *args, **kwargs):
        # Validate required input.
        bin_id = request.data.get('bin')
        raw_weight = request.data.get('weight_grams')

        if bin_id is None or raw_weight is None:
            return Response(
                {'error': 'Both bin and weight_grams are required.'},
                status=status.HTTP_400_BAD_REQUEST,
            )

        try:
            weight = Decimal(str(raw_weight))
            if not weight.is_finite() or weight < 0:
                raise ValueError
        except (ValueError, TypeError, ArithmeticError):
            return Response(
                {'error': 'weight_grams must be a valid non-negative number.'},
                status=status.HTTP_400_BAD_REQUEST,
            )

        try:
            bin_obj = Bin.objects.select_for_update().get(pk=bin_id)
        except (Bin.DoesNotExist, ValueError, TypeError):
            return Response(
                {'error': 'The selected bin does not exist.'},
                status=status.HTTP_400_BAD_REQUEST,
            )

        if bin_obj.status != Bin.BinStatus.READY:
            return Response(
                {'error': 'This bin is FULL and cannot accept deposits.'},
                status=status.HTTP_400_BAD_REQUEST,
            )

        settings_obj = SystemSetting.objects.order_by('id').first()
        if settings_obj is None:
            return Response(
                {'error': 'System settings have not been configured.'},
                status=status.HTTP_503_SERVICE_UNAVAILABLE,
            )

        minutes = calculate_minutes(weight, settings_obj)

        if weight < settings_obj.minimum_deposit_grams:
            deposit_status = Deposit.DepositStatus.TOO_LIGHT
        else:
            deposit_status = Deposit.DepositStatus.VALID

        deposit = Deposit.objects.create(
            deposit_code=f"DEP-{uuid.uuid4().hex[:12].upper()}",
            bin=bin_obj,
            weight_grams=weight,
            status=deposit_status,
            minutes_earned=minutes,
        )

        # Too-light deposits are recorded but do not earn a session.
        session = None

        if deposit_status == Deposit.DepositStatus.VALID:
            session = WiFiSession.objects.create(
                session_code=f"WFX-{uuid.uuid4().hex[:8].upper()}",
                deposit=deposit,
                mac_address='00:00:00:00:00:00',
                minutes_allocated=minutes,
                time_remaining_sec=minutes * 60,
                status=WiFiSession.SessionStatus.PAUSED,
                session_start=None,
            )

            # Update the bin's cumulative accepted waste.
            bin_obj.cumulative_waste_grams += weight
            bin_obj.save(
                update_fields=[
                    'cumulative_waste_grams',
                    'updated_at',
                ]
            )

        response_data = {
            'deposit': DepositSerializer(deposit).data,
            'session': (
                {
                    'id': session.id,
                    'session_code': session.session_code,
                    'minutes_allocated': session.minutes_allocated,
                    'time_remaining_sec': session.time_remaining_sec,
                    'status': session.status,
                }
                if session else None
            ),
            'message': (
                'Deposit accepted. Wi-Fi session created.'
                if session
                else 'Deposit rejected as too light. No Wi-Fi session created.'
            ),
        }

        return Response(
            response_data,
            status=status.HTTP_201_CREATED,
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
