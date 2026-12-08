from django.utils.translation import gettext as _
from rest_framework import serializers

from accounts.models import FarmerBankDetails
from accounts.validators import IFSC_RE

ACCOUNT_NUMBER_MIN_LENGTH = 9
ACCOUNT_NUMBER_MAX_LENGTH = 18


class FarmerBankDetailsSerializer(serializers.ModelSerializer):
    class Meta:
        model = FarmerBankDetails
        fields = ["account_holder_name", "bank_name", "branch_name", "account_number", "ifsc_code"]

    def validate_ifsc_code(self, value):
        if not IFSC_RE.fullmatch(value):
            raise serializers.ValidationError(_("Invalid IFSC Code."))
        return value

    def validate_account_number(self, value):
        if not ACCOUNT_NUMBER_MIN_LENGTH <= len(value) <= ACCOUNT_NUMBER_MAX_LENGTH:
            raise serializers.ValidationError(_("Invalid bank account number."))
        return value
