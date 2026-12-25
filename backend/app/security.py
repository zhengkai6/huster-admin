"""Shared security primitives for the admin API."""

import hashlib
import math
import os
import secrets
from contextlib import contextmanager
from dataclasses import dataclass
from datetime import timedelta
from ipaddress import ip_address
from threading import Lock
from time import monotonic
from typing import Annotated
from urllib.parse import urlsplit

from argon2 import PasswordHasher, Type
from argon2.exceptions import InvalidHashError, VerificationError
from fastapi import APIRouter, Depends, HTTPException, Request, Response
from pydantic import AfterValidator, Field, SecretStr
from sqlalchemy import text
from sqlalchemy.orm import Session

from app.accounts import Body, Username, append_audit, revoke_sessions, valid_password
from app.db import ready_session


SESSION_COOKIE = '__Host-aems_session'
SESSION_LIFETIME = timedelta(hours=8)
SESSION_IDLE_TIMEOUT = timedelta(minutes=30)
_hasher = PasswordHasher(type=Type.ID)


def hash_password(password: str) -> str:
    return _hasher.hash(password)


def verify_password(password: str, encoded: str) -> bool:
    try:
        return _hasher.verify(encoded, password)
    except (InvalidHashError, VerificationError):
        return False


def new_session_token() -> str:
    return secrets.token_urlsafe(32)


def session_digest(token: str) -> str:
    return hashlib.sha256(token.encode('utf-8')).hexdigest()


def csrf_token(session_token: str) -> str:
    # Domain separation: the public CSRF value is not the DB lookup key.
    return hashlib.sha256(b'aems:csrf:v1\0' + session_token.encode('utf-8')).hexdigest()


def load_origins() -> frozenset[str]:
    origins = set()
    for entry in os.getenv('AEMS_ALLOWED_ORIGINS', '').split(','):
        origin = entry.strip()
        if not origin:
            continue
        url = urlsplit(origin)
        if (url.scheme not in {'http', 'https'} or not url.hostname or url.username is not None
                or '*' in origin or not origin.isascii() or any(c.isspace() for c in origin)
                or origin != f'{url.scheme}://{url.netloc}'):
            raise ValueError('AEMS_ALLOWED_ORIGINS requires exact HTTP(S) origins')
        origins.add(origin)
    return frozenset(origins)


def require_origin(request: Request) -> None:
    values = request.headers.getlist('origin')
    if len(values) != 1 or values[0] not in request.app.state.allowed_origins:
        raise HTTPException(403)


def require_csrf(request: Request, session_token: str) -> None:
    """Call after authenticating the session, for unsafe methods only."""
    require_origin(request)
    values = request.headers.getlist('x-csrf-token')
    if (len(values) != 1 or not values[0].isascii()
            or not secrets.compare_digest(values[0], csrf_token(session_token))):
        raise HTTPException(403)


def set_session_cookie(response: Response, token: str) -> None:
    response.set_cookie(SESSION_COOKIE, token, max_age=int(SESSION_LIFETIME.total_seconds()),
                        path='/', secure=True, httponly=True, samesite='strict')


def clear_session_cookie(response: Response) -> None:
    response.delete_cookie(SESSION_COOKIE, path='/', secure=True, httponly=True, samesite='strict')


@dataclass
class Bucket:
    failures: int = 0
    pending: int = 0
    until: float = 0
    touched: float = 0


class LoginBackoff:
    """Bounded, single-worker limiter. Reserve capacity before password verification."""

    def __init__(self):
        self.buckets = {}
        self.lock = Lock()
        self.next_cleanup = 0

    @contextmanager
    def attempt(self, username, address):
        now = monotonic()
        keys = [(('account', username), 5), (('ip', address), 20)]
        with self.lock:
            if now >= self.next_cleanup:
                self.buckets = {k: v for k, v in self.buckets.items()
                                if v.pending or now - v.touched < 900}
                self.next_cleanup = now + 30
            if len(self.buckets) + sum(k not in self.buckets for k, _ in keys) > 16384:
                raise HTTPException(429, headers={'Retry-After': '30'})
            entries = [(self.buckets.setdefault(k, Bucket()), limit) for k, limit in keys]
            for entry, limit in entries:
                if entry.until > now or entry.pending >= max(1, limit - entry.failures):
                    raise HTTPException(429, headers={'Retry-After': str(max(1, math.ceil(entry.until-now)))})
            for entry, _ in entries:
                entry.pending += 1
        failed = False
        try:
            yield
        except HTTPException as exc:
            failed = exc.status_code == 401
            raise
        finally:
            with self.lock:
                for entry, limit in entries:
                    entry.pending -= 1
                    entry.touched = monotonic()
                    if failed:
                        entry.failures = min(limit + 8, entry.failures + 1)
                        if entry.failures >= limit:
                            entry.until = entry.touched + min(300, 2 ** (entry.failures - limit + 1))


def gateway_ip(request):
    values = request.headers.getlist('x-real-ip')
    if not values:
        return request.client.host if request.client else 'unknown'
    try:
        if len(values) == 1 and '%' not in values[0]:
            addr = ip_address(values[0])
            return str(getattr(addr, 'ipv4_mapped', None) or addr)
    except ValueError:
        pass
    raise HTTPException(400)


class Login(Body):
    username: Username
    password: Annotated[SecretStr, Field(min_length=1, max_length=128)]


class ChangePassword(Body):
    old_password: Annotated[SecretStr, Field(min_length=1, max_length=128)]
    new_password: Annotated[SecretStr, AfterValidator(valid_password)]


router = APIRouter(prefix='/auth')
Database = Annotated[Session, Depends(ready_session)]
USER_FIELDS = ('id', 'username', 'role', 'must_change_password')
_DUMMY_HASH = hash_password(new_session_token())


def _reply(request, user, token):
    return {'request_id': request.state.request_id, 'error': None,
            'data': {'user': {k: user[k] for k in USER_FIELDS}, 'csrf_token': csrf_token(token)}}


def _issue(request, response, db, user):
    token = new_session_token()
    db.execute(text('''INSERT INTO admin_session(token_hash,admin_id,csrf_hash,expires_at)
        VALUES (:key,:uid,:csrf,now()+:lifetime)'''),
        dict(key=session_digest(token), uid=user['id'], csrf=session_digest(csrf_token(token)),
             lifetime=SESSION_LIFETIME))
    db.commit()
    set_session_cookie(response, token)
    return _reply(request, user, token)


@router.post('/login', dependencies=[Depends(require_origin)])
def login(request: Request, response: Response, body: Login, db: Database):
    previous = session_digest(request.cookies.get(SESSION_COOKIE, ''))
    with request.app.state.login_backoff.attempt(body.username, gateway_ip(request)):
        # Switching accounts can touch two owners. Account management locks SUPER first.
        owners = db.execute(text('''SELECT * FROM admin_user WHERE username=:name OR id=(
            SELECT admin_id FROM admin_session WHERE token_hash=:previous)
            ORDER BY (role='SUPER') DESC, id FOR UPDATE'''),
            dict(name=body.username, previous=previous)).mappings().all()
        user = next((row for row in owners if row['username'] == body.username), None)
        correct = verify_password(body.password.get_secret_value(), user['password_hash'] if user else _DUMMY_HASH)
        if not correct or not user or not user['enabled'] or user['deleted_at'] is not None:
            raise HTTPException(401)
        db.execute(text('DELETE FROM admin_session WHERE token_hash=:key'), {'key': previous})
        return _issue(request, response, db, user)


def _current(request, db, *, write=False, super_only=False):
    token = request.cookies.get(SESSION_COOKIE)
    if not token or len(token) != 43 or not token.isascii():
        raise HTTPException(401)
    params = dict(key=session_digest(token), idle=SESSION_IDLE_TIMEOUT,
                  csrf=session_digest(csrf_token(token)))
    # The subquery only discovers the owner. Re-check the session after taking its owner's lock.
    user = db.execute(text('''SELECT * FROM admin_user WHERE enabled AND deleted_at IS NULL
        AND id=(SELECT admin_id FROM admin_session WHERE token_hash=:key) FOR UPDATE'''),
        params).mappings().one_or_none()
    if not user:
        raise HTTPException(401)
    touched = db.execute(text('''UPDATE admin_session SET last_seen_at=statement_timestamp()
        WHERE token_hash=:key AND admin_id=:uid AND csrf_hash=:csrf
        AND expires_at>statement_timestamp() AND last_seen_at+:idle>statement_timestamp()
        RETURNING admin_id'''), dict(params, uid=user['id'])).scalar_one_or_none()
    if touched is None:
        raise HTTPException(401)
    if super_only and (user['role'] != 'SUPER' or user['must_change_password']):
        raise HTTPException(403)
    if write:
        require_csrf(request, token)
    return user, token


def require_operator(request: Request, db: Database):
    user, _ = _current(request, db)
    if user['must_change_password']:
        raise HTTPException(403)
    yield user['id']
    db.commit()


def require_operator_write(request: Request, db: Database):
    user, _ = _current(request, db, write=True)
    if user['must_change_password']:
        raise HTTPException(403)
    return user['id']  # The business handler commits together with its audit record.


def require_super(request: Request, db: Database):
    user, _ = _current(request, db, super_only=True)
    yield user['id']
    db.commit()  # Read handlers do not commit the idle-time refresh themselves.


def require_super_write(request: Request, db: Database):
    user, _ = _current(request, db, write=True, super_only=True)
    return user['id']  # The business handler owns this transaction.


@router.get('/me')
def me(request: Request, db: Database):
    user, token = _current(request, db)
    db.commit()
    return _reply(request, user, token)


@router.post('/change-password')
def change_password(request: Request, response: Response, body: ChangePassword, db: Database):
    user, _ = _current(request, db, write=True)
    old, new = body.old_password.get_secret_value(), body.new_password.get_secret_value()
    with request.app.state.login_backoff.attempt(user['username'], gateway_ip(request)):
        if not verify_password(old, user['password_hash']):
            raise HTTPException(401)
    if new == old:
        raise HTTPException(422)
    db.execute(text('UPDATE admin_user SET password_hash=:hash,must_change_password=false WHERE id=:id'),
               dict(hash=hash_password(new), id=user['id']))
    revoke_sessions(db, user['id'])
    append_audit(db, actor_id=user['id'], action='auth.change_password', target_type='admin_user',
                 target_id=user['id'], reason='change_password', request_id=request.state.request_id,
                 detail={'must_change_password': False})
    return _issue(request, response, db, dict(user, must_change_password=False))


@router.post('/logout')
def logout(request: Request, response: Response, db: Database):
    _, token = _current(request, db, write=True)
    db.execute(text('DELETE FROM admin_session WHERE token_hash=:key'), {'key': session_digest(token)})
    db.commit()
    clear_session_cookie(response)
    return {'request_id': request.state.request_id, 'error': None, 'data': None}
