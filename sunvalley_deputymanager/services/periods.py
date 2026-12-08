"""
periods.py

Date-range and time-bucket helpers shared by every Deputy Manager
report (dashboard, commission, farmer payments, stock).
"""

from datetime import date, datetime, timedelta


# `period` query param: calendar periods run from the start of the
# current week/month/year up to today; rolling periods count back from
# today. weekly/monthly/yearly are aliases for the calendar variants.
PERIOD_ALIASES = {
    "weekly": "this_week",
    "monthly": "this_month",
    "yearly": "this_year",
}
ROLLING_PERIOD_DAYS = {
    "last_7_days": 7,
    "last_30_days": 30,
    "last_365_days": 365,
}
PERIOD_CHOICES = [
    "today", "this_week", "this_month", "this_year",
    *ROLLING_PERIOD_DAYS, *PERIOD_ALIASES,
]
GROUP_BY_CHOICES = ("day", "week", "month", "year")

# commission report `views` param -> bucket size
VIEW_GROUPING = {
    "daily": "day",
    "weekly": "week",
    "monthly": "month",
    "yearly": "year",
}


def resolve_period(period, today):
    """Return the (start, end) dates for a `period` value, or raise
    ValueError if it isn't one of PERIOD_CHOICES."""
    period = PERIOD_ALIASES.get(period, period)

    if period == "today":
        return today, today
    if period == "this_week":
        return today - timedelta(days=today.weekday()), today
    if period == "this_month":
        return today.replace(day=1), today
    if period == "this_year":
        return today.replace(month=1, day=1), today
    if period in ROLLING_PERIOD_DAYS:
        return today - timedelta(days=ROLLING_PERIOD_DAYS[period] - 1), today

    raise ValueError(period)


# =====================================================================
# Time buckets
# =====================================================================

def bucket_start(d, group_by):
    """First day of the day/week/month/year bucket containing `d`."""
    if group_by == "week":
        return d - timedelta(days=d.weekday())
    if group_by == "month":
        return d.replace(day=1)
    if group_by == "year":
        return d.replace(month=1, day=1)
    return d


def bucket_end(start, group_by):
    """Last day of the bucket starting on `start`."""
    if group_by == "week":
        return start + timedelta(days=6)
    if group_by == "month":
        next_month = (start.replace(day=28) + timedelta(days=4)).replace(day=1)
        return next_month - timedelta(days=1)
    if group_by == "year":
        return start.replace(month=12, day=31)
    return start


def bucket_label(start, group_by):
    if group_by == "week":
        end = bucket_end(start, group_by)
        return f"{start.strftime('%d-%b-%Y')} to {end.strftime('%d-%b-%Y')}"
    if group_by == "month":
        return start.strftime("%b-%Y")
    if group_by == "year":
        return start.strftime("%Y")
    return start.strftime("%d-%b-%Y")


def period_fields(start, group_by):
    """The `period` / `period_start` / `period_end` keys every timeline
    row starts with."""
    return {
        "period": bucket_label(start, group_by),
        "period_start": start.isoformat(),
        "period_end": bucket_end(start, group_by).isoformat(),
    }


# =====================================================================
# Range params (all raise ValueError with a user-facing message)
# =====================================================================

def parse_date(value, name):
    try:
        return datetime.strptime(str(value).strip(), "%Y-%m-%d").date()
    except ValueError:
        raise ValueError(f"{name} must be YYYY-MM-DD")


def parse_year(value):
    try:
        year = int(str(value).strip())
    except ValueError:
        raise ValueError("year must be a 4-digit year, e.g. 2026")
    if not 2000 <= year <= 2100:
        raise ValueError("year must be between 2000 and 2100")
    return year


def shift_year(d, years):
    try:
        return d.replace(year=d.year + years)
    except ValueError:  # 29 Feb -> 28 Feb
        return d.replace(year=d.year + years, day=28)


def resolve_range(qp, today):
    """
    (start, end) dates. Precedence: date > month > year > period;
    explicit start_date / end_date override the shortcut's bounds.
    (None, None) means all time.
    """
    if qp.get("date"):
        d = parse_date(qp["date"], "date")
        return d, d

    start = end = None

    if qp.get("month"):
        try:
            m = datetime.strptime(qp["month"].strip(), "%Y-%m").date()
        except ValueError:
            raise ValueError("month must be YYYY-MM")
        start, end = m, bucket_end(m, "month")

    elif qp.get("year"):
        y = parse_year(qp["year"])
        start, end = date(y, 1, 1), date(y, 12, 31)

    elif qp.get("period"):
        try:
            start, end = resolve_period(qp["period"].strip().lower(), today)
        except ValueError:
            raise ValueError(f"Invalid period. Allowed: {', '.join(PERIOD_CHOICES)}")

    if qp.get("start_date"):
        start = parse_date(qp["start_date"], "start_date")
    if qp.get("end_date"):
        end = parse_date(qp["end_date"], "end_date")

    if start and not end:
        end = today
    if start and end and start > end:
        raise ValueError("start_date cannot be after end_date")

    return start, end


def previous_range(start, end):
    """
    Range to compare against:
    single day        -> previous day
    Jan 1 .. same yr  -> same span last year   (year / year-to-date)
    1st .. same month -> same days of previous month (month / month-to-date)
    anything else     -> equal-length window just before
    """
    if start == end:
        prev = start - timedelta(days=1)
        return prev, prev, "previous_day"

    if start.month == 1 and start.day == 1 and end.year == start.year:
        return shift_year(start, -1), shift_year(end, -1), "previous_year"

    if start.day == 1 and (end.year, end.month) == (start.year, start.month):
        prev_last = start - timedelta(days=1)
        prev_start = prev_last.replace(day=1)
        prev_end = prev_start.replace(day=min(end.day, prev_last.day))
        return prev_start, prev_end, "previous_month"

    days = (end - start).days + 1
    prev_end = start - timedelta(days=1)
    return prev_end - timedelta(days=days - 1), prev_end, "previous_window"
