from __future__ import annotations

from rest_framework import serializers


class CreateUpiSerializer(serializers.Serializer):
    account_id = serializers.CharField(max_length=36)
    handle = serializers.CharField(max_length=256, required=False, allow_blank=True)
    vpa = serializers.CharField(max_length=265, required=False, allow_blank=True)
    is_primary = serializers.BooleanField(required=False, default=False)


class ReverseSerializer(serializers.Serializer):
    reason = serializers.CharField(max_length=255)
