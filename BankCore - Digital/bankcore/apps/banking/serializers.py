from __future__ import annotations

from rest_framework import serializers


class OpenAccountSerializer(serializers.Serializer):
    type = serializers.ChoiceField(choices=["SAVINGS", "CURRENT"])


class FreezeSerializer(serializers.Serializer):
    reason = serializers.CharField(max_length=255)
