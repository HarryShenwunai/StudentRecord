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
