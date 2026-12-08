"""
One-time move of old farmer crops (registered from the master list, before SunValley crop lists)
into the SunValley crop-list scheme.

    python manage.py link_old_crops            # dry run: shows what would change
    python manage.py link_old_crops --apply    # writes the changes

An old crop has sunvalley_crop = NULL and is_other_crop = False. For each one whose farmer has a SunValley:
* the SunValley list has the same crop + variety  -> linked to that list crop (sunvalley_crop set)
* otherwise                                   -> marked "Other" (is_other_crop = True); it then shows in
  the secretary's "Other" list, and is linked automatically when the secretary adds that crop to the list
  (or the farmer / secretary picks the list crop with PATCH {"sunvalley_crop": id}).

Only these two columns change. The crop's name, image and colour stay as they are, and old harvest
bookings, lots, sales, settlements and payments are not touched. Running it again changes nothing.
"""
from django.core.management.base import BaseCommand
from django.db import transaction

from crops.models import Crop
from sunvalley_secretary.models import SunValleyCrop


def plan_old_crops():
    """Return (to_link, to_other, no_sunvalley): lists of (crop, sunvalley_crop or None)."""
    old = (
        Crop.objects.filter(sunvalley_crop__isnull=True, is_other_crop=False)
        .select_related("created_by__farmer_profile__sunvalley", "master_crop", "variety")
        .order_by("created_by_id", "id")
    )
    list_crops = {
        (item.sunvalley_id, item.crop_master_id, item.variety_id): item
        for item in SunValleyCrop.objects.filter(is_active=True)
    }
    to_link, to_other, no_sunvalley = [], [], []
    for crop in old:
        profile = getattr(crop.created_by, "farmer_profile", None) if crop.created_by else None
        sunvalley_id = profile.sunvalley_id if profile else None
        if sunvalley_id is None:
            no_sunvalley.append((crop, None))
            continue
        match = list_crops.get((sunvalley_id, crop.master_crop_id, crop.variety_id))
        if match is not None:
            to_link.append((crop, match))
        else:
            to_other.append((crop, None))
    return to_link, to_other, no_sunvalley


def apply_plan(to_link, to_other):
    """.update() writes only the two columns, so Crop.save() does not rename or re-image anything."""
    with transaction.atomic():
        for crop, match in to_link:
            Crop.objects.filter(pk=crop.pk).update(sunvalley_crop=match, is_other_crop=False)
        Crop.objects.filter(pk__in=[crop.pk for crop, _ in to_other]).update(is_other_crop=True)


def describe(crop):
    farmer = crop.created_by
    who = f"{farmer.name} ({farmer.phone_number})" if farmer else "no farmer"
    master = crop.master_crop.name if crop.master_crop else "no crop"
    variety = crop.variety.name if crop.variety else "no variety"
    return f"#{crop.pk} {crop.crop_name!r} [{master} / {variety}] - {who}"


class Command(BaseCommand):
    help = "Link old farmer crops to their SunValley crop list, or mark them 'Other'. Dry run unless --apply."

    def add_arguments(self, parser):
        parser.add_argument("--apply", action="store_true", help="Write the changes (default: dry run).")

    def handle(self, *args, **options):
        to_link, to_other, no_sunvalley = plan_old_crops()

        for crop, match in to_link:
            self.stdout.write(f"LINK   {describe(crop)} -> {match.display_name} (list crop {match.pk})")
        for crop, _ in to_other:
            self.stdout.write(f"OTHER  {describe(crop)} (no exact crop + variety on the SunValley list)")
        for crop, _ in no_sunvalley:
            self.stdout.write(f"SKIP   {describe(crop)} (farmer has no SunValley)")

        summary = f"{len(to_link)} to link, {len(to_other)} to mark Other, {len(no_sunvalley)} skipped (no SunValley)"
        if not options["apply"]:
            self.stdout.write(self.style.WARNING(f"Dry run: {summary}. Nothing changed; run with --apply."))
            return
        apply_plan(to_link, to_other)
        self.stdout.write(self.style.SUCCESS(f"Done: {summary}."))
