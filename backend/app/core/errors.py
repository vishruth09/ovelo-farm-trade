from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm.exc import StaleDataError

from app.core.config import settings


class DomainError(Exception):
    status_code = 400
    code = "bad_request"

    def __init__(self, message: str, code: str | None = None, status_code: int | None = None):
        super().__init__(message)
        self.message = message
        if code:
            self.code = code
        if status_code:
            self.status_code = status_code


class NotFound(DomainError):
    status_code = 404
    code = "not_found"


class Forbidden(DomainError):
    status_code = 403
    code = "forbidden"


class Conflict(DomainError):
    status_code = 409
    code = "conflict"


class Unauthorized(DomainError):
    status_code = 401
    code = "unauthorized"


def register_error_handlers(app: FastAPI) -> None:
    @app.exception_handler(DomainError)
    async def _domain(_: Request, exc: DomainError):
        return JSONResponse(status_code=exc.status_code, content={"detail": exc.message, "code": exc.code})

    @app.exception_handler(StaleDataError)
    async def _stale(_: Request, __: StaleDataError):
        return JSONResponse(
            status_code=409,
            content={"detail": "This record was changed by someone else. Reload and try again.", "code": "stale"},
        )

    @app.exception_handler(IntegrityError)
    async def _integrity(_: Request, exc: IntegrityError):
        # Name the violated constraint (useful and safe); never echo raw SQL/values in production.
        constraint = getattr(getattr(exc.orig, "diag", None), "constraint_name", None)
        if settings.is_production:
            msg = f"conflicts with an existing record ({constraint})" if constraint else "conflicts with an existing record"
        else:
            msg = str(exc.orig).split("\n")[0] if exc.orig else "constraint violation"
        return JSONResponse(status_code=409, content={"detail": f"Data conflict: {msg}", "code": "integrity"})
