class ServiceError(Exception):
    """Base class for all service-layer errors.

    Catch this in views/API layer to return a 400/409 response.
    """


class BatchTransitionError(ServiceError):
    """Raised when a requested state transition is not allowed.

    Example: trying to accept a batch that is not IN_TRANSIT.
    """


class BatchAlreadyProcessedError(ServiceError):
    """Raised when an action is attempted on a finalized batch (COMPLETED/REJECTED)."""
