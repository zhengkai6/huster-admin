"""Event center and public check-in APIs."""
from __future__ import annotations

import base64
import binascii
import hashlib
import hmac
import json
import secrets
from datetime import datetime, timezone
from time import monotonic
from typing import Annotated, Literal
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from fastapi import APIRouter, Depends, HTTPException, Path, Query, Request, Response
from pydantic import AfterValidator, Field, StrictBool, field_validator, model_validator
from sqlalchemy import text
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.accounts import Body, Page, Size, append_audit
from app.db import ready_session
from app.members import member_name, normalize_phone, optional_text, simple_label, year_value

Id = Annotated[int, Path(gt=0, le=2**63 - 1)]
RefId = Annotated[int, Field(gt=0, le=2**63 - 1)]
EventStatusFilter = Annotated[Literal['draft', 'published', 'live', 'ended', 'cancelled', 'all'], Query()]
MatchStatus = Annotated[Literal['matched', 'unmatched', 'all'], Query()]
RowStatus = Annotated[Literal['active', 'deleted', 'all'], Query()]
CheckinStatusFilter = Annotated[Literal['active', 'revoked', 'all'], Query()]
EntryMethodFilter = Annotated[Literal['select', 'manual', 'import', 'walk_in', 'all'], Query()]
ENTRY_METHODS = ('SELECT', 'MANUAL', 'IMPORT', 'WALK_IN')
EVENT_STATUSES = ('DRAFT', 'PUBLISHED', 'ENDED', 'CANCELLED')
CHECKIN_TOOL_TYPE = 'CHECKIN_PUBLIC'
CHECKIN_TOOL_NAME = '现场签到二维码'
CHECKIN_COOKIE = '__Host-aems_checkin'
PRIVACY_NOTICE = '签到信息仅用于活动到场核验与会后对账，默认保留至活动复盘结束。若信息有误，请联系现场工作人员。'


def _reply(request, data):
    return {'data': data, 'error': None, 'request_id': request.state.request_id}


def _masked(value: str | None):
    if value is None or len(value) < 8:
        return value
    return f'{value[3:6]}****{value[-4:]}'


def _masked_name(value: str) -> str:
    value = value.strip()
    if len(value) <= 1:
        return value + '*'
    return value[:1] + '*' * (len(value) - 1)


def _audit_value(value):
    if isinstance(value, datetime):
        return value.isoformat()
    return value


def _token_digest(value: str) -> str:
    return hashlib.sha256(value.encode('utf-8')).hexdigest()


def _device_digest(request: Request) -> str:
    basis = '\0'.join([
        request.headers.get('user-agent', ''),
        request.headers.get('accept-language', ''),
        request.headers.get('sec-ch-ua-platform', '')
    ])
    return hashlib.sha256(basis.encode('utf-8')).hexdigest()


def _client_ip(request: Request) -> str:
    forwarded = request.headers.get('x-real-ip')
    if forwarded:
        return forwarded.strip()
    return request.client.host if request.client else 'unknown'


def _receipt_secret(event: dict) -> bytes:
    digest = event.get('token_digest')
    if not isinstance(digest, str) or len(digest) != 64:
        raise HTTPException(404)
    return digest.encode('ascii')


def _b64url_encode(raw: bytes) -> str:
    return base64.urlsafe_b64encode(raw).rstrip(b'=').decode('ascii')


def _b64url_decode(value: str) -> bytes:
    padding = '=' * (-len(value) % 4)
    return base64.urlsafe_b64decode((value + padding).encode('ascii'))


def _encode_receipt(event: dict, checkin: dict, request: Request) -> str:
    payload = {
        'event_id': checkin['event_id'],
        'checkin_id': checkin['id'],
        'receipt_version': checkin['receipt_version'],
        'token_version': event['token_version'],
        'device_digest': _device_digest(request),
        'exp': int(min(event['end_at'], event['token_expires_at']).timestamp())
    }
    body = json.dumps(payload, separators=(',', ':'), sort_keys=True).encode('utf-8')
    signature = hmac.new(_receipt_secret(event), body, hashlib.sha256).hexdigest()
    return f'{_b64url_encode(body)}.{signature}'


def _decode_receipt(event: dict, request: Request, value: str | None) -> dict | None:
    if not value or '.' not in value:
        return None
    token_body, token_signature = value.split('.', 1)
    try:
        body = _b64url_decode(token_body)
    except (ValueError, binascii.Error):  # type: ignore[name-defined]
        return None
    expected = hmac.new(_receipt_secret(event), body, hashlib.sha256).hexdigest()
    if not hmac.compare_digest(token_signature, expected):
        return None
    try:
        payload = json.loads(body)
    except json.JSONDecodeError:
        return None
    if not isinstance(payload, dict):
        return None
    required = {'event_id', 'checkin_id', 'receipt_version', 'token_version', 'device_digest', 'exp'}
    if not required <= set(payload):
        return None
    if payload['event_id'] != event['id'] or payload['token_version'] != event['token_version']:
        return None
    if payload['device_digest'] != _device_digest(request):
        return None
    if int(payload['exp']) < int(datetime.now(timezone.utc).timestamp()):
        return None
    return payload


def _set_receipt_cookie(response: Response, token: str, receipt: str) -> None:
    response.set_cookie(
        CHECKIN_COOKIE,
        receipt,
        path=f'/api/v1/public/checkin/{token}',
        secure=True,
        httponly=True,
        samesite='strict'
    )


def _clear_receipt_cookie(response: Response, token: str) -> None:
    response.delete_cookie(
        CHECKIN_COOKIE,
        path=f'/api/v1/public/checkin/{token}',
        secure=True,
        httponly=True,
        samesite='strict'
    )


def _no_store(response: Response) -> None:
    response.headers['Cache-Control'] = 'no-store'
    response.headers['Pragma'] = 'no-cache'


def _rate_limit_public_submit(request: Request, event_id: int, phone_norm: str) -> None:
    store = getattr(request.app.state, 'checkin_rate_limits', None)
    if store is None:
        store = {}
        request.app.state.checkin_rate_limits = store
    now = monotonic()
    phone_key = hashlib.sha256(phone_norm.encode('utf-8')).hexdigest()[:24]
    keys = [((event_id, _client_ip(request), '*'), 60), ((event_id, _client_ip(request), phone_key), 6)]
    for key, limit in keys:
        history = [stamp for stamp in store.get(key, []) if now - stamp < 60]
        if len(history) >= limit:
            raise HTTPException(429, headers={'Retry-After': '60'})
        history.append(now)
        store[key] = history
    if len(store) > 2048:
        request.app.state.checkin_rate_limits = {
            key: value for key, value in store.items() if value and now - value[-1] < 180
        }


def _zoned(value: datetime) -> datetime:
    if value.tzinfo is None or value.utcoffset() is None:
        raise ValueError('timezone')
    return value


def _timezone(value: str) -> str:
    name = simple_label(value)
    try:
        ZoneInfo(name)
    except ZoneInfoNotFoundError:
        raise ValueError('timezone') from None
    return name


def _event_text(value: str, *, maximum: int = 120) -> str:
    text_value = optional_text(value, maximum=maximum)
    assert text_value is not None
    return text_value


class QueryBody(Body):
    pass


class EventQuery(QueryBody):
    q: str | None = None
    status: EventStatusFilter = 'all'

    @field_validator('q')
    @classmethod
    def clean_q(cls, value: str | None):
        if value in (None, ''):
            return None
        return simple_label(value)


class EventBody(Body):
    name: Annotated[str, AfterValidator(_event_text)]
    venue: Annotated[str, AfterValidator(_event_text)]
    description: str | None = None
    timezone: Annotated[str, AfterValidator(_timezone)] = 'Asia/Shanghai'
    start_at: Annotated[datetime, AfterValidator(_zoned)]
    end_at: Annotated[datetime, AfterValidator(_zoned)]
    checkin_start: Annotated[datetime, AfterValidator(_zoned)]
    checkin_end: Annotated[datetime, AfterValidator(_zoned)]
    allow_walk_in: StrictBool = False

    @field_validator('description')
    @classmethod
    def clean_description(cls, value: str | None):
        return optional_text(value, maximum=1000)

    @model_validator(mode='after')
    def validate_windows(self):
        if self.start_at >= self.end_at:
            raise ValueError('window')
        if self.checkin_start >= self.checkin_end:
            raise ValueError('checkin_window')
        if self.checkin_end > self.end_at:
            raise ValueError('checkin_end')
        return self


class ReasonBody(Body):
    reason: Annotated[str, AfterValidator(lambda value: optional_text(value, maximum=256))]


class RegistrationQuery(QueryBody):
    match: MatchStatus = 'all'
    status: RowStatus = 'active'


class CheckinQuery(QueryBody):
    q: str | None = None
    match: MatchStatus = 'all'
    status: CheckinStatusFilter = 'active'
    entry: EntryMethodFilter = 'all'

    @field_validator('q')
    @classmethod
    def clean_q(cls, value: str | None):
        if value in (None, ''):
            return None
        return simple_label(value)


class RegistrationCreate(Body):
    name: Annotated[str, AfterValidator(member_name)]
    phone: Annotated[str, AfterValidator(normalize_phone)]
    major: str | None = None
    graduation_year: Annotated[int | None, AfterValidator(year_value)] = None
    entry_method: Literal['SELECT', 'MANUAL', 'IMPORT', 'WALK_IN']

    @field_validator('major')
    @classmethod
    def clean_major(cls, value: str | None):
        return optional_text(value, maximum=120)


class RegistrationEdit(Body):
    name: Annotated[str, AfterValidator(member_name)]
    phone: Annotated[str, AfterValidator(normalize_phone)]
    major: str | None = None
    graduation_year: Annotated[int | None, AfterValidator(year_value)] = None
    reason: Annotated[str, AfterValidator(lambda value: optional_text(value, maximum=256))]

    @field_validator('major')
    @classmethod
    def clean_major(cls, value: str | None):
        return optional_text(value, maximum=120)


class PublicCheckinBody(Body):
    name: Annotated[str, AfterValidator(member_name)]
    phone: Annotated[str, AfterValidator(normalize_phone)]
    major: str | None = None
    graduation_year: Annotated[int | None, AfterValidator(year_value)] = None

    @field_validator('major')
    @classmethod
    def clean_major(cls, value: str | None):
        return optional_text(value, maximum=120)


def _event_effective(alias: str = 'e'):
    return f"""CASE
        WHEN {alias}.status='CANCELLED' THEN 'CANCELLED'
        WHEN {alias}.status='ENDED' THEN 'ENDED'
        WHEN {alias}.status='PUBLISHED' AND now() >= {alias}.end_at THEN 'ENDED'
        ELSE {alias}.status
    END"""


def _event_counts(alias: str = 'e'):
    return f"""
        (SELECT count(*) FROM event_registration r WHERE r.event_id={alias}.id AND r.deleted_at IS NULL) AS registration_total,
        (SELECT count(*) FROM event_registration r WHERE r.event_id={alias}.id AND r.deleted_at IS NULL AND r.entry_method='WALK_IN') AS walk_in_total,
        (SELECT count(*) FROM event_checkin c WHERE c.event_id={alias}.id AND c.revoked_at IS NULL) AS valid_checkins,
        (SELECT count(*) FROM event_tool t WHERE t.event_id={alias}.id) AS tools_total
    """


def _event_public(db: Session, event_id: int):
    row = db.execute(text(f"""SELECT
        e.id, e.name, e.venue, e.description, e.timezone, e.start_at, e.end_at,
        e.checkin_start, e.checkin_end, e.status, {_event_effective()} AS effective_status,
        e.allow_walk_in, e.updated_at,
        (e.status='PUBLISHED' AND now() < e.end_at) AS is_writable,
        (e.status='PUBLISHED' AND now() >= e.checkin_start AND now() < e.checkin_end) AS is_checkin_open,
        {_event_counts()}
        FROM event e WHERE e.id=:id"""), {'id': event_id}).mappings().one()
    return dict(row)


def _lock_event(db: Session, event_id: int):
    row = db.execute(text(f"""SELECT
        e.id, e.name, e.venue, e.description, e.timezone, e.start_at, e.end_at,
        e.checkin_start, e.checkin_end, e.status, e.allow_walk_in, e.updated_at,
        {_event_effective()} AS effective_status
        FROM event e WHERE e.id=:id FOR UPDATE"""), {'id': event_id}).mappings().one_or_none()
    if row is None:
        raise HTTPException(404)
    return dict(row)


def _event_exists(db: Session, event_id: int):
    if not db.scalar(text('SELECT EXISTS(SELECT 1 FROM event WHERE id=:id)'), {'id': event_id}):
        raise HTTPException(404)


def _lock_registration(db: Session, event_id: int, registration_id: int):
    row = db.execute(text("""SELECT id, event_id, name, phone_norm, major, graduation_year,
        entry_method, deleted_at, updated_at
        FROM event_registration
        WHERE event_id=:event_id AND id=:id
        FOR UPDATE"""), {'event_id': event_id, 'id': registration_id}).mappings().one_or_none()
    if row is None:
        raise HTTPException(404)
    return dict(row)


def _event_write_guard(event: dict):
    if event['status'] != 'PUBLISHED' or event['effective_status'] != 'PUBLISHED':
        raise HTTPException(409)


def _event_edit_guard(event: dict):
    if event['status'] != 'DRAFT':
        raise HTTPException(409)


def _write_with_conflict(db: Session, statement: str, params: dict):
    try:
        return db.execute(text(statement), params)
    except IntegrityError as exc:
        if getattr(exc.orig, 'sqlstate', None) == '23505':
            db.rollback()
            raise HTTPException(409) from None
        raise


def _registration_current_match() -> str:
    return """
        COALESCE(match.member_name IS NOT NULL, false) AS matched,
        match.member_name,
        match.type_label,
        COALESCE(match.branches, '[]'::json) AS branches
    """


def _registration_source() -> str:
    return f"""FROM event_registration r
        LEFT JOIN LATERAL (
            SELECT m.name AS member_name, d.label AS type_label,
                COALESCE((
                    SELECT json_agg(json_build_object('id', b.id, 'name', b.name, 'enabled', b.enabled) ORDER BY b.name)
                    FROM member_branch mb JOIN branch b ON b.id=mb.branch_id
                    WHERE mb.member_id=m.id
                ), '[]'::json) AS branches
            FROM member m
            LEFT JOIN dict_item d ON d.id=m.type_id
            WHERE m.phone_norm=r.phone_norm AND m.enabled AND m.deleted_at IS NULL
            LIMIT 1
        ) match ON TRUE"""


def _registration_public(db: Session, event_id: int, registration_id: int):
    row = db.execute(text(f"""SELECT
        r.id, r.event_id, r.name, r.phone_norm, r.major, r.graduation_year,
        r.entry_method, r.deleted_at, r.updated_at, {_registration_current_match()}
        {_registration_source()}
        WHERE r.event_id=:event_id AND r.id=:id"""), {'event_id': event_id, 'id': registration_id}).mappings().one()
    return {
        'id': row['id'],
        'event_id': row['event_id'],
        'name': row['name'],
        'phone_norm': row['phone_norm'],
        'major': row['major'],
        'graduation_year': row['graduation_year'],
        'entry_method': row['entry_method'],
        'deleted_at': row['deleted_at'],
        'updated_at': row['updated_at'],
        'current_match': {
            'matched': row['matched'],
            'member_name': row['member_name'],
            'type_label': row['type_label'],
            'branches': row['branches'] or []
        }
    }


def _registration_detail(before: dict | None, after: dict):
    if before is None:
        return {
            'phone': _masked(after['phone_norm']),
            'entry_method': after['entry_method'],
            'deleted': False
        }
    diff = {}
    for key in ('name', 'major', 'graduation_year', 'entry_method'):
        if before[key] != after[key]:
            diff[key] = [before[key], after[key]]
    if before['deleted_at'] != after['deleted_at']:
        diff['deleted'] = [before['deleted_at'] is not None, after['deleted_at'] is not None]
    before_phone = _masked(before['phone_norm'])
    after_phone = _masked(after['phone_norm'])
    if before_phone != after_phone:
        diff['phone'] = [before_phone, after_phone]
    return diff


def _checkin_detail(before: dict | None, after: dict):
    current = {
        'phone': _masked(after['phone_norm']),
        'entry_method': after['entry_method'],
        'revoked': after['revoked_at'] is not None,
        'receipt_version': after['receipt_version']
    }
    if before is None:
        return current
    diff = {}
    for key in ('name', 'major', 'graduation_year', 'entry_method', 'checked_at', 'revoke_reason', 'receipt_version'):
        if before[key] != after[key]:
            diff[key] = [_audit_value(before[key]), _audit_value(after[key])]
    if (before['revoked_at'] is None) != (after['revoked_at'] is None):
        diff['revoked'] = [before['revoked_at'] is not None, after['revoked_at'] is not None]
    before_phone = _masked(before['phone_norm'])
    after_phone = _masked(after['phone_norm'])
    if before_phone != after_phone:
        diff['phone'] = [before_phone, after_phone]
    return diff


def _event_detail(before: dict | None, after: dict):
    if before is None:
        return {'status': after['status'], 'allow_walk_in': after['allow_walk_in']}
    return {
        key: [_audit_value(before[key]), _audit_value(after[key])]
        for key in (
            'name', 'venue', 'description', 'timezone', 'start_at', 'end_at',
            'checkin_start', 'checkin_end', 'status', 'allow_walk_in'
        )
        if before[key] != after[key]
    }


def _has_any_checkin(db: Session, event_id: int, registration_id: int):
    return bool(db.scalar(text("""SELECT EXISTS(
        SELECT 1 FROM event_checkin WHERE event_id=:event_id AND registration_id=:registration_id
    )"""), {'event_id': event_id, 'registration_id': registration_id}))


def _has_active_checkin(db: Session, event_id: int, registration_id: int):
    return bool(db.scalar(text("""SELECT EXISTS(
        SELECT 1 FROM event_checkin
        WHERE event_id=:event_id AND registration_id=:registration_id AND revoked_at IS NULL
    )"""), {'event_id': event_id, 'registration_id': registration_id}))


def _has_active_winner_for_checkin(db: Session, event_id: int, checkin_id: int):
    return bool(db.scalar(text("""SELECT EXISTS(
        SELECT 1 FROM lottery_winner
        WHERE event_id=:event_id AND checkin_id=:checkin_id AND revoked_at IS NULL
    )"""), {'event_id': event_id, 'checkin_id': checkin_id}))


def _entry_clause(value: str) -> str:
    return {
        'select': "r.entry_method='SELECT'",
        'manual': "r.entry_method='MANUAL'",
        'import': "r.entry_method='IMPORT'",
        'walk_in': "r.entry_method='WALK_IN'"
    }[value]


def _checkin_source(event_id: int, filters: CheckinQuery):
    where = ['c.event_id=:event_id']
    params: dict[str, object] = {'event_id': event_id}
    if filters.q is not None:
        where.append("(c.name ILIKE '%' || :q || '%' OR c.phone_norm LIKE '%' || :phone_q || '%')")
        params['q'] = filters.q
        params['phone_q'] = ''.join(ch for ch in filters.q if ch.isdigit())
    if filters.status == 'active':
        where.append('c.revoked_at IS NULL')
    elif filters.status == 'revoked':
        where.append('c.revoked_at IS NOT NULL')
    if filters.match == 'matched':
        where.append("""EXISTS(
            SELECT 1 FROM member m
            WHERE m.phone_norm=c.phone_norm AND m.enabled AND m.deleted_at IS NULL
        )""")
    elif filters.match == 'unmatched':
        where.append("""NOT EXISTS(
            SELECT 1 FROM member m
            WHERE m.phone_norm=c.phone_norm AND m.enabled AND m.deleted_at IS NULL
        )""")
    if filters.entry != 'all':
        where.append(_entry_clause(filters.entry))
    return ' AND '.join(where), params


def _checkin_public(db: Session, event_id: int, checkin_id: int):
    row = db.execute(text(f"""SELECT
        c.id, c.event_id, c.registration_id, c.name, c.phone_norm, c.major, c.graduation_year,
        c.checked_at, c.revoked_at, c.revoke_reason, c.receipt_version, r.entry_method,
        COALESCE(match.member_name IS NOT NULL, false) AS matched,
        match.member_name, match.type_label, COALESCE(match.branches, '[]'::json) AS branches
    FROM event_checkin c
    JOIN event_registration r ON r.id=c.registration_id AND r.event_id=c.event_id
    LEFT JOIN LATERAL (
        SELECT m.name AS member_name, d.label AS type_label,
            COALESCE((
                SELECT json_agg(json_build_object('id', b.id, 'name', b.name, 'enabled', b.enabled) ORDER BY b.name)
                FROM member_branch mb JOIN branch b ON b.id=mb.branch_id
                WHERE mb.member_id=m.id
            ), '[]'::json) AS branches
        FROM member m
        LEFT JOIN dict_item d ON d.id=m.type_id
        WHERE m.phone_norm=c.phone_norm AND m.enabled AND m.deleted_at IS NULL
        LIMIT 1
    ) match ON TRUE
    WHERE c.event_id=:event_id AND c.id=:id"""), {'event_id': event_id, 'id': checkin_id}).mappings().one()
    return {
        'id': row['id'],
        'event_id': row['event_id'],
        'registration_id': row['registration_id'],
        'name': row['name'],
        'phone_norm': row['phone_norm'],
        'major': row['major'],
        'graduation_year': row['graduation_year'],
        'entry_method': row['entry_method'],
        'checked_at': row['checked_at'],
        'revoked_at': row['revoked_at'],
        'revoke_reason': row['revoke_reason'],
        'receipt_version': row['receipt_version'],
        'current_match': {
            'matched': row['matched'],
            'member_name': row['member_name'],
            'type_label': row['type_label'],
            'branches': row['branches'] or []
        }
    }


def _lock_checkin(db: Session, event_id: int, checkin_id: int):
    row = db.execute(text("""SELECT c.id, c.event_id, c.registration_id, c.name, c.phone_norm, c.major,
        c.graduation_year, c.checked_at, c.revoked_at, c.revoke_reason, c.receipt_version,
        r.entry_method
    FROM event_checkin c
    JOIN event_registration r ON r.id=c.registration_id AND r.event_id=c.event_id
    WHERE c.event_id=:event_id AND c.id=:id
    FOR UPDATE"""), {'event_id': event_id, 'id': checkin_id}).mappings().one_or_none()
    if row is None:
        raise HTTPException(404)
    return dict(row)


def _tool_public(db: Session, event_id: int):
    row = db.execute(text(f"""SELECT
        e.id AS event_id,
        t.id AS tool_id,
        COALESCE(t.tool_type, :tool_type) AS tool_type,
        COALESCE(t.name, :tool_name) AS name,
        COALESCE(t.enabled, false) AS enabled,
        t.updated_at,
        t.config_json,
        e.token_digest IS NOT NULL AS has_token,
        e.token_version,
        e.token_expires_at,
        (e.status='PUBLISHED' AND now() >= e.checkin_start AND now() < e.checkin_end) AS is_open,
        e.allow_walk_in,
        (SELECT count(*) FROM event_checkin c WHERE c.event_id=e.id AND c.revoked_at IS NULL) AS valid_checkins,
        (SELECT count(*) FROM event_checkin c WHERE c.event_id=e.id AND c.revoked_at IS NOT NULL) AS revoked_checkins,
        (SELECT count(*) FROM event_checkin c
            JOIN event_registration r ON r.id=c.registration_id AND r.event_id=c.event_id
            WHERE c.event_id=e.id AND c.revoked_at IS NULL AND r.entry_method='WALK_IN') AS walk_in_checkins,
        (SELECT count(*) FROM event_checkin c
            WHERE c.event_id=e.id AND c.revoked_at IS NULL AND NOT EXISTS(
                SELECT 1 FROM member m WHERE m.phone_norm=c.phone_norm AND m.enabled AND m.deleted_at IS NULL
            )) AS pending_anomalies
    FROM event e
    LEFT JOIN LATERAL (
        SELECT id, tool_type, name, enabled, updated_at, config_json
        FROM event_tool
        WHERE event_id=e.id AND tool_type=:tool_type
        ORDER BY id DESC
        LIMIT 1
    ) t ON TRUE
    WHERE e.id=:event_id"""), {
        'event_id': event_id,
        'tool_type': CHECKIN_TOOL_TYPE,
        'tool_name': CHECKIN_TOOL_NAME
    }).mappings().one()
    config = row['config_json'] or {}
    return {
        'event_id': row['event_id'],
        'tool_id': row['tool_id'],
        'tool_type': row['tool_type'],
        'name': row['name'],
        'enabled': row['enabled'],
        'updated_at': row['updated_at'],
        'has_token': row['has_token'],
        'token_version': row['token_version'],
        'token_expires_at': row['token_expires_at'],
        'public_path': config.get('public_path'),
        'is_open': row['is_open'],
        'allow_walk_in': row['allow_walk_in'],
        'valid_checkins': row['valid_checkins'],
        'revoked_checkins': row['revoked_checkins'],
        'walk_in_checkins': row['walk_in_checkins'],
        'pending_anomalies': row['pending_anomalies']
    }


def _upsert_checkin_tool(db: Session, event_id: int, public_path: str):
    tool_id = db.scalar(text("""SELECT id FROM event_tool
        WHERE event_id=:event_id AND tool_type=:tool_type
        ORDER BY id DESC LIMIT 1
        FOR UPDATE"""), {'event_id': event_id, 'tool_type': CHECKIN_TOOL_TYPE})
    config = json.dumps({'public_path': public_path}, ensure_ascii=True)
    if tool_id is None:
        tool_id = db.scalar(text("""INSERT INTO event_tool(event_id, tool_type, name, enabled, config_json)
            VALUES (:event_id, :tool_type, :name, true, CAST(:config AS jsonb))
            RETURNING id"""), {
                'event_id': event_id,
                'tool_type': CHECKIN_TOOL_TYPE,
                'name': CHECKIN_TOOL_NAME,
                'config': config
            })
    else:
        db.execute(text("""UPDATE event_tool
            SET name=:name, enabled=true, config_json=CAST(:config AS jsonb), updated_at=now()
            WHERE id=:id"""), {'id': tool_id, 'name': CHECKIN_TOOL_NAME, 'config': config})
    return tool_id


def _public_event_by_digest(db: Session, digest: str, *, lock: bool = False):
    clause = 'FOR UPDATE' if lock else ''
    row = db.execute(text(f"""SELECT
        e.id, e.name, e.venue, e.description, e.timezone,
        e.start_at, e.end_at, e.checkin_start, e.checkin_end,
        e.status, {_event_effective()} AS effective_status,
        e.allow_walk_in, e.token_digest, e.token_version, e.token_expires_at,
        (e.status='PUBLISHED' AND now() >= e.checkin_start AND now() < e.checkin_end) AS is_checkin_open
        FROM event e
        WHERE e.token_digest=:digest {clause}"""), {'digest': digest}).mappings().one_or_none()
    if row is None:
        raise HTTPException(404)
    return dict(row)


def _checkin_window_guard(event: dict):
    if event['status'] != 'PUBLISHED' or event['effective_status'] != 'PUBLISHED':
        raise HTTPException(409)
    if event['token_expires_at'] is None or event['token_expires_at'] <= datetime.now(timezone.utc):
        raise HTTPException(404)
    if not event['is_checkin_open']:
        raise HTTPException(409)


def _receipt_summary(checkin: dict):
    return {
        'checkin_id': checkin['id'],
        'name_masked': _masked_name(checkin['name']),
        'phone_masked': _masked(checkin['phone_norm']),
        'checked_at': checkin['checked_at']
    }


def _current_receipt(request: Request, event: dict, db: Session):
    payload = _decode_receipt(event, request, request.cookies.get(CHECKIN_COOKIE))
    if payload is None:
        return None
    row = db.execute(text("""SELECT id, event_id, name, phone_norm, checked_at, revoked_at, receipt_version
        FROM event_checkin
        WHERE event_id=:event_id AND id=:id"""), {
            'event_id': event['id'],
            'id': payload['checkin_id']
        }).mappings().one_or_none()
    if row is None or row['revoked_at'] is not None or row['receipt_version'] != payload['receipt_version']:
        return None
    return _receipt_summary(dict(row))


def _public_payload(event: dict, receipt: dict | None):
    return {
        'event': {
            'id': event['id'],
            'name': event['name'],
            'venue': event['venue'],
            'description': event['description'],
            'timezone': event['timezone'],
            'start_at': event['start_at'],
            'end_at': event['end_at'],
            'checkin_start': event['checkin_start'],
            'checkin_end': event['checkin_end'],
            'status': event['status'],
            'effective_status': event['effective_status'],
            'allow_walk_in': event['allow_walk_in'],
            'is_checkin_open': event['is_checkin_open']
        },
        'can_submit': event['status'] == 'PUBLISHED' and event['effective_status'] == 'PUBLISHED' and event['is_checkin_open'],
        'privacy_notice': PRIVACY_NOTICE,
        'receipt': receipt
    }


def _list_events(db: Session, request: Request, filters: EventQuery, page: int, size: int):
    where = []
    params: dict[str, object] = {'size': size, 'skip': (page - 1) * size}
    effective = _event_effective()
    if filters.q is not None:
        where.append("(e.name ILIKE '%' || :q || '%' OR e.venue ILIKE '%' || :q || '%')")
        params['q'] = filters.q
    if filters.status != 'all':
        match filters.status:
            case 'draft':
                where.append("e.status='DRAFT'")
            case 'published':
                where.append("e.status='PUBLISHED'")
            case 'live':
                where.append("e.status='PUBLISHED' AND now() >= e.start_at AND now() < e.end_at")
            case 'ended':
                where.append(f"{effective}='ENDED'")
            case 'cancelled':
                where.append("e.status='CANCELLED'")
    clause = ' AND '.join(where) if where else 'TRUE'
    row = db.execute(text(f"""WITH source AS (
        SELECT e.id, e.name, e.venue, e.description, e.timezone, e.start_at, e.end_at,
            e.checkin_start, e.checkin_end, e.status, {effective} AS effective_status,
            e.allow_walk_in, e.updated_at,
            (e.status='PUBLISHED' AND now() < e.end_at) AS is_writable,
            {_event_counts()}
        FROM event e
        WHERE {clause}
    )
    SELECT
        (SELECT count(*) FROM source) AS total,
        ARRAY(SELECT row_to_json(p) FROM (
            SELECT * FROM source ORDER BY start_at DESC, id DESC LIMIT :size OFFSET :skip
        ) p) AS items"""), params).mappings().one()
    return _reply(request, {'items': row['items'] or [], 'page': page, 'size': size, 'total': row['total']})


def _list_registrations(db: Session, request: Request, event_id: int, filters: RegistrationQuery, page: int, size: int):
    where = ['r.event_id=:event_id']
    params: dict[str, object] = {'event_id': event_id, 'size': size, 'skip': (page - 1) * size}
    if filters.status == 'active':
        where.append('r.deleted_at IS NULL')
    elif filters.status == 'deleted':
        where.append('r.deleted_at IS NOT NULL')
    if filters.match == 'matched':
        where.append("""EXISTS(
            SELECT 1 FROM member m
            WHERE m.phone_norm=r.phone_norm AND m.enabled AND m.deleted_at IS NULL
        )""")
    elif filters.match == 'unmatched':
        where.append("""NOT EXISTS(
            SELECT 1 FROM member m
            WHERE m.phone_norm=r.phone_norm AND m.enabled AND m.deleted_at IS NULL
        )""")
    clause = ' AND '.join(where)
    row = db.execute(text(f"""WITH source AS (
        SELECT r.id, r.event_id, r.name, r.phone_norm, r.major, r.graduation_year,
            r.entry_method, r.deleted_at, r.updated_at, {_registration_current_match()}
        {_registration_source()}
        WHERE {clause}
    )
    SELECT
        (SELECT count(*) FROM source) AS total,
        ARRAY(SELECT row_to_json(p) FROM (
            SELECT * FROM source ORDER BY updated_at DESC, id DESC LIMIT :size OFFSET :skip
        ) p) AS items"""), params).mappings().one()
    items = [{
        'id': item['id'],
        'event_id': item['event_id'],
        'name': item['name'],
        'phone_norm': item['phone_norm'],
        'major': item['major'],
        'graduation_year': item['graduation_year'],
        'entry_method': item['entry_method'],
        'deleted_at': item['deleted_at'],
        'updated_at': item['updated_at'],
        'current_match': {
            'matched': item['matched'],
            'member_name': item['member_name'],
            'type_label': item['type_label'],
            'branches': item['branches'] or []
        }
    } for item in (row['items'] or [])]
    return _reply(request, {'items': items, 'page': page, 'size': size, 'total': row['total']})


def build_router(require_operator, require_operator_write):
    router = APIRouter()
    database = Depends(ready_session)
    reader = Depends(require_operator)
    writer = Depends(require_operator_write)

    @router.get('/event-center/overview', dependencies=[reader])
    def overview(request: Request, db: Session = database):
        row = db.execute(text(f"""SELECT
            (SELECT count(*) FROM event WHERE status='DRAFT') AS drafts_total,
            (SELECT count(*) FROM event WHERE status='PUBLISHED') AS published_total,
            (SELECT count(*) FROM event WHERE status='PUBLISHED' AND now() >= start_at AND now() < end_at) AS live_total,
            (SELECT count(*) FROM event e WHERE {_event_effective('e')}='ENDED') AS ended_total""")).mappings().one()
        return _reply(request, dict(row))

    @router.get('/events', dependencies=[reader])
    def events(request: Request, filters: Annotated[EventQuery, Depends()], page: Page = 1, size: Size = 20,
               db: Session = database):
        return _list_events(db, request, filters, page, size)

    @router.post('/events', status_code=201)
    def create_event(request: Request, body: EventBody, actor: int = writer, db: Session = database):
        _write_with_conflict(db, """INSERT INTO event
            (name, venue, description, timezone, start_at, end_at, checkin_start, checkin_end, allow_walk_in)
            VALUES (:name, :venue, :description, :timezone, :start_at, :end_at, :checkin_start, :checkin_end, :allow_walk_in)""",
            body.model_dump())
        event_id = db.scalar(text("""SELECT id FROM event
            WHERE name=:name AND start_at=:start_at ORDER BY id DESC LIMIT 1"""),
            {'name': body.name, 'start_at': body.start_at})
        row = _event_public(db, event_id)
        append_audit(db, actor_id=actor, action='event.create', target_type='event', target_id=event_id,
                     reason='create', request_id=request.state.request_id, detail=_event_detail(None, row))
        db.commit()
        return _reply(request, row)

    @router.patch('/events/{id}')
    def edit_event(request: Request, id: Id, body: EventBody, actor: int = writer, db: Session = database):
        before = _lock_event(db, id)
        _event_edit_guard(before)
        _write_with_conflict(db, """UPDATE event SET
            name=:name, venue=:venue, description=:description, timezone=:timezone,
            start_at=:start_at, end_at=:end_at, checkin_start=:checkin_start, checkin_end=:checkin_end,
            allow_walk_in=:allow_walk_in, updated_at=now()
            WHERE id=:id""", dict(body.model_dump(), id=id))
        row = _event_public(db, id)
        append_audit(db, actor_id=actor, action='event.edit', target_type='event', target_id=id,
                     reason='edit', request_id=request.state.request_id, detail=_event_detail(before, row))
        db.commit()
        return _reply(request, row)

    def _transition(request: Request, id: int, actor: int, db: Session, status: str, action: str, reason: str):
        before = _lock_event(db, id)
        if status == 'PUBLISHED':
            if before['status'] != 'DRAFT':
                raise HTTPException(409)
        elif status == 'ENDED':
            if before['effective_status'] != 'PUBLISHED':
                raise HTTPException(409)
        elif status == 'CANCELLED':
            if before['effective_status'] not in ('DRAFT', 'PUBLISHED'):
                raise HTTPException(409)
        _write_with_conflict(db, 'UPDATE event SET status=:status, updated_at=now() WHERE id=:id',
                             {'id': id, 'status': status})
        row = _event_public(db, id)
        append_audit(db, actor_id=actor, action='event.' + action, target_type='event', target_id=id,
                     reason=reason, request_id=request.state.request_id, detail=_event_detail(before, row))
        db.commit()
        return _reply(request, row)

    @router.post('/events/{id}/publish')
    def publish_event(request: Request, id: Id, body: ReasonBody, actor: int = writer, db: Session = database):
        return _transition(request, id, actor, db, 'PUBLISHED', 'publish', body.reason)

    @router.post('/events/{id}/finish')
    def finish_event(request: Request, id: Id, body: ReasonBody, actor: int = writer, db: Session = database):
        return _transition(request, id, actor, db, 'ENDED', 'finish', body.reason)

    @router.post('/events/{id}/cancel')
    def cancel_event(request: Request, id: Id, body: ReasonBody, actor: int = writer, db: Session = database):
        return _transition(request, id, actor, db, 'CANCELLED', 'cancel', body.reason)

    @router.get('/events/{id}', dependencies=[reader])
    def event_detail(request: Request, id: Id, db: Session = database):
        _event_exists(db, id)
        return _reply(request, _event_public(db, id))

    @router.get('/events/{id}/registrations', dependencies=[reader])
    def registrations(request: Request, id: Id, filters: Annotated[RegistrationQuery, Depends()],
                      page: Page = 1, size: Size = 20, db: Session = database):
        _event_exists(db, id)
        return _list_registrations(db, request, id, filters, page, size)

    @router.post('/events/{id}/registrations', status_code=201)
    def create_registration(request: Request, id: Id, body: RegistrationCreate,
                            actor: int = writer, db: Session = database):
        event = _lock_event(db, id)
        _event_write_guard(event)
        _write_with_conflict(db, """INSERT INTO event_registration
            (event_id, name, phone_norm, major, graduation_year, entry_method)
            VALUES (:event_id, :name, :phone, :major, :graduation_year, :entry_method)""",
            dict(body.model_dump(), event_id=id))
        registration_id = db.scalar(text("""SELECT id FROM event_registration
            WHERE event_id=:event_id AND phone_norm=:phone"""), {'event_id': id, 'phone': body.phone})
        row = _registration_public(db, id, registration_id)
        append_audit(db, actor_id=actor, action='registration.create', target_type='event_registration',
                     target_id=registration_id, reason='create', request_id=request.state.request_id,
                     detail=_registration_detail(None, row))
        db.commit()
        return _reply(request, row)

    @router.patch('/events/{event_id}/registrations/{id}')
    def edit_registration(request: Request, event_id: Id, id: RefId, body: RegistrationEdit,
                          actor: int = writer, db: Session = database):
        event = _lock_event(db, event_id)
        _event_write_guard(event)
        before = _lock_registration(db, event_id, id)
        if before['deleted_at'] is not None:
            raise HTTPException(409)
        if _has_any_checkin(db, event_id, id) and before['phone_norm'] != body.phone:
            raise HTTPException(409)
        _write_with_conflict(db, """UPDATE event_registration SET
            name=:name, phone_norm=:phone, major=:major, graduation_year=:graduation_year, updated_at=now()
            WHERE event_id=:event_id AND id=:id""",
            dict(body.model_dump(exclude={'reason'}), event_id=event_id, id=id))
        row = _registration_public(db, event_id, id)
        append_audit(db, actor_id=actor, action='registration.edit', target_type='event_registration',
                     target_id=id, reason=body.reason, request_id=request.state.request_id,
                     detail=_registration_detail(before, row))
        db.commit()
        return _reply(request, row)

    @router.delete('/events/{event_id}/registrations/{id}')
    def remove_registration(request: Request, event_id: Id, id: RefId, body: ReasonBody,
                            actor: int = writer, db: Session = database):
        event = _lock_event(db, event_id)
        _event_write_guard(event)
        before = _lock_registration(db, event_id, id)
        if before['deleted_at'] is not None:
            raise HTTPException(404)
        if _has_active_checkin(db, event_id, id):
            raise HTTPException(409)
        _write_with_conflict(db, """UPDATE event_registration
            SET deleted_at=now(), updated_at=now()
            WHERE event_id=:event_id AND id=:id""", {'event_id': event_id, 'id': id})
        row = _registration_public(db, event_id, id)
        append_audit(db, actor_id=actor, action='registration.remove', target_type='event_registration',
                     target_id=id, reason=body.reason, request_id=request.state.request_id,
                     detail=_registration_detail(before, row))
        db.commit()
        return _reply(request, row)

    @router.post('/events/{event_id}/registrations/{id}/restore')
    def restore_registration(request: Request, event_id: Id, id: RefId, body: ReasonBody,
                             actor: int = writer, db: Session = database):
        event = _lock_event(db, event_id)
        _event_write_guard(event)
        before = _lock_registration(db, event_id, id)
        if before['deleted_at'] is None:
            raise HTTPException(409)
        _write_with_conflict(db, """UPDATE event_registration
            SET deleted_at=NULL, updated_at=now()
            WHERE event_id=:event_id AND id=:id""", {'event_id': event_id, 'id': id})
        row = _registration_public(db, event_id, id)
        append_audit(db, actor_id=actor, action='registration.restore', target_type='event_registration',
                     target_id=id, reason=body.reason, request_id=request.state.request_id,
                     detail=_registration_detail(before, row))
        db.commit()
        return _reply(request, row)

    @router.get('/events/{id}/checkins', dependencies=[reader])
    def checkins(request: Request, id: Id, filters: Annotated[CheckinQuery, Depends()],
                 page: Page = 1, size: Size = 20, db: Session = database):
        _event_exists(db, id)
        clause, params = _checkin_source(id, filters)
        row = db.execute(text(f"""WITH source AS (
            SELECT c.id, c.registration_id, c.name, c.phone_norm, c.major, c.graduation_year,
                c.checked_at, c.revoked_at, c.revoke_reason, c.receipt_version, r.entry_method,
                COALESCE(match.member_name IS NOT NULL, false) AS matched,
                match.member_name, match.type_label, COALESCE(match.branches, '[]'::json) AS branches
            FROM event_checkin c
            JOIN event_registration r ON r.id=c.registration_id AND r.event_id=c.event_id
            LEFT JOIN LATERAL (
                SELECT m.name AS member_name, d.label AS type_label,
                    COALESCE((
                        SELECT json_agg(json_build_object('id', b.id, 'name', b.name, 'enabled', b.enabled) ORDER BY b.name)
                        FROM member_branch mb JOIN branch b ON b.id=mb.branch_id
                        WHERE mb.member_id=m.id
                    ), '[]'::json) AS branches
                FROM member m
                LEFT JOIN dict_item d ON d.id=m.type_id
                WHERE m.phone_norm=c.phone_norm AND m.enabled AND m.deleted_at IS NULL
                LIMIT 1
            ) match ON TRUE
            WHERE {clause}
        )
        SELECT
            (SELECT count(*) FROM source) AS total,
            ARRAY(SELECT row_to_json(p) FROM (
                SELECT * FROM source ORDER BY checked_at DESC, id DESC LIMIT :size OFFSET :skip
            ) p) AS items"""), dict(params, size=size, skip=(page - 1) * size)).mappings().one()
        items = [{
            'id': item['id'],
            'registration_id': item['registration_id'],
            'name': item['name'],
            'phone_norm': item['phone_norm'],
            'major': item['major'],
            'graduation_year': item['graduation_year'],
            'entry_method': item['entry_method'],
            'checked_at': item['checked_at'],
            'revoked_at': item['revoked_at'],
            'revoke_reason': item['revoke_reason'],
            'receipt_version': item['receipt_version'],
            'current_match': {
                'matched': item['matched'],
                'member_name': item['member_name'],
                'type_label': item['type_label'],
                'branches': item['branches'] or []
            }
        } for item in (row['items'] or [])]
        return _reply(request, {'items': items, 'page': page, 'size': size, 'total': row['total']})

    @router.post('/events/{event_id}/checkins/{id}/revoke')
    def revoke_checkin(request: Request, event_id: Id, id: RefId, body: ReasonBody,
                       actor: int = writer, db: Session = database):
        event = _lock_event(db, event_id)
        _event_write_guard(event)
        before = _lock_checkin(db, event_id, id)
        if before['revoked_at'] is not None:
            raise HTTPException(409)
        if _has_active_winner_for_checkin(db, event_id, id):
            raise HTTPException(409)
        db.execute(text("""UPDATE event_checkin
            SET revoked_at=now(), revoke_reason=:reason, receipt_version=receipt_version+1,
                device_digest=NULL
            WHERE event_id=:event_id AND id=:id"""), {'event_id': event_id, 'id': id, 'reason': body.reason})
        row = _checkin_public(db, event_id, id)
        append_audit(db, actor_id=actor, action='checkin.revoke', target_type='event_checkin',
                     target_id=id, reason=body.reason, request_id=request.state.request_id,
                     detail=_checkin_detail(before, row))
        db.commit()
        return _reply(request, row)

    @router.post('/events/{event_id}/checkins/{id}/resign')
    def resign_checkin(request: Request, event_id: Id, id: RefId, body: ReasonBody,
                       actor: int = writer, db: Session = database):
        event = _lock_event(db, event_id)
        _event_write_guard(event)
        if not db.scalar(text("""SELECT now() >= checkin_start AND now() < checkin_end
            FROM event WHERE id=:id"""), {'id': event_id}):
            raise HTTPException(409)
        before = _lock_checkin(db, event_id, id)
        if before['revoked_at'] is None:
            raise HTTPException(409)
        registration = _lock_registration(db, event_id, before['registration_id'])
        if registration['deleted_at'] is not None:
            raise HTTPException(409)
        db.execute(text("""UPDATE event_checkin
            SET name=:name, phone_norm=:phone_norm, major=:major, graduation_year=:graduation_year,
                checked_at=now(), revoked_at=NULL, revoke_reason=NULL,
                receipt_version=receipt_version+1, device_digest=NULL
            WHERE event_id=:event_id AND id=:id"""), {
                'event_id': event_id,
                'id': id,
                'name': registration['name'],
                'phone_norm': registration['phone_norm'],
                'major': registration['major'],
                'graduation_year': registration['graduation_year']
            })
        row = _checkin_public(db, event_id, id)
        append_audit(db, actor_id=actor, action='checkin.resign', target_type='event_checkin',
                     target_id=id, reason=body.reason, request_id=request.state.request_id,
                     detail=_checkin_detail(before, row))
        db.commit()
        return _reply(request, row)

    @router.get('/events/{id}/tools', dependencies=[reader])
    def tools(request: Request, id: Id, page: Page = 1, size: Size = 20, db: Session = database):
        _event_exists(db, id)
        row = db.execute(text("""WITH source AS (
            SELECT id, event_id, tool_type, name, enabled, updated_at
            FROM event_tool WHERE event_id=:event_id
        )
        SELECT
            (SELECT count(*) FROM source) AS total,
            ARRAY(SELECT row_to_json(p) FROM (
                SELECT * FROM source ORDER BY updated_at DESC, id DESC LIMIT :size OFFSET :skip
            ) p) AS items"""), {'event_id': id, 'size': size, 'skip': (page - 1) * size}).mappings().one()
        return _reply(request, {'items': row['items'] or [], 'page': page, 'size': size, 'total': row['total']})

    @router.get('/events/{id}/checkin-tool', dependencies=[reader])
    def checkin_tool(request: Request, id: Id, db: Session = database):
        _event_exists(db, id)
        return _reply(request, _tool_public(db, id))

    @router.post('/events/{id}/checkin-tool/rotate')
    def rotate_checkin_tool(request: Request, id: Id, actor: int = writer, db: Session = database):
        event = _lock_event(db, id)
        if event['effective_status'] == 'CANCELLED':
            raise HTTPException(409)
        before = _tool_public(db, id)
        token = secrets.token_urlsafe(32)
        public_path = f'/s/{token}'
        db.execute(text("""UPDATE event
            SET token_digest=:digest, token_version=token_version+1, token_expires_at=end_at, updated_at=now()
            WHERE id=:id"""), {'id': id, 'digest': _token_digest(token)})
        tool_id = _upsert_checkin_tool(db, id, public_path)
        after = _tool_public(db, id)
        append_audit(db, actor_id=actor, action='checkin.rotate_token', target_type='event_tool',
                     target_id=tool_id, reason='rotate', request_id=request.state.request_id,
                     detail={
                         'public_path': [before['public_path'], after['public_path']],
                         'token_version': [before['token_version'], after['token_version']],
                         'has_token': [before['has_token'], after['has_token']]
                     })
        db.commit()
        return _reply(request, after)

    @router.get('/public/checkin/{token}')
    def public_checkin_state(request: Request, response: Response, token: str, db: Session = database):
        _no_store(response)
        event = _public_event_by_digest(db, _token_digest(token))
        receipt = _current_receipt(request, event, db)
        if receipt is None:
            _clear_receipt_cookie(response, token)
        return _reply(request, _public_payload(event, receipt))

    @router.post('/public/checkin/{token}')
    def public_checkin_submit(request: Request, response: Response, token: str, body: PublicCheckinBody,
                              db: Session = database):
        _no_store(response)
        event = _public_event_by_digest(db, _token_digest(token), lock=True)
        _checkin_window_guard(event)
        _rate_limit_public_submit(request, event['id'], body.phone)
        registration = db.execute(text("""SELECT id, event_id, name, phone_norm, major, graduation_year,
            entry_method, deleted_at, updated_at
            FROM event_registration
            WHERE event_id=:event_id AND phone_norm=:phone
            ORDER BY id DESC
            LIMIT 1
            FOR UPDATE"""), {'event_id': event['id'], 'phone': body.phone}).mappings().one_or_none()
        if registration is None:
            if not event['allow_walk_in']:
                raise HTTPException(409)
            registration_id = db.scalar(text("""INSERT INTO event_registration
                (event_id, name, phone_norm, major, graduation_year, entry_method)
                VALUES (:event_id, :name, :phone, :major, :graduation_year, 'WALK_IN')
                RETURNING id"""), {
                    'event_id': event['id'],
                    'name': body.name,
                    'phone': body.phone,
                    'major': body.major,
                    'graduation_year': body.graduation_year
                })
            registration = _lock_registration(db, event['id'], registration_id)
            append_audit(db, actor_id=None, action='registration.create', target_type='event_registration',
                         target_id=registration_id, reason='walk_in', request_id=request.state.request_id,
                         detail=_registration_detail(None, _registration_public(db, event['id'], registration_id)))
        else:
            registration = dict(registration)
            if registration['deleted_at'] is not None:
                raise HTTPException(409)
            if registration['name'] != body.name:
                raise HTTPException(409)
            if registration['major'] != body.major or registration['graduation_year'] != body.graduation_year:
                raise HTTPException(409)
        existing = db.execute(text("""SELECT id, revoked_at FROM event_checkin
            WHERE event_id=:event_id AND registration_id=:registration_id
            FOR UPDATE"""), {'event_id': event['id'], 'registration_id': registration['id']}).mappings().one_or_none()
        if existing is not None:
            raise HTTPException(409)
        checkin_id = db.scalar(text("""INSERT INTO event_checkin
            (event_id, registration_id, name, phone_norm, major, graduation_year, device_digest)
            VALUES (:event_id, :registration_id, :name, :phone_norm, :major, :graduation_year, :device_digest)
            RETURNING id"""), {
                'event_id': event['id'],
                'registration_id': registration['id'],
                'name': registration['name'],
                'phone_norm': registration['phone_norm'],
                'major': registration['major'],
                'graduation_year': registration['graduation_year'],
                'device_digest': _device_digest(request)
            })
        checkin = _checkin_public(db, event['id'], checkin_id)
        append_audit(db, actor_id=None, action='checkin.public_submit', target_type='event_checkin',
                     target_id=checkin_id, reason='public_submit', request_id=request.state.request_id,
                     detail=_checkin_detail(None, checkin))
        receipt = _encode_receipt(event, checkin, request)
        _set_receipt_cookie(response, token, receipt)
        db.commit()
        return _reply(request, _public_payload(event, _receipt_summary(checkin)))

    return router
