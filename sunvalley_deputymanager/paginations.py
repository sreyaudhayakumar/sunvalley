# from rest_framework.pagination import PageNumberPagination


# class DeputyPagination(PageNumberPagination):
#     """Standard pagination for all Deputy Manager list endpoints."""

#     page_size = 20
#     page_size_query_param = "page_size"
#     max_page_size = 100

from rest_framework.pagination import PageNumberPagination


class DeputyPagination(PageNumberPagination):
    """Standard pagination for all Deputy Manager list endpoints."""

    page_size = 20
    page_size_query_param = "page_size"
    max_page_size = 100

    @staticmethod
    def _force_https(url):
        # Server sits behind a proxy that forwards plain HTTP, so DRF builds
        # http:// links. Remove once the proxy sends X-Forwarded-Proto.
        if url and url.startswith("http://"):
            return "https://" + url[len("http://"):]
        return url

    def get_next_link(self):
        return self._force_https(super().get_next_link())

    def get_previous_link(self):
        return self._force_https(super().get_previous_link())