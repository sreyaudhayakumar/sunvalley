# deputy/filters.py
import django_filters
from rest_framework import serializers
from rest_framework.exceptions import PermissionDenied

from harvest.models import Harvest



# ---------------------------------------------------
# 🔹 HARVEST LIST FILTER (DeputyHarvestListAPIView)
# ---------------------------------------------------
class HarvestFilter(django_filters.FilterSet):
    """Filters for DeputyHarvestListAPIView."""

    start_date = django_filters.DateFilter(field_name="harvest_date", lookup_expr="gte")
    end_date = django_filters.DateFilter(field_name="harvest_date", lookup_expr="lte")

    sunvalley_id = django_filters.NumberFilter(field_name="sunvalley_id")
    status = django_filters.ChoiceFilter(choices=Harvest.STATUS)
    farmer_id = django_filters.NumberFilter(field_name="farmer_id")

    
    class Meta:
        model = Harvest
        fields = []


