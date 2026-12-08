"""
Everything the SunValley secretary (sunvalley_admin) does:

  Farmers:       list / register / edit / deactivate / reset login
  SunValley crops:   browse the master catalogue, add / edit / remove our crops
  Farmer crops:  see every crop registered by our farmers, edit / delete
  Booking:       harvest booking cutoff time (Phase 2)

Every queryset is scoped to the secretary's own SunValley, so a secretary can never
see or touch another SunValley's data.
"""
from django.utils.translation import gettext as _, gettext_lazy
from django.db.models import Count, Q
from django.shortcuts import get_object_or_404
from rest_framework import generics, status
from rest_framework.permissions import IsAuthenticated
from rest_framework.response import Response
from rest_framework.views import APIView

from accounts.permissions import IsSunValleySecretary
from accounts.services.exceptions import ServiceError
from crops.services import crop_switch
from sunvalley_secretary.models import SunValleyCrop
from sunvalley_secretary.serializers import SecretaryFarmerCropSerializer, SecretaryFarmerSerializer, SunValleyCropSerializer
from sunvalley_secretary.services import farmer_directory, secretary_farmer_service, sunvalley_crop_service
from sunvalley_secretary.services.farmer_status import DEFAULT_FARMER_STATUS, FARMER_STATUS_FILTERS

FARMER_CROP_RELATIONS = ("created_by", "created_by__farmer_profile", "master_crop", "variety", "sunvalley_crop")
CROP_HIDDEN_MESSAGE = gettext_lazy("Farmers have this crop, so it was hidden from new registrations instead of deleted.")


class SecretaryMixin:
    permission_classes = [IsAuthenticated, IsSunValleySecretary]

    def get_sunvalley(self):
        return self.request.user.sunvalleyadmin.sunvalley

    def get_serializer_context(self):
        context = super().get_serializer_context()
        context["sunvalley"] = self.get_sunvalley()
        return context


# ---- Farmers ---------------------------------------------------------------

class SecretaryFarmerListCreateView(SecretaryMixin, generics.ListCreateAPIView):
    """
    GET  ?q=<name/phone>&status=pending|active|inactive|all   (default: active + pending)
    POST {name, phone_number?, alternate_phone_number?, aadhar_number?, pan_number?}
         (no phone_number: the farmer cannot log in to the app until the secretary adds one)
    """

    serializer_class = SecretaryFarmerSerializer

    def get_queryset(self):
        params = self.request.query_params
        farmers = (
            farmer_directory.sunvalley_farmers(self.get_sunvalley())
            .select_related("farmer_profile")
            .annotate(crop_count=Count("crop", distinct=True))
            .order_by("name")
            .filter(FARMER_STATUS_FILTERS.get(params.get("status"), DEFAULT_FARMER_STATUS))
        )

        q = params.get("q")
        if q:
            farmers = farmers.filter(
                Q(name__icontains=q) | Q(phone_number__icontains=q)
            )
        return farmers


class SecretaryFarmerDetailView(SecretaryMixin, generics.RetrieveUpdateDestroyAPIView):
    """GET / PATCH / DELETE (DELETE = deactivate, data is kept)."""

    serializer_class = SecretaryFarmerSerializer
    http_method_names = ["get", "patch", "delete"]

    def get_queryset(self):
        return farmer_directory.sunvalley_farmers(self.get_sunvalley()).select_related(
            "farmer_profile"
        )

    def perform_destroy(self, user):
        secretary_farmer_service.deactivate_farmer(user)


class SecretaryFarmerResetLoginView(SecretaryMixin, APIView):
    """POST: the farmer lost their phone / forgot the pattern, so force the OTP first login again."""

    def post(self, request, pk):
        user = get_object_or_404(farmer_directory.sunvalley_farmers(self.get_sunvalley()), pk=pk)
        secretary_farmer_service.reset_farmer_login(user)
        return Response({"message": _("Login reset. The farmer must log in with OTP and choose a login method again.")})


# ---- SunValley crop list ---------------------------------------------------------

class SecretaryCropCatalogueView(SecretaryMixin, APIView):
    """GET: master crops with varieties, flagged if already on this SunValley's list."""

    def get(self, request):
        return Response(sunvalley_crop_service.crop_catalogue(self.get_sunvalley(), request))


class SecretarySunValleyCropListCreateView(SecretaryMixin, generics.ListCreateAPIView):
    """GET our crops (with farmer counts). POST {crop_master, variety?, local_name?}."""

    serializer_class = SunValleyCropSerializer

    def get_queryset(self):
        return (
            SunValleyCrop.objects.filter(sunvalley=self.get_sunvalley())
            .select_related("crop_master", "variety")
            .annotate(farmer_count=Count("farmer_crops__created_by", distinct=True))
        )

    def perform_create(self, serializer):
        sunvalley_crop_service.add_sunvalley_crop(serializer, self.get_sunvalley(), self.request.user)


class SecretarySunValleyCropDetailView(SecretaryMixin, generics.RetrieveUpdateDestroyAPIView):
    serializer_class = SunValleyCropSerializer
    http_method_names = ["get", "patch", "delete"]

    def get_queryset(self):
        return SunValleyCrop.objects.filter(sunvalley=self.get_sunvalley()).select_related("crop_master", "variety")

    def destroy(self, request, *args, **kwargs):
        if sunvalley_crop_service.remove_sunvalley_crop(self.get_object()):
            return Response(status=status.HTTP_204_NO_CONTENT)
        return Response({"message": CROP_HIDDEN_MESSAGE})


# ---- All farmers' crops ------------------------------------------------------

class SecretaryFarmerCropListView(SecretaryMixin, generics.ListAPIView):
    """GET ?farmer_id=&sunvalley_crop_id=&other=true"""

    serializer_class = SecretaryFarmerCropSerializer

    def get_queryset(self):
        params = self.request.query_params
        crops = (
            farmer_directory.sunvalley_farmer_crops(self.get_sunvalley())
            .select_related(*FARMER_CROP_RELATIONS)
            .order_by("-created")
        )
        if params.get("farmer_id", "").isdigit():
            crops = crops.filter(created_by_id=params["farmer_id"])
        if params.get("sunvalley_crop_id", "").isdigit():
            crops = crops.filter(sunvalley_crop_id=params["sunvalley_crop_id"])
        if params.get("other") == "true":
            crops = crops.filter(is_other_crop=True)
        return crops


class SecretaryFarmerCropDetailView(SecretaryMixin, generics.RetrieveUpdateDestroyAPIView):
    """
    PATCH {"sunvalley_crop": <id>} moves a farmer's old crop to the SunValley list. Only the crop
    record changes; old bookings, lots and payments keep their crop + variety + grade.
    DELETE is refused when the crop has harvest bookings or payments (Phase 2).
    """

    serializer_class = SecretaryFarmerCropSerializer
    http_method_names = ["get", "patch", "delete"]

    def get_queryset(self):
        return farmer_directory.sunvalley_farmer_crops(self.get_sunvalley()).select_related(*FARMER_CROP_RELATIONS)
    def perform_update(self, serializer):
        crop = serializer.instance
        data = serializer.validated_data
        master = data.get("master_crop", crop.master_crop)
        variety = data.get("variety", crop.variety)
        crop_switch.assert_not_duplicate(crop, master.id if master else None, variety.id if variety else None)
        if data.get("sunvalley_crop") and not data.get("crop_name"):
            serializer.save(crop_name=data["sunvalley_crop"].local_name or None)
            return
        serializer.save()

    def update(self, request, *args, **kwargs):
        try:
            return super().update(request, *args, **kwargs)
        except ServiceError as exc:
            return Response({"error": exc.message}, status=exc.status_code)

    def destroy(self, request, *args, **kwargs):
        try:
            crop_switch.assert_can_delete(self.get_object())
        except ServiceError as exc:
            return Response({"error": exc.message}, status=exc.status_code)
        return super().destroy(request, *args, **kwargs)



# ---- Harvest booking settings (Phase 2) -------------------------------------

class SecretaryBookingSettingsView(SecretaryMixin, APIView):
    """
    GET   -> {"booking_cutoff_time": "06:00"}
    PATCH {"booking_cutoff_time": "05:30"}

    Farmers can book, edit or cancel a harvest until this time on the morning of the
    harvest date. Only the next harvest day is open for booking.
    Backend only; there is no secretary web screen for it yet (also editable in Django admin).
    """

    def _body(self, sunvalley):
        return {"sunvalley_id": sunvalley.id, "booking_cutoff_time": sunvalley.booking_cutoff_time.strftime("%H:%M")}

    def get(self, request):
        return Response(self._body(self.get_sunvalley()))

    def patch(self, request):
        import datetime

        value = str(request.data.get("booking_cutoff_time") or "").strip()
        parsed = None
        for fmt in ("%H:%M", "%H:%M:%S"):
            try:
                parsed = datetime.datetime.strptime(value, fmt).time()
                break
            except ValueError:
                continue
        if parsed is None:
            return Response({"error": _("booking_cutoff_time must be HH:MM (24 hour), e.g. 06:00")}, status=status.HTTP_400_BAD_REQUEST)
        sunvalley = self.get_sunvalley()
        sunvalley.booking_cutoff_time = parsed.replace(second=0, microsecond=0)
        sunvalley.save(update_fields=["booking_cutoff_time"])
        return Response(self._body(sunvalley))
