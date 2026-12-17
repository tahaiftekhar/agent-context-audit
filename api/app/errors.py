"""One error shape for every endpoint: {"error": {"code": "...", "message": "..."}}."""

from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from starlette.exceptions import HTTPException as StarletteHTTPException


class AppError(Exception):
    def __init__(self, status: int, code: str, message: str, headers: dict | None = None):
        super().__init__(message)
        self.status = status
        self.code = code
        self.message = message
        self.headers = headers


def error_body(code: str, message: str) -> dict:
    return {"error": {"code": code, "message": message}}


def install_error_handlers(app: FastAPI) -> None:
    @app.exception_handler(AppError)
    def handle_app_error(_request: Request, error: AppError) -> JSONResponse:
        return JSONResponse(
            error_body(error.code, error.message), error.status, headers=error.headers
        )

    @app.exception_handler(RequestValidationError)
    def handle_validation(_request: Request, _error: RequestValidationError) -> JSONResponse:
        # FastAPI's default response echoes the invalid input back. Ours does
        # not, so a mistyped secret can never be reflected in an error.
        return JSONResponse(error_body("invalid_request", "The request was not valid."), 422)

    @app.exception_handler(StarletteHTTPException)
    def handle_http(_request: Request, error: StarletteHTTPException) -> JSONResponse:
        code = "not_found" if error.status_code == 404 else "http_error"
        message = "Not found." if error.status_code == 404 else "Request failed."
        return JSONResponse(error_body(code, message), error.status_code)

    @app.exception_handler(Exception)
    def handle_unexpected(_request: Request, _error: Exception) -> JSONResponse:
        return JSONResponse(error_body("internal_error", "Something went wrong."), 500)
