"""
Shared test data for the recorded-response tests: one SunValley with a secretary, two farmers,
a crop with a variety, two lots of stock, a trader, and a second SunValley whose data must stay hidden.

Also freezes the clock, so "today", "this week" and auto timestamps are the same on every run.
"""
import datetime
from decimal import Decimal
from types import SimpleNamespace
from unittest.mock import patch

from django.utils import timezone

from accounts.models import CustomUser, FarmerProfile
from crops.models import Crop, CropMaster, CropVariety
from inventory.models import Lot, StockEntry
from Traders.models import Trader
from sunvalley_secretary.models import SunValley, SunValleyAdmin, SunValleyCrop

NOW = datetime.datetime(2026, 1, 20, 10, 0, tzinfo=datetime.timezone.utc)
DAY = datetime.date(2026, 1, 15)  # arrival / harvest / settlement date used in fixtures


def freeze_time(test, moment=NOW, tick=False):
    """
    Make django.utils.timezone.now() return `moment` for the rest of this test.
    tick=True: every call returns one second later than the previous one, so rows created one after
    another keep a stable created_at order (needed where lists sort by time and ids are random UUIDs).
    """
    if tick:
        import itertools

        seconds = itertools.count()
        patcher = patch("django.utils.timezone.now", side_effect=lambda: moment + datetime.timedelta(seconds=next(seconds)))
        patcher.start()
        test.addCleanup(patcher.stop)
        return
    patcher = patch("django.utils.timezone.now", return_value=moment)
    patcher.start()
    test.addCleanup(patcher.stop)


def block_network(test):
    """
    No test may reach the internet (weather, IFSC, SMS, AI). Any HTTP call through `requests`
    raises ConnectionError, so the code's own "service unavailable" path is what gets recorded.
    """
    import requests

    def refuse(*args, **kwargs):
        raise requests.ConnectionError("network disabled in tests")

    patcher = patch("requests.sessions.Session.request", side_effect=refuse)
    patcher.start()
    test.addCleanup(patcher.stop)


def memory_storage(test):
    """Uploaded files go to memory, never to DigitalOcean Spaces or the disk."""
    from django.test import override_settings

    override = override_settings(STORAGES={
        "default": {"BACKEND": "django.core.files.storage.InMemoryStorage"},
        "staticfiles": {"BACKEND": "django.contrib.staticfiles.storage.StaticFilesStorage"},
    })
    override.enable()
    test.addCleanup(override.disable)


def plan_excel(rows=((0, "Planting", "Plant suckers"), (10, "Vegetative", "Apply fertiliser"), (30, "Harvest", ""))):
    """A small crop-plan workbook (Day / Stage / Action), as an uploadable file."""
    import io

    from django.core.files.uploadedfile import SimpleUploadedFile
    from openpyxl import Workbook

    book = Workbook()
    sheet = book.active
    sheet.append(["Day", "Stage", "Action"])
    for row in rows:
        sheet.append(list(row))
    buffer = io.BytesIO()
    book.save(buffer)
    return SimpleUploadedFile(
        "plan.xlsx", buffer.getvalue(),
        content_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
    )


def make_user(phone, name, user_type, password="1111", **extra):
    return CustomUser.objects.create_user(
        phone_number=phone, password=password, name=name, user_type=user_type, is_verified=True, **extra
    )


def build_sunvalley_world():
    """Create the shared data set. Returns a namespace with every object."""
    w = SimpleNamespace()
    w.sunvalley = SunValley.objects.create(name="Snapshot SunValley")
    w.other_sunvalley = SunValley.objects.create(name="Other SunValley")

    w.admin = make_user("+919822000001", "Secretary", CustomUser.SUNVALLEY_ADMIN)
    SunValleyAdmin.objects.create(user=w.admin, sunvalley=w.sunvalley)
    w.other_admin = make_user("+919822000009", "Other Secretary", CustomUser.SUNVALLEY_ADMIN)
    SunValleyAdmin.objects.create(user=w.other_admin, sunvalley=w.other_sunvalley)

    w.farmer = make_user("+919822000002", "Farmer One", CustomUser.FARMER, password="2222")
    FarmerProfile.objects.create(user=w.farmer, sunvalley=w.sunvalley)
    w.farmer2 = make_user("+919822000003", "Farmer Two", CustomUser.FARMER, password="3333")
    FarmerProfile.objects.create(user=w.farmer2, sunvalley=w.sunvalley)

    w.master = CropMaster.objects.create(name="Banana")
    w.variety = CropVariety.objects.create(name="Nendran", crop_master=w.master)
    w.crop = Crop.objects.create(master_crop=w.master, created_by=w.farmer, crop_name="Banana")
    w.sunvalley_crop = SunValleyCrop.objects.create(
        sunvalley=w.sunvalley, crop_master=w.master, variety=w.variety, local_name="Nendran Vazha", added_by=w.admin
    )

    w.trader = Trader.objects.create(name="Trader One", phone_number="9822000100", company_name="T1 Co")
    w.trader.sunvalleys.add(w.sunvalley)

    # Grade A: 60 kg from farmer one (arrived first) and 40 kg from farmer two. Grade B: 25 kg Nendran.
    w.lots = []
    for farmer, qty, grade, variety in (
        (w.farmer, "60", "A", None),
        (w.farmer2, "40", "A", None),
        (w.farmer, "25", "B", w.variety),
    ):
        w.lots.append(
            Lot.objects.create(
                sunvalley=w.sunvalley, farmer=farmer, crop=w.master, grade=grade, variety=variety,
                total_quantity=Decimal(qty), remaining_quantity=Decimal(qty), arrival_date=DAY,
            )
        )
        StockEntry.objects.create(
            sunvalley=w.sunvalley, crop=w.master, grade=grade, variety=variety, farmer=farmer,
            quantity=Decimal(qty), entry_type="IN", date=DAY,
        )
    return w


def build_farm_world(w):
    """
    Add an organization (with an admin who manages farmer one), and for farmer one a farm with a
    zone, a sub-zone and a 60-day crop plan around NOW, plus to-dos. Coordinates are in Kerala.
    """
    import datetime as _dt

    from django.contrib.gis.geos import MultiPolygon, Polygon

    from crops.models import CropPlanRow, UserCropPlan
    from farmzone.models import Farm, SubZone, Zone
    from organizations.models import Organization, OrganizationAdminProfile
    from Todo_crop_plan.models import CropPlanTodo

    w.org = Organization.objects.create(name="Snapshot Org", code="SORG")
    w.org_admin = make_user("+919822000020", "Org Admin", CustomUser.ORGANIZATION_ADMIN)
    OrganizationAdminProfile.objects.create(user=w.org_admin, organization=w.org)
    w.farmer.organization = w.org
    w.farmer.save(update_fields=["organization"])

    square = ((76.30, 10.00), (76.31, 10.00), (76.31, 10.01), (76.30, 10.01), (76.30, 10.00))
    half = ((76.30, 10.00), (76.305, 10.00), (76.305, 10.01), (76.30, 10.01), (76.30, 10.00))
    quarter = ((76.30, 10.00), (76.305, 10.00), (76.305, 10.005), (76.30, 10.005), (76.30, 10.00))
    w.farm = Farm.objects.create(
        name="Riverside Farm", owner=w.farmer, ownership_type="owned",
        boundary=MultiPolygon(Polygon(square, srid=4326), srid=4326), address="Thrissur",
    )
    w.zone = Zone.objects.create(name="Zone 1", farm=w.farm, boundary=Polygon(half, srid=4326))
    w.zone.crops.add(w.crop)
    w.subzone = SubZone.objects.create(name="Sub 1", zone=w.zone, boundary=Polygon(quarter, srid=4326))
    w.subzone.crops.add(w.crop)

    start = (NOW - _dt.timedelta(days=20)).date()
    w.plan = UserCropPlan.objects.create(user=w.farmer, zone=w.zone, crop=w.crop, start_date=start)
    w.plan_rows = [
        CropPlanRow.objects.create(user_crop_plan=w.plan, date=start + _dt.timedelta(days=day), day=day,
                                   stage=stage, action=action)
        for day, stage, action in (
            (0, "Planting", "Plant suckers"), (15, "Vegetative", "Apply fertiliser"),
            (20, "Vegetative", "Weeding"), (25, "Flowering", "Prop the plants"), (60, "Harvest", "Harvest bunches"),
        )
    ]
    w.todos = [
        CropPlanTodo.objects.create(user=w.farmer, crop_plan_row=row, crop=w.crop, zone=w.zone,
                                    title=row.action, scheduled_date=row.date, todo_date=row.date)
        for row in w.plan_rows
    ]
    return w


def sell_through_api(client, w, quantity="80", price="50.00", grade="A"):
    """Create a settlement the way the secretary app does (client must be logged in as w.admin)."""
    return client.post(
        "/api/v1/traders/settlements/",
        {
            "crop": w.master.id,
            "settlement_date": str(DAY),
            "commission_percentage": "5.00",
            "traders": [{"trader": w.trader.id, "price_per_kg": price, "grade": grade, "quantity_sold": quantity}],
        },
        format="json",
    )


__all__ = ["NOW", "DAY", "freeze_time", "make_user", "build_sunvalley_world", "sell_through_api", "timezone"]
