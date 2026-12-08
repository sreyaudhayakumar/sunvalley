from rest_framework import serializers

from sunvalley_secretary.models import SunValley, SunValleyAdmin


class SunValleySerializer(serializers.ModelSerializer):
    class Meta:
        model = SunValley
        fields = ["id", "name"]


class SunValleyAdminSerializer(serializers.ModelSerializer):
    user_name = serializers.CharField(source="user.name", read_only=True)
    phone = serializers.CharField(source="user.phone_number", read_only=True)
    sunvalley_name = serializers.CharField(source="sunvalley.name", read_only=True)

    class Meta:
        model = SunValleyAdmin
        fields = ["id", "user", "user_name", "phone", "sunvalley", "sunvalley_name"]

