from rest_framework import serializers

from sunvalley_secretary.models import SunValley, DeputyManagerProfile


class DeputyManagerSerializer(serializers.ModelSerializer):
    sunvalleys = serializers.PrimaryKeyRelatedField(queryset=SunValley.objects.all(), many=True)

    class Meta:
        model = DeputyManagerProfile
        fields = ["id", "user", "sunvalleys", "designation"]


class DeputyManagerListSerializer(serializers.ModelSerializer):
    """Prefetch "sunvalleys" on the queryset; the count and list then need no extra query."""

    user_id = serializers.IntegerField(source="user.id", read_only=True)
    name = serializers.CharField(source="user.name", read_only=True)
    phone = serializers.CharField(source="user.phone_number", read_only=True)
    sunvalleys = serializers.SerializerMethodField()
    sunvalley_count = serializers.SerializerMethodField()

    class Meta:
        model = DeputyManagerProfile
        fields = ["id", "user_id", "name", "phone", "designation", "sunvalley_count", "sunvalleys"]

    def get_sunvalleys(self, obj):
        return [{"sunvalley_id": v.id, "sunvalley_name": v.name} for v in obj.sunvalleys.all()]

    def get_sunvalley_count(self, obj):
        return len(obj.sunvalleys.all())

