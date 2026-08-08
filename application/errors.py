"""Application errors carrying presentation-layer status semantics."""

class ApplicationError(Exception):
    status_code = 400
    code = "APPLICATION_ERROR"


class ConflictError(ApplicationError):
    status_code = 409
    code = "VERSION_CONFLICT"


class NotFoundError(ApplicationError):
    status_code = 404
    code = "NOT_FOUND"


class ForbiddenError(ApplicationError):
    status_code = 403
    code = "FORBIDDEN"


class ValidationError(ApplicationError):
    status_code = 400
    code = "VALIDATION_ERROR"


class LeaseLostError(ApplicationError):
    """The worker no longer owns an outbox lease; no facts may be committed."""

    status_code = 409
    code = "LEASE_LOST"


class FeatureDisabledError(ApplicationError):
    status_code = 404
    code = "FEATURE_DISABLED"


class FeatureNotReadyError(ApplicationError):
    status_code = 503
    code = "FEATURE_NOT_READY"


class ReadModelUnavailableError(ApplicationError):
    """A normalized read failed; callers must not fall back to stale caches."""

    status_code = 503
    code = "READ_MODEL_UNAVAILABLE"
