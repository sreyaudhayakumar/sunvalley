# HARVEST_KEYWORDS = [
#     "harvest",
#     "harvesting",
#     "picking",
#     "collection",
#     "maturity",
#     "ready",
#     "cutting",
#     "yield"
# ]

# def is_harvest_row(row):
#     stage = (row.stage or "").lower()
#     action = (row.action or "").lower()
#     return any(k in stage or k in action for k in HARVEST_KEYWORDS)


# ---------------------------------------------------
# 🔹 KEYWORDS USED TO IDENTIFY HARVEST STAGE/ACTIVITY
# ---------------------------------------------------
HARVEST_KEYWORDS = [
    "harvest",
    "harvesting",
    "picking",
    "collection",
    "maturity",
    "ready",
    "cutting",
    "yield"
]


# ---------------------------------------------------
# 🔹 CHECK IF A ROW REPRESENTS HARVEST ACTIVITY
# ---------------------------------------------------
def is_harvest_row(row):
    """
    Determines whether a given row corresponds to a harvest-related activity.

    Logic:
    - Convert stage and action fields to lowercase
    - Check if any harvest-related keyword exists in either field
    - Returns True if match found, else False
    """

    stage = (row.stage or "").lower()
    action = (row.action or "").lower()

    return any(
        keyword in stage or keyword in action
        for keyword in HARVEST_KEYWORDS
    )
