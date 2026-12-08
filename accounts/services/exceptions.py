"""
Errors raised by services. Views turn them into {"error": message} responses with
`status_code`, which matches the response format the apps already use.
"""
from rest_framework import status
from django.utils.translation import gettext_lazy


class ServiceError(Exception):
    status_code = status.HTTP_400_BAD_REQUEST
    default_message = gettext_lazy("Request could not be completed.")

    def __init__(self, message=None, *, status_code=None):
        super().__init__(message or self.default_message)
        if status_code is not None:
            self.status_code = status_code

    @property
    def message(self):
        return str(self)


class NotFound(ServiceError):
    status_code = status.HTTP_404_NOT_FOUND


class Forbidden(ServiceError):
    status_code = status.HTTP_403_FORBIDDEN


class SMSFailed(ServiceError):
    status_code = status.HTTP_500_INTERNAL_SERVER_ERROR
    default_message = gettext_lazy("Failed to send OTP.")
