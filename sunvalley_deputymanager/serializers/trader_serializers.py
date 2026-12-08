"""Trader list."""
from rest_framework import serializers
from Traders.models import Trader
from sunvalley_deputymanager.services.deputy_common import ref


class DeputyTraderListSerializer(serializers.ModelSerializer):

    sunvalleys = serializers.SerializerMethodField()

    class Meta:
        model = Trader
        fields = [
            "id",
            "name",
            "phone_number",
            "email",
            "company_name",
            "address",
            "sunvalleys",
            "created_at",
        ]

    def get_sunvalleys(self, obj):
        return [ref(sunvalley) for sunvalley in obj.sunvalleys.all()]
