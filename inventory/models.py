from django.db import models
from accounts.models import CustomUser
from sunvalley_secretary.models import SunValley
from crops.models import CropMaster, CropVariety, Crop




class StockEntry(models.Model):

    ENTRY_TYPE = (
        ("IN", "Stock In"),
        ("OUT", "Stock Out"),
    )

    sunvalley = models.ForeignKey(SunValley, on_delete=models.CASCADE)

    crop = models.ForeignKey(CropMaster, on_delete=models.CASCADE)
    # variety = models.CharField(max_length=100, null=True, blank=True)
    variety = models.ForeignKey(
        CropVariety,
        null=True,
        blank=True,
        on_delete=models.SET_NULL
        )
    grade = models.CharField(max_length=50)

    farmer = models.ForeignKey(CustomUser, null=True, blank=True, on_delete=models.SET_NULL)

    quantity = models.DecimalField(max_digits=12, decimal_places=2)

    entry_type = models.CharField(max_length=3, choices=ENTRY_TYPE)

    reference_id = models.CharField(max_length=100, null=True, blank=True)
    # link to HarvestCrop or Sale/Settlement

    date = models.DateField()

    created_at = models.DateTimeField(auto_now_add=True)
    
    
class Lot(models.Model):

    sunvalley = models.ForeignKey("sunvalley.SunValley", on_delete=models.CASCADE)

    farmer = models.ForeignKey(CustomUser, on_delete=models.CASCADE)

    crop = models.ForeignKey("crops.CropMaster", on_delete=models.CASCADE)

    # variety = models.CharField(max_length=100, null=True, blank=True)
    variety = models.ForeignKey(
    CropVariety,
    null=True,
    blank=True,
    on_delete=models.SET_NULL
)
    grade = models.CharField(max_length=50)

    total_quantity = models.DecimalField(max_digits=12, decimal_places=2)
    remaining_quantity = models.DecimalField(max_digits=12, decimal_places=2)

    arrival_date = models.DateField()

    harvest_crop = models.ForeignKey(
        "harvest.HarvestCrop",
        null=True,
        blank=True,
        on_delete=models.SET_NULL
    )
    
    arrival_time = models.TimeField(auto_now_add=True,null=True, blank=True)

    # ✅ STATUS FLAG
    is_closed = models.BooleanField(default=False)

    # OPTIONAL (auto close tracking)
    closed_at = models.DateTimeField(null=True, blank=True)
    is_trashed = models.BooleanField(default=False)

    trashed_at = models.DateTimeField(null=True, blank=True)

    trashed_by = models.ForeignKey(
        CustomUser,
        null=True,
        blank=True,
        on_delete=models.SET_NULL,
        related_name="trashed_lots"
    )

    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["arrival_date","arrival_time", "id"]
        
        
class LotAllocation(models.Model):

    lot = models.ForeignKey("inventory.Lot", on_delete=models.CASCADE)

    trader = models.ForeignKey("Traders.Trader", on_delete=models.CASCADE)

    settlement = models.ForeignKey("Traders.Settlement", on_delete=models.CASCADE)

    quantity = models.DecimalField(max_digits=12, decimal_places=2)

    price_per_kg = models.DecimalField(max_digits=10, decimal_places=2)

    created_at = models.DateTimeField(auto_now_add=True)