from decimal import Decimal, ROUND_DOWN

from rest_framework import serializers, viewsets
from rest_framework.decorators import action
from rest_framework.response import Response

from .models import REJECT_WEIGHT_GRAMS, SystemSetting
from .serializers import SystemSettingSerializer

MAX_RATE = (Decimal(2**31 - 1) / (REJECT_WEIGHT_GRAMS * 60)).quantize(
    Decimal("0.01"), rounding=ROUND_DOWN
)


class FlatRewardSerializer(serializers.Serializer):
    minutes_per_gram = serializers.DecimalField(
        max_digits=10, decimal_places=2, min_value=Decimal("0.01"), max_value=MAX_RATE
    )

class SystemSettingViewSet(viewsets.ModelViewSet):
    queryset = SystemSetting.objects.all().order_by('id')
    serializer_class = SystemSettingSerializer

    @action(detail=True, methods=["patch"], url_path="reward-rate")
    def reward_rate(self, request, pk=None):
        settings = self.get_object()
        payload = FlatRewardSerializer(data=request.data)
        payload.is_valid(raise_exception=True)
        rate = payload.validated_data["minutes_per_gram"]
        # At 100 g a two-decimal rate gives a whole-number tier base.
        settings.tier_one_max_grams = Decimal("100.00")
        settings.tier_one_multiplier = rate
        settings.tier_two_max_grams = REJECT_WEIGHT_GRAMS
        settings.tier_two_base_minutes = int(100 * rate)
        settings.tier_two_multiplier = rate
        settings.maximum_minutes_per_transaction = int(REJECT_WEIGHT_GRAMS * rate)
        settings.save(update_fields=[
            "tier_one_max_grams", "tier_one_multiplier", "tier_two_max_grams",
            "tier_two_base_minutes", "tier_two_multiplier",
            "maximum_minutes_per_transaction", "updated_at",
        ])
        return Response(self.get_serializer(settings).data)
