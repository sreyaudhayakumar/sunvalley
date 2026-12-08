"""Move lots to trash, restore them and list trashed lots."""
from django.utils.translation import gettext as _
from rest_framework.views import APIView
from rest_framework.response import Response
from sympy.ntheory import qs
from inventory.models import Lot
from rest_framework.permissions import IsAuthenticated
from django.utils import timezone
from crops.services.local_names import LocalNames
from inventory.services.sunvalley_crops import SunValleyCrops


class TrashLotView(APIView):
    permission_classes = [IsAuthenticated]

    def post(self, request, lot_id):

        admin = request.user.sunvalleyadmin

        try:
            lot = Lot.objects.get(
                id=lot_id,
                sunvalley=admin.sunvalley
            )

        except Lot.DoesNotExist:
            return Response(
                {"error": _("Lot not found")},
                status=404
            )

        lot.is_trashed = True
        lot.trashed_at = timezone.now()
        lot.trashed_by = request.user

        lot.save()

        return Response({
            "message": _("Lot moved to trash")
        })


class RestoreLotView(APIView):
    permission_classes = [IsAuthenticated]

    def post(self, request, lot_id):

        admin = request.user.sunvalleyadmin

        try:
            lot = Lot.objects.get(
                id=lot_id,
                sunvalley=admin.sunvalley
            )

        except Lot.DoesNotExist:
            return Response(
                {"error": _("Lot not found")},
                status=404
            )

        lot.is_trashed = False
        lot.trashed_at = None
        lot.trashed_by = None

        lot.save()

        return Response({
            "message": _("Lot restored")
        })


class TrashLotListView(APIView):
    permission_classes = [IsAuthenticated]

    def get(self, request):

        admin = request.user.sunvalleyadmin
        names = LocalNames()
        list_crops = SunValleyCrops()

        qs = Lot.objects.filter(
            sunvalley=admin.sunvalley,
            is_trashed=True
        )

        return Response([
            {
                "lot_id": l.id,
                "crop": l.crop.name,
                "local_name": names.get(admin.sunvalley_id, l.crop_id, l.variety_id),
                "sunvalley_crop": list_crops.id(admin.sunvalley_id, l.crop_id, l.variety_id),
                "farmer": l.farmer.name,
                "remaining_quantity": l.remaining_quantity,
                "trashed_at": l.trashed_at
            }
            for l in qs
        ])
