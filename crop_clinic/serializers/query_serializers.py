"""Expert queries, responses, AI queries and the small farm/zone/crop serializers they nest."""


from django.utils.translation import gettext as _
from rest_framework import serializers
from crop_clinic.models import AIQuery, ExpertQuery, QueryResponse
from crops.models import Crop
from accounts.models import CustomUser
from farmzone.models import Farm, SubZone, Zone
from accounts.serializers import CustomUserSerializer, FarmerProfileSerializer
from crop_clinic.utils import MultipleFileField
from crop_clinic.models import ExpertQuery


# ----------------------------
# Query Response (READ)
# ----------------------------
class QueryResponseSerializer(serializers.ModelSerializer):
    sender_name = serializers.CharField(source="sender.username", read_only=True)
    sender_id = serializers.IntegerField(source="sender.id", read_only=True)
    admin_type = serializers.SerializerMethodField()
    
    class Meta:
        model = QueryResponse
        fields = [
            "id",
            "sender_id",
            "sender_name",
            "sender_type",
            "admin_type", 
            "response_text",
            "contact_info",
            "is_final",
            "is_read",
            "read_at",
            "created_at",
            "media_files"
        ]
        
    def get_admin_type(self, obj):
        if obj.sender_type == "admin":

            if obj.sender.user_type == CustomUser.CROP_CLINIC_ADMIN:
                return "crop_clinic_admin"

            if obj.sender.user_type == CustomUser.SUNVALLEY_ADMIN:
                return "sunvalley_admin"  # the farmer's SunValley secretary

            if obj.sender.user_type == CustomUser.ORGANIZATION_ADMIN:
                return "organization_admin"

        return None


# ----------------------------
# Query Response (CREATE - FARMER)
# ----------------------------
class FarmerQueryResponseCreateSerializer(serializers.ModelSerializer):
    """Farmer can set is_final"""
    image = MultipleFileField(required=False)
    video = MultipleFileField(required=False)
    audio = MultipleFileField(required=False)
    class Meta:
        model = QueryResponse
        fields = [
            "response_text",
            "audio",
            "image",
            "video",
            "contact_info",
            "is_final",  # Farmer CAN set this
        ]

    def validate(self, attrs):
        has_media = any([
            attrs.get("image"),
            attrs.get("video"),
            attrs.get("audio"),
        ])
        if not has_media and not attrs.get("response_text"):
            raise serializers.ValidationError(
                _("At least one of text or media is required.")
            )
        return attrs


# ----------------------------
# Query Response (CREATE - ADMIN)
# ----------------------------
class AdminQueryResponseCreateSerializer(serializers.ModelSerializer):
    """Admin CANNOT set is_final"""
    image = MultipleFileField(required=False)
    video = MultipleFileField(required=False)
    audio = MultipleFileField(required=False)
    class Meta:
        model = QueryResponse
        fields = [
            "response_text",
            "audio",
            "image",
            "video",
            "contact_info",
        ]

    def validate(self, attrs):
        has_media = any([
            attrs.get("image"),
            attrs.get("video"),
            attrs.get("audio"),
        ])
        if not has_media and not attrs.get("response_text"):
            raise serializers.ValidationError(
                _("At least one of text or media is required.")
            )
        return attrs


class FarmMiniSerializer(serializers.ModelSerializer):
    class Meta:
        model = Farm
        fields = ["id", "name", "area_value", "area_unit"]


class ZoneMiniSerializer(serializers.ModelSerializer):
    class Meta:
        model = Zone
        fields = ["id", "name", "area_value", "area_unit"]


class SubZoneMiniSerializer(serializers.ModelSerializer):
    class Meta:
        model = SubZone
        fields = ["id", "name", "area_value"]


class CropMiniSerializer(serializers.ModelSerializer):
    crop_image = serializers.ImageField(source="image", read_only=True)
    class Meta:
        model = Crop
        fields = ["id", "crop_name", "crop_image"]


# ----------------------------
# Expert Query (READ)
# ----------------------------
class ExpertQuerySerializer(serializers.ModelSerializer):

    # Full related objects
    farmer = CustomUserSerializer(read_only=True)
    farmer_profile = serializers.SerializerMethodField()

    farm = FarmMiniSerializer(read_only=True)
    zone = ZoneMiniSerializer(read_only=True)
    subzone = SubZoneMiniSerializer(read_only=True)
    crop = CropMiniSerializer(read_only=True)

    responses = QueryResponseSerializer(many=True, read_only=True)
    unread_count = serializers.SerializerMethodField()

    class Meta:
        model = ExpertQuery
        fields = [
            "id",

            # 🔹 Related full objects
            "farmer",
            "farmer_profile",
            "farm",
            "zone",
            "subzone",
            "crop",

            "query_title",
            "query_description",
            "crop_stage",
            "status",
            "priority",
            "last_response_by",
            "admin_responded",
            "unread_count",
            "created_at",
            "updated_at",
            "responses",
            "media_files"
        ]

    def get_unread_count(self, obj):
        request = self.context.get("request")
        if not request or not request.user.is_authenticated:
            return 0
        viewer_type = self.context.get("viewer_type") or ("farmer" if request.user == obj.farmer else "admin")
        return obj.unread_count_for(viewer_type)

    def get_farmer_profile(self, obj):
        if hasattr(obj.farmer, "farmer_profile"):
            return FarmerProfileSerializer(obj.farmer.farmer_profile).data
        return None


# ----------------------------
# Expert Query (CREATE)
# ----------------------------
class ExpertQueryCreateSerializer(serializers.ModelSerializer):
    zone = serializers.PrimaryKeyRelatedField(
        queryset=Zone.objects.all(),
        required=False,
        allow_null=True
    )
    image = MultipleFileField(required=False)
    video = MultipleFileField(required=False)
    audio = MultipleFileField(required=False)
    class Meta:
        model = ExpertQuery
        fields = [
            "farm",
            "zone",
            "subzone",
            "crop",
            "query_title",
            "query_description",
            "audio",
            "image",
            "video",
            "priority",
        ]

    def validate(self, attrs):
        has_media = any([
            attrs.get("image"),
            attrs.get("video"),
            attrs.get("audio"),
        ])

        has_text = any([
            attrs.get("query_title"),
            attrs.get("query_description"),
        ])

        if not has_text:
            raise serializers.ValidationError(
                _("Text description (title or description) is required for AI analysis.")
            )

        # Crop-only query: no farm. Zone / sub zone need a farm, so they must be empty too.
        if not attrs.get("farm") and (attrs.get("zone") or attrs.get("subzone")):
            raise serializers.ValidationError(
                _("Select a farm to choose a zone or sub zone, or send only the crop.")
            )

        return attrs


# ----------------------------
# Expert Query (ADMIN UPDATE)
# ----------------------------
class ExpertQueryAdminUpdateSerializer(serializers.ModelSerializer):
    class Meta:
        model = ExpertQuery
        fields = ["status", "priority"]


class AIQueryCreateSerializer(serializers.ModelSerializer):
    class Meta:
        model = AIQuery
        fields = [
            "farm",
            "zone",
            "subzone",
            "crop",
            "question",
            "voice",
            "image",
            "language",
        ]
    def validate(self, attrs):
        if not any([
            attrs.get("question"),
            attrs.get("voice"),
            attrs.get("image"),
        ]):
            raise serializers.ValidationError(
                _("At least one of question, voice, or image is required.")
            )
        return attrs


class AIQueryReadSerializer(serializers.ModelSerializer):
    farm_name = serializers.CharField(source="farm.name", read_only=True)
    zone_name = serializers.CharField(source="zone.name", read_only=True)
    crop_name = serializers.CharField(source="crop.name", read_only=True)

    class Meta:
        model = AIQuery
        fields = [
            "id",
            "farm",
            "farm_name",
            "zone",
            "zone_name",
            "subzone",
            "crop",
            "crop_name",
            "question",
            "image",
            "language",
            "ai_response",
            "created_at",
        ]


class RelatedQuerySerializer(serializers.ModelSerializer):
    farmer_name = serializers.CharField(source="farmer.username", read_only=True)
    farm_name = serializers.CharField(source="farm.name", read_only=True)

    crop_id = serializers.IntegerField(source="crop.id", read_only=True)
    crop_name = serializers.CharField(source="crop.name", read_only=True)

    image = serializers.ImageField(read_only=True)
    video = serializers.FileField(read_only=True)
    voice_note = serializers.FileField(read_only=True)

    class Meta:
        model = ExpertQuery
        fields = [
            "id",
            "farmer_name",
            "farm_name",

            "crop_id",
            "crop_name",

            "query_title",
            "query_description",

            "image",
            "video",
            "voice_note",

            "created_at"
        ]
