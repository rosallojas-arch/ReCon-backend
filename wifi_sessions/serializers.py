
from rest_framework import serializers

from .models import WiFiSession


class WiFiSessionSerializer(serializers.ModelSerializer):

    deposit_code = serializers.CharField(
        source='deposit.deposit_code',
        read_only=True
    )

    bin_code = serializers.CharField(source="deposit.bin.bin_code", read_only=True)

    class Meta:
        model = WiFiSession

        fields = [
            'id',
            'session_code',
            'deposit',
            'deposit_code',
            'bin_code',
            'mac_address',
            'minutes_allocated',
            'time_remaining_sec',
            'status',
            'session_start',
            'session_end',
            'paused_at',
            'created_at',
            'updated_at',
        ]

        read_only_fields = [
            'id',
            'deposit_code',
            'created_at',
            'updated_at',
        ]

    def create(self, validated_data):
        minutes = validated_data.get('minutes_allocated', 0)

        validated_data['time_remaining_sec'] = minutes * 60
        validated_data['session_start'] = None
        validated_data['session_end'] = None
        validated_data['paused_at'] = None
        validated_data['status'] = WiFiSession.SessionStatus.PAUSED

        return super().create(validated_data)
