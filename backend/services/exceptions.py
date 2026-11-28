class NidanFlowServiceError(Exception):
    """Base exception for backend service and provider failures."""

    status_code: int = 500


class AudioValidationError(NidanFlowServiceError):
    status_code = 400


class ProviderNotConfiguredError(NidanFlowServiceError):
    status_code = 503


class ProviderAuthError(NidanFlowServiceError):
    status_code = 502


class ProviderRateLimitError(NidanFlowServiceError):
    status_code = 429


class ProviderTimeoutError(NidanFlowServiceError):
    status_code = 504


class ProviderResponseError(NidanFlowServiceError):
    status_code = 502
