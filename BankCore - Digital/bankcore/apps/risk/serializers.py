from __future__ import annotations

from rest_framework import serializers


class ResolveReviewSerializer(serializers.Serializer):
    status = serializers.ChoiceField(choices=["ACKNOWLEDGED", "DISMISSED", "ESCALATED"])
