from __future__ import annotations

from rest_framework import serializers


class ProfileSerializer(serializers.Serializer):
    full_name = serializers.CharField(max_length=120)
    date_of_birth = serializers.DateField()
    address_line1 = serializers.CharField(max_length=128)
    address_line2 = serializers.CharField(max_length=128, required=False, allow_blank=True, allow_null=True)
    city = serializers.CharField(max_length=64)
    state = serializers.CharField(max_length=64)
    postal_code = serializers.CharField(max_length=16)
    country = serializers.CharField(max_length=2, required=False, default="IN")


class KycSubmitSerializer(serializers.Serializer):
    document_type = serializers.ChoiceField(choices=["PAN", "AADHAAR", "PASSPORT", "OTHER"])
    document_ref = serializers.CharField(min_length=4, max_length=32, write_only=True)


class KycRejectSerializer(serializers.Serializer):
    reason = serializers.CharField(max_length=255)
