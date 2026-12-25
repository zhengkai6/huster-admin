import logging
from contextlib import asynccontextmanager
from http import HTTPStatus
from secrets import token_hex
from time import monotonic

from fastapi import APIRouter, Depends, FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from sqlalchemy.exc import SQLAlchemyError
from starlette.exceptions import HTTPException

from app.db import make_engine, ready_session, release_head
from app.accounts import build_router
from app.members import build_router as build_member_router
from app.events import build_router as build_event_router
from app.lottery import build_router as build_lottery_router
from app.imports import build_router as build_import_router
from app.security import LoginBackoff, load_origins, require_super, require_super_write, router as auth_router
from app.security import require_operator, require_operator_write

logger = logging.getLogger('uvicorn.error')


@asynccontextmanager
async def lifespan(app: FastAPI):
    app.state.allowed_origins = load_origins()
    app.state.login_backoff = LoginBackoff()
    app.state.head = release_head()
    app.state.engine = make_engine()
    try:
        yield
    finally:
        app.state.engine.dispose()


app = FastAPI(title='AEMS', version='0.1.0', lifespan=lifespan)


@app.middleware('http')
async def trace(request: Request, call_next):
    request.state.request_id = token_hex(8)
    start = monotonic()
    response = await call_next(request)
    response.headers['X-Request-ID'] = request.state.request_id
    if request.url.path.startswith('/api/v1/auth/'):
        response.headers['Cache-Control'] = 'no-store'
    logger.info('request_id=%s route=%s status=%d duration_ms=%d', request.state.request_id,
                getattr(request.scope.get('route'), 'path', '<unmatched>'), response.status_code,
                (monotonic() - start) * 1000)
    return response


def failure(request, status, code, fields=None, headers=None):
    error = {'code': code, 'message': HTTPStatus(status).phrase}
    if fields is not None:
        error['fields'] = fields
    return JSONResponse({'data': None, 'error': error, 'request_id': request.state.request_id},
                        status_code=status, headers=headers)


@app.exception_handler(HTTPException)
async def http_error(request, exc):
    codes = {401: 'unauthorized', 403: 'forbidden', 404: 'not_found', 409: 'conflict',
             429: 'rate_limited', 503: 'unavailable'}
    return failure(request, exc.status_code, codes.get(exc.status_code, 'http_error'), headers=exc.headers)


@app.exception_handler(SQLAlchemyError)
async def database_error(request, exc):
    return failure(request, 503, 'unavailable')


@app.exception_handler(RequestValidationError)
async def validation_error(request, exc):
    fields = [{'loc': e['loc'], 'type': e['type']} for e in exc.errors()]
    return failure(request, 422, 'validation_error', fields)


def success(request, status):
    return {'data': {'status': status}, 'error': None, 'request_id': request.state.request_id}


health = APIRouter(prefix='/api/v1/health')
business = APIRouter(prefix='/api/v1', dependencies=[Depends(ready_session)])


@health.get('/live')
def live(request: Request):
    return success(request, 'live')


@health.get('/ready', dependencies=[Depends(ready_session)])
def ready(request: Request):
    return success(request, 'ready')


@business.get('/status')
def status(request: Request):
    return success(request, 'ok')


app.include_router(health)
business.include_router(auth_router)
business.include_router(build_router(require_super, require_super_write))
business.include_router(build_member_router(require_operator, require_operator_write))
business.include_router(build_event_router(require_operator, require_operator_write))
business.include_router(build_lottery_router(require_operator, require_operator_write, require_super_write))
business.include_router(build_import_router(require_operator, require_operator_write))
app.include_router(business)
