"""
GET inventory/stock-summary/ (opening / received / sold / trashed / closing per period) and the
dashboard's total_stock = stock left.

World (common_testing.fixtures): on 2026-01-15 Banana grade A arrives 60 + 40 kg and grade B
Nendran 25 kg. The clock is frozen at 2026-01-20.
"""
import datetime
from decimal import Decimal

from django.test import TestCase
from rest_framework.test import APIClient

from common_testing.fixtures import DAY, build_sunvalley_world, freeze_time
from inventory.models import Lot

API = "/api/v1/inventory/"
SALE_DAY = datetime.date(2026, 1, 18)


def d(value):
    return Decimal(str(value))


class StockSummaryTests(TestCase):
    def setUp(self):
        freeze_time(self)
        self.w = build_sunvalley_world()
        self.client = APIClient()
        self.client.force_authenticate(self.w.admin)

    def sell(self, quantity, day=SALE_DAY, grade="A"):
        response = self.client.post(
            "/api/v1/traders/settlements/",
            {
                "crop": self.w.master.id,
                "settlement_date": str(day),
                "commission_percentage": "5.00",
                "traders": [{"trader": self.w.trader.id, "price_per_kg": "40.00", "grade": grade,
                             "quantity_sold": str(quantity)}],
            },
            format="json",
        )
        self.assertEqual(response.status_code, 201, response.content)

    def summary(self, **params):
        response = self.client.get(API + "stock-summary/", params)
        self.assertEqual(response.status_code, 200, response.content)
        return response.json()

    @staticmethod
    def by_label(body):
        return {period["label"]: period for period in body["results"]}

    @staticmethod
    def crop_row(period, grade):
        rows = [row for row in period["crops"] if row["grade"] == grade]
        return rows[0] if rows else None

    # ---- dashboard -------------------------------------------------------------------------
    def test_dashboard_total_stock_is_stock_left(self):
        self.sell(50)
        body = self.client.get(API + "dashboard/").json()
        row = next(r for r in body["results"] if r["grade"] == "A")
        self.assertEqual(d(row["received_stock"]), d(100))
        self.assertEqual(d(row["sold_stock"]), d(50))
        self.assertEqual(d(row["total_stock"]), d(50))
        self.assertEqual(d(row["available_stock"]), d(50))
        # the oldest lot was sold first: farmer one (60 kg) has 10 left, farmer two all 40
        farmers = {f["farmer_name"]: f for f in row["farmers"]}
        self.assertEqual(d(farmers["Farmer One"]["received"]), d(60))
        self.assertEqual(d(farmers["Farmer One"]["quantity"]), d(10))
        self.assertEqual(d(farmers["Farmer Two"]["quantity"]), d(40))

    # ---- daily -----------------------------------------------------------------------------
    def test_daily_sale_counted_on_sale_day(self):
        self.sell(50)
        days = self.by_label(self.summary(period="daily", date_from="2026-01-14", date_to="2026-01-20"))
        self.assertEqual(list(days), [f"2026-01-{n}" for n in range(20, 13, -1)])  # newest first

        self.assertEqual(days["2026-01-14"]["crops"], [])
        arrival = self.crop_row(days["2026-01-15"], "A")
        self.assertEqual((d(arrival["opening_stock"]), d(arrival["received_stock"]), d(arrival["sold_stock"]),
                          d(arrival["closing_stock"])), (d(0), d(100), d(0), d(100)))
        sale = self.crop_row(days["2026-01-18"], "A")
        self.assertEqual((d(sale["opening_stock"]), d(sale["received_stock"]), d(sale["sold_stock"]),
                          d(sale["closing_stock"])), (d(100), d(0), d(50), d(50)))
        self.assertEqual(d(self.crop_row(days["2026-01-20"], "A")["closing_stock"]), d(50))
        # totals add grade A and grade B (25 kg)
        self.assertEqual(d(days["2026-01-18"]["totals"]["closing_stock"]), d(75))

    def test_opening_equals_previous_closing(self):
        self.sell(30, day=datetime.date(2026, 1, 16))
        self.sell(20, day=datetime.date(2026, 1, 19))
        periods = list(reversed(self.summary(period="daily", date_from="2026-01-15", date_to="2026-01-20")["results"]))
        for before, after in zip(periods, periods[1:]):
            self.assertEqual(before["totals"]["closing_stock"], after["totals"]["opening_stock"])
        self.assertEqual(d(periods[-1]["totals"]["closing_stock"]), d(75))  # 125 - 50

    def test_opening_before_window(self):
        self.sell(50)
        days = self.summary(period="daily", date_from="2026-01-19", date_to="2026-01-19")["results"]
        row = self.crop_row(days[0], "A")
        self.assertEqual((d(row["opening_stock"]), d(row["sold_stock"]), d(row["closing_stock"])), (d(50), d(0), d(50)))

    def test_default_daily_window_is_30_days(self):
        body = self.summary()
        self.assertEqual(body["period"], "daily")
        self.assertEqual((body["date_from"], body["date_to"], body["count"]), ("2025-12-22", "2026-01-20", 30))

    # ---- weekly / monthly / yearly ---------------------------------------------------------
    def test_weekly(self):
        self.sell(50)
        body = self.summary(period="weekly")
        self.assertEqual(body["count"], 12)
        week = self.by_label(body)["2026-W03"]  # Mon 2026-01-12 .. Sun 2026-01-18
        self.assertEqual((week["period_start"], week["period_end"]), ("2026-01-12", "2026-01-18"))
        row = self.crop_row(week, "A")
        self.assertEqual((d(row["received_stock"]), d(row["sold_stock"]), d(row["closing_stock"])), (d(100), d(50), d(50)))

    def test_monthly_and_yearly(self):
        self.sell(50)
        self.sell(10, day=datetime.date(2026, 2, 3))  # a later month
        months = self.by_label(self.summary(period="monthly", date_from="2026-01-01", date_to="2026-02-28"))
        self.assertEqual(list(months), ["2026-02", "2026-01"])
        self.assertEqual(months["2026-01"]["period_end"], "2026-01-31")
        self.assertEqual(d(self.crop_row(months["2026-01"], "A")["closing_stock"]), d(50))
        feb = self.crop_row(months["2026-02"], "A")
        self.assertEqual((d(feb["opening_stock"]), d(feb["sold_stock"]), d(feb["closing_stock"])), (d(50), d(10), d(40)))

        years = self.summary(period="yearly")
        self.assertEqual([p["label"] for p in years["results"]], ["2026"])
        self.assertEqual(d(years["results"][0]["totals"]["received_stock"]), d(125))
        self.assertEqual(d(years["results"][0]["totals"]["sold_stock"]), d(60))

    # ---- trash, filters --------------------------------------------------------------------
    def test_trashed_lot(self):
        lot = self.w.lots[1]  # grade A, 40 kg
        self.assertEqual(self.client.post(API + f"lots/{lot.id}/trash/").status_code, 200)
        Lot.objects.filter(id=lot.id).update(trashed_at=datetime.datetime(2026, 1, 17, 6, 0, tzinfo=datetime.timezone.utc))
        days = self.by_label(self.summary(period="daily", date_from="2026-01-17", date_to="2026-01-17"))
        row = self.crop_row(days["2026-01-17"], "A")
        self.assertEqual((d(row["trashed_stock"]), d(row["closing_stock"])), (d(40), d(60)))
        dashboard = next(r for r in self.client.get(API + "dashboard/").json()["results"] if r["grade"] == "A")
        self.assertEqual(d(dashboard["total_stock"]), d(60))

    def test_filters(self):
        body = self.summary(period="monthly", grade="B")
        grades = {row["grade"] for period in body["results"] for row in period["crops"]}
        self.assertEqual(grades, {"B"})
        body = self.summary(period="monthly", sunvalley_crop=self.w.sunvalley_crop.id)
        rows = [row for period in body["results"] for row in period["crops"]]
        self.assertTrue(rows)
        self.assertTrue(all(row["variety"]["id"] == self.w.variety.id for row in rows))
        self.assertEqual(rows[0]["local_name"], "Nendran Vazha")

    def test_other_sunvalley_sees_nothing(self):
        self.client.force_authenticate(self.w.other_admin)
        body = self.summary(period="yearly")
        self.assertTrue(all(not period["crops"] for period in body["results"]))

    # ---- errors ----------------------------------------------------------------------------
    def test_bad_requests(self):
        for params in ({"period": "hourly"}, {"date_from": "15-01-2026"},
                       {"date_from": "2026-01-20", "date_to": "2026-01-10"},
                       {"date_from": "2020-01-01", "date_to": "2026-01-20"}):
            response = self.client.get(API + "stock-summary/", params)
            self.assertEqual(response.status_code, 400, params)
            self.assertIn("error", response.json())

    def test_dashboard_bad_date_is_400(self):
        response = self.client.get(API + "dashboard/?date=2026-10-05,%20?date_from=2026-12-01")
        self.assertEqual(response.status_code, 400)
        self.assertEqual(response.json(), {"error": "Dates must be in YYYY-MM-DD format."})
        self.assertEqual(self.client.get(API + "dashboard/", {"date_from": "2026-01-01", "date_to": "2026-01-31"}).status_code, 200)

    def test_only_sunvalley_admin(self):
        self.client.force_authenticate(self.w.farmer)
        self.assertEqual(self.client.get(API + "stock-summary/").status_code, 403)
        self.client.force_authenticate(None)
        self.assertEqual(self.client.get(API + "stock-summary/").status_code, 401)
