"""
Selling to a trader by the SunValley's local crop name.

The sale itself may send "sunvalley_crop" at the top instead of "crop" (sell by SunValley crop id): the
server takes "crop" from it and every trader line without its own "sunvalley_crop" sells that list crop.

A trader line of POST traders/settlements/ may send "sunvalley_crop": <id from the SunValley crop list>
instead of (or together with the same) "variety". The list crop fixes the exact stock group:

    SunValley crop list item  ->  crop master + variety   (e.g. "Njali poovan" -> Banana + Njali Poovan)

so the line sells only stock of that crop + variety (+ the grade sent), in auto and manual mode.

Nothing new is stored: the sale line keeps crop master (on the settlement), variety and grade as
before. The local name in the answers is looked up from the SunValley crop list when the answer is
built, so old sales show a local name too when their crop + variety is on the list, and old rows
are never changed.
"""
from django.utils.translation import gettext as _
from rest_framework import serializers

from crops.services.local_names import local_names_from
from sunvalley_secretary.models import SunValleyCrop


def resolve_sale_sunvalley_crop(sunvalley, attrs, instance=None):
    """
    Top-level "sunvalley_crop" of a sale (sell by SunValley crop id instead of crop id).
    Sets attrs["crop"] to its crop master and gives it to every trader line that has no own
    "sunvalley_crop". Without it, "crop" must be sent as before (old requests unchanged).
    """
    list_crop_id = attrs.pop("sunvalley_crop", None)
    if not list_crop_id:
        if attrs.get("crop") is None and instance is None:
            raise serializers.ValidationError(
                {"sunvalley_crop": [_("Send sunvalley_crop (id from your SunValley crop list), or crop.")]}
            )
        return attrs

    list_crop = (
        SunValleyCrop.objects.select_related("crop_master", "variety")
        .filter(pk=list_crop_id, sunvalley=sunvalley)
        .first()
    )
    if list_crop is None:
        raise serializers.ValidationError(
            {"sunvalley_crop": [_("Crop %(list_crop_id)s is not on your SunValley crop list.") % {"list_crop_id": list_crop_id}]}
        )
    sent_crop = attrs.get("crop")
    if sent_crop is not None and sent_crop.id != list_crop.crop_master_id:
        raise serializers.ValidationError(
            {"crop": [
                _("%(list_crop_display_name)s is %(list_crop_crop_master_name)s, but crop %(sent_crop_name)s was sent. Send only sunvalley_crop.") % {"list_crop_display_name": list_crop.translated_display_name, "list_crop_crop_master_name": list_crop.crop_master.translated_name, "sent_crop_name": sent_crop.translated_name}
            ]}
        )

    attrs["crop"] = list_crop.crop_master
    for line in attrs.get("traders") or []:
        if not line.get("sunvalley_crop"):
            line["sunvalley_crop"] = list_crop.id
    return attrs


def resolve_sunvalley_crop_lines(sunvalley, master_crop, traders_data):
    """
    For every trader line with "sunvalley_crop": check it and fill in "variety" from the list crop.
    Lines without "sunvalley_crop" are left exactly as they are (old behaviour).
    After this, line["sunvalley_crop"] is the SunValleyCrop object (or absent / None).
    """
    for line in traders_data:
        list_crop_id = line.get("sunvalley_crop")
        if not list_crop_id:
            continue

        list_crop = (
            SunValleyCrop.objects.select_related("crop_master", "variety")
            .filter(pk=list_crop_id, sunvalley=sunvalley)
            .first()
        )
        if list_crop is None:
            raise serializers.ValidationError(
                {"sunvalley_crop": [_("Crop %(list_crop_id)s is not on your SunValley crop list.") % {"list_crop_id": list_crop_id}]}
            )
        if master_crop is not None and list_crop.crop_master_id != master_crop.id:
            raise serializers.ValidationError(
                {"sunvalley_crop": [
                    _("%(list_crop_display_name)s is %(list_crop_crop_master_name)s, but this sale is for %(master_crop_name)s.") % {"list_crop_display_name": list_crop.translated_display_name, "list_crop_crop_master_name": list_crop.crop_master.translated_name, "master_crop_name": master_crop.translated_name}
                ]}
            )
        sent_variety = line.get("variety")
        if sent_variety is not None and sent_variety.id != list_crop.variety_id:
            raise serializers.ValidationError(
                {"variety": [_("Variety does not match %(list_crop_display_name)s. Send only sunvalley_crop.") % {"list_crop_display_name": list_crop.translated_display_name}]}
            )

        line["variety"] = list_crop.variety  # None for a list crop without variety
        line["sunvalley_crop"] = list_crop
    return traders_data


def check_lot_matches(lot, sunvalley, master_crop, list_crop, grade):
    """Manual mode with sunvalley_crop: the chosen lot must be that exact stock group."""
    if (
        lot.sunvalley_id != sunvalley.id
        or lot.crop_id != master_crop.id
        or lot.variety_id != list_crop.variety_id
        or lot.grade != grade
    ):
        raise serializers.ValidationError(
            _("Lot %(lot_id)s is not %(list_crop_display_name)s grade %(grade)s.") % {"lot_id": lot.id, "list_crop_display_name": list_crop.translated_display_name, "grade": grade}
        )


# ---- answers ---------------------------------------------------------------

def _list_crop_ids(context, sunvalley_id):
    """{(crop_master_id, variety_id): SunValleyCrop id} for one SunValley, loaded once per request."""
    cache = context.setdefault("_sunvalley_crop_ids", {}) if context is not None else {}
    if sunvalley_id not in cache:
        cache[sunvalley_id] = {
            (master, variety): pk
            for pk, master, variety in SunValleyCrop.objects.filter(sunvalley_id=sunvalley_id).values_list(
                "id", "crop_master_id", "variety_id"
            )
        }
    return cache[sunvalley_id]


def line_crop_details(trader_settlement, context):
    """master_crop, variety, sunvalley_crop and local_name of one sale line (read only)."""
    settlement = trader_settlement.settlement
    master = settlement.crop
    variety = trader_settlement.variety
    master_id = master.id if master else None
    variety_id = variety.id if variety else None
    return {
        "master_crop": {"id": master.id, "name": master.translated_name} if master else None,
        "variety": {"id": variety.id, "name": variety.translated_name} if variety else None,
        "sunvalley_crop": _list_crop_ids(context, settlement.sunvalley_id).get((master_id, variety_id)),
        "local_name": local_names_from(context).get(settlement.sunvalley_id, master_id, variety_id),
    }


def sale_crop_details(settlement, context):
    """
    sunvalley_crop, local_name and variety of a whole sale (read only), from its trader lines.
    One crop + variety in the sale -> that list crop; two or more -> sunvalley_crop and variety null,
    local_name lists the names.
    """
    master_id = settlement.crop_id
    keys = []
    for line in settlement.trader_settlements.select_related("variety").order_by("id"):
        key = (line.variety_id, line.variety.translated_name if line.variety else None)
        if key not in keys:
            keys.append(key)
    if not keys or master_id is None:
        return {"sunvalley_crop": None, "local_name": None, "variety": None}

    list_ids = _list_crop_ids(context, settlement.sunvalley_id)
    names = local_names_from(context)
    if len(keys) == 1:
        variety_id, variety_name = keys[0]
        return {
            "sunvalley_crop": list_ids.get((master_id, variety_id)),
            "local_name": names.get(settlement.sunvalley_id, master_id, variety_id),
            "variety": {"id": variety_id, "name": variety_name} if variety_id else None,
        }
    local = [names.get(settlement.sunvalley_id, master_id, v) for v, _unused in keys]
    return {
        "sunvalley_crop": None,
        "local_name": ", ".join(dict.fromkeys(n for n in local if n)) or None,
        "variety": None,
    }


def farmer_crop_details(farmer_settlement, context):
    """
    sunvalley_crop, local_name and crop_parts of one farmer's share in a sale (read only).

    Taken from the lots of this farmer that were sold in this sale, so it is right even when
    one farmer sold two local names in one sale. One crop part -> sunvalley_crop is its list crop id;
    two or more -> sunvalley_crop is null and local_name lists the names, e.g. "Nendran (local), Njali poovan".
    """
    from inventory.models import LotAllocation

    settlement = farmer_settlement.settlement
    cache = context.setdefault("_farmer_lot_parts", {}) if context is not None else {}
    if settlement.pk not in cache:
        parts = {}
        allocations = (
            LotAllocation.objects.filter(settlement_id=settlement.pk)
            .select_related("lot__crop", "lot__variety")
            .order_by("id")
        )
        for alloc in allocations:
            lot = alloc.lot
            key = (lot.farmer_id, lot.crop_id, lot.variety_id)
            part = parts.setdefault(key, {"lot": lot, "quantity": 0})
            part["quantity"] += alloc.quantity
        cache[settlement.pk] = parts

    list_ids = _list_crop_ids(context, settlement.sunvalley_id)
    names = local_names_from(context)
    crop_parts = []
    for (farmer_id, crop_id, variety_id), part in cache[settlement.pk].items():
        if farmer_id != farmer_settlement.farmer_id:
            continue
        lot = part["lot"]
        crop_parts.append({
            "master_crop": {"id": lot.crop.id, "name": lot.crop.name},
            "variety": {"id": lot.variety.id, "name": lot.variety.translated_name} if lot.variety else None,
            "sunvalley_crop": list_ids.get((crop_id, variety_id)),
            "local_name": names.get(settlement.sunvalley_id, crop_id, variety_id),
            "quantity": float(part["quantity"]),
        })

    local_names = [p["local_name"] for p in crop_parts if p["local_name"]]
    return {
        "sunvalley_crop": crop_parts[0]["sunvalley_crop"] if len(crop_parts) == 1 else None,
        "local_name": ", ".join(dict.fromkeys(local_names)) or None,
        "crop_parts": crop_parts,
    }
