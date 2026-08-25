from __future__ import annotations

from rest_framework import serializers


class DepositSerializer(serializers.Serializer):
    amount = serializers.DecimalField(max_digits=15, decimal_places=2)
    remark = serializers.CharField(max_length=140, required=False, allow_blank=True)


class WithdrawalSerializer(serializers.Serializer):
    account_id = serializers.CharField(max_length=36)
    amount = serializers.DecimalField(max_digits=15, decimal_places=2)
    note = serializers.CharField(max_length=140, required=False, allow_blank=True)


class TransferSerializer(serializers.Serializer):
    source_account_id = serializers.CharField(max_length=36)
    amount = serializers.DecimalField(max_digits=15, decimal_places=2)
    destination_account_id = serializers.CharField(max_length=36, required=False)
    destination_account_number = serializers.CharField(max_length=12, required=False)
    beneficiary_id = serializers.CharField(max_length=36, required=False)
    note = serializers.CharField(max_length=140, required=False, allow_blank=True)


class BeneficiarySerializer(serializers.Serializer):
    nickname = serializers.CharField(max_length=64)
    account_number = serializers.CharField(max_length=12)
