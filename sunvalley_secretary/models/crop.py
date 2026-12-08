"""Crops the secretary approved for a SunValley; farmers register crops from this list."""
from django.db import models
from django.db.models import Q
from django.utils import translation

from accounts.models import CustomUser
from crops.models.translated import TRANSLATED_LANGUAGES


class SunValleyCrop(models.Model):
    sunvalley = models.ForeignKey("sunvalley.SunValley", on_delete=models.CASCADE, related_name="approved_crops")
    # PROTECT: deleting a master crop that a SunValley uses fails loudly instead of cascading.
    crop_master = models.ForeignKey("crops.CropMaster", on_delete=models.PROTECT, related_name="sunvalley_crops")
    variety = models.ForeignKey(
        "crops.CropVariety", on_delete=models.PROTECT, null=True, blank=True, related_name="sunvalley_crops"
    )
    local_name = models.CharField(
        max_length=255, blank=True, help_text="Name farmers know it by, e.g. 'Njali poovan'."
    )
    # The local name in each script. Filled automatically from the typed (Manglish) local name
    # (sunvalley_secretary.services.local_name_scripts); can be corrected by hand.
    local_name_ml = models.CharField("local name (Malayalam)", max_length=255, blank=True, default="")
    local_name_ta = models.CharField("local name (Tamil)", max_length=255, blank=True, default="")
    local_name_hi = models.CharField("local name (Hindi)", max_length=255, blank=True, default="")
    is_active = models.BooleanField(default=True)

    # ---- Nendran idiv / Nendrapazham: types of a main crop + how each is counted ----
    BUNCH = "bunch"
    WEIGHT = "weight"
    EITHER = "either"
    QUANTITY_MODES = (
        (BUNCH, "Bunches"),
        (WEIGHT, "Weight (kg)"),
        (EITHER, "Bunches or weight"),
    )
    parent = models.ForeignKey(
        "self",
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="types",
        help_text="'Type of': e.g. 'Nendran idiv' is a type of 'Nendran'. Farmers register only the main "
        "crop and pick the type when they book. Empty = a main crop.",
    )
    quantity_mode = models.CharField(
        max_length=10,
        choices=QUANTITY_MODES,
        blank=True,
        default="",
        help_text="'Counted by'. Empty = old rule: Banana by bunches, every other crop by kg "
        "(a type with no value follows its main crop).",
    )
    added_by = models.ForeignKey(CustomUser, on_delete=models.SET_NULL, null=True, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        constraints = [
            models.UniqueConstraint(
                fields=["sunvalley", "crop_master", "variety"],
                name="unique_sunvalley_crop_with_variety",
            ),
            # Postgres treats NULLs as distinct, so the constraint above would
            # allow two "Banana, no variety" rows. This one closes that gap.
            models.UniqueConstraint(
                fields=["sunvalley", "crop_master"],
                condition=Q(variety__isnull=True),
                name="unique_sunvalley_crop_without_variety",
            ),
        ]
        ordering = ["crop_master__name", "local_name"]

    def __str__(self):
        return f"{self.display_name} ({self.sunvalley.name})"

    @property
    def counted_by(self):
        """bunch / weight / either: own setting, else the main crop's, else Banana -> bunch, others -> weight."""
        if self.quantity_mode:
            return self.quantity_mode
        if self.parent_id and self.parent.quantity_mode:
            return self.parent.quantity_mode
        name = (self.crop_master.name or "").strip().lower() if self.crop_master_id else ""
        return self.BUNCH if name == "banana" else self.WEIGHT

    @property
    def display_name(self):
        """English / as typed. Stored and compared values use this; answers use translated_display_name."""
        if self.local_name:
            return self.local_name
        if self.variety_id:
            return f"{self.crop_master.name} - {self.variety.name}"
        return self.crop_master.name

    @property
    def translated_display_name(self):
        """
        The name in the active language. ml / ta / hi: the local name in that script, else the
        master crop (and variety) name in that language, else display_name. English: display_name.
        """
        return local_display_name(
            translation.get_language(),
            self.local_name,
            {lang: getattr(self, f"local_name_{lang}") for lang in TRANSLATED_LANGUAGES},
            self.crop_master,
            self.variety if self.variety_id else None,
        )


def local_display_name(language, local_name, scripts, master, variety=None):
    """Shared by SunValleyCrop.translated_display_name and LocalNames (which reads plain rows)."""
    language = (language or "en").split("-")[0]
    if language in TRANSLATED_LANGUAGES:
        if scripts.get(language):
            return scripts[language]
        master_name = getattr(master, f"name_{language}", "") if master else ""
        if master_name:
            variety_name = getattr(variety, f"name_{language}", "") if variety else ""
            # a variety without a translation: the master name alone, so no English shows
            return f"{master_name} - {variety_name}" if variety_name else master_name
    if local_name:
        return local_name
    if master is None:
        return ""
    return f"{master.name} - {variety.name}" if variety is not None else master.name
