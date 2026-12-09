"""Pagination helper shared by the Traders views."""
def _paginate(queryset, request, default_page_size=20, max_page_size=100):
    """
    Small manual paginator — page/page_size query params.
    Scoped to these new actions only; does not touch pagination on the
    existing /traders/ list endpoint.
    """
    try:
        page = int(request.query_params.get("page", 1))
    except (TypeError, ValueError):
        page = 1
 
    try:
        page_size = int(request.query_params.get("page_size", default_page_size))
    except (TypeError, ValueError):
        page_size = default_page_size
 
    page = max(page, 1)
    page_size = min(max(page_size, 1), max_page_size)
 
    total = queryset.count()
    start = (page - 1) * page_size
    end = start + page_size
 
    items = queryset[start:end]
 
    total_pages = (total + page_size - 1) // page_size if page_size else 0
 
    return items, {
        "count": total,
        "page": page,
        "page_size": page_size,
        "total_pages": total_pages,
        "has_next": page < total_pages,
        "has_previous": page > 1,
    }
