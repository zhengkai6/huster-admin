"""Lottery tool APIs for step 07."""
from __future__ import annotations

import base64
import binascii
import hashlib
import json
import secrets
from time import monotonic
from typing import Annotated, Literal

from fastapi import APIRouter, Depends, HTTPException, Path, Request
from fastapi.responses import Response
from pydantic import AfterValidator, Field, StrictBool, field_validator
from sqlalchemy import text
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.accounts import Body, Page, Size, append_audit
from app.db import ready_session
from app.events import _event_exists, _lock_event, _masked, _masked_name, _reply
from app.members import optional_text

Id = Annotated[int, Path(gt=0, le=2**63 - 1)]
MAX_BACKGROUND_BYTES = 5 * 1024 * 1024
LOTTERY_TOOL_TYPE = 'LOTTERY'
LOTTERY_TOOL_NAME = '抽奖工具'
DEFAULT_SCREEN_PATH = '/screen/{tool_id}'


def _tool_text(value: str, *, maximum: int = 120) -> str:
    text_value = optional_text(value, maximum=maximum)
    assert text_value is not None
    return text_value


def _request_key(value: str) -> str:
    if not isinstance(value, str):
        raise ValueError('request_key')
    value = value.strip()
    if not (8 <= len(value) <= 80):
        raise ValueError('request_key')
    if not all(ch.isascii() and (ch.isalnum() or ch in '-_') for ch in value):
        raise ValueError('request_key')
    return value


def _payload_hash(operator_id: int, tool_id: int, prize_id: int, count: int) -> str:
    payload = json.dumps({
        'operator_id': operator_id,
        'tool_id': tool_id,
        'prize_id': prize_id,
        'count': count
    }, sort_keys=True, separators=(',', ':')).encode('utf-8')
    return hashlib.sha256(payload).hexdigest()


def _decode_background(content_b64: str) -> tuple[bytes, str]:
    try:
        raw = base64.b64decode(content_b64.encode('ascii'), validate=True)
    except (ValueError, UnicodeEncodeError, binascii.Error):
        raise HTTPException(422) from None
    if len(raw) == 0 or len(raw) > MAX_BACKGROUND_BYTES:
        raise HTTPException(413)
    if raw.startswith(b'\x89PNG\r\n\x1a\n'):
        return raw, 'image/png'
    if raw[:3] == b'\xff\xd8\xff':
        return raw, 'image/jpeg'
    if raw[:4] == b'RIFF' and raw[8:12] == b'WEBP':
        return raw, 'image/webp'
    raise HTTPException(415)


def _background_asset(db: Session, asset_key: str | None):
    if not asset_key:
        return None
    row = db.execute(text("""SELECT asset_key, file_name, content_type, byte_size, sha256, created_at
        FROM lottery_background WHERE asset_key=:asset_key"""), {'asset_key': asset_key}).mappings().one_or_none()
    return dict(row) if row is not None else None


def _tool_base_query():
    return """SELECT
        t.id,
        t.event_id,
        t.tool_type,
        t.name,
        t.enabled,
        t.config_json,
        t.background_key,
        t.updated_at,
        e.name AS event_name,
        e.venue AS event_venue,
        e.timezone,
        e.status AS event_status,
        CASE
            WHEN e.status='CANCELLED' THEN 'CANCELLED'
            WHEN e.status='ENDED' THEN 'ENDED'
            WHEN e.status='PUBLISHED' AND now() >= e.end_at THEN 'ENDED'
            ELSE e.status
        END AS effective_status,
        (SELECT count(*) FROM lottery_prize p WHERE p.event_id=t.event_id AND p.tool_id=t.id) AS prize_total,
        (SELECT max(d.created_at) FROM lottery_draw d WHERE d.event_id=t.event_id AND d.tool_id=t.id) AS last_draw_at,
        (SELECT count(*) FROM lottery_winner w
            JOIN lottery_draw d ON d.id=w.draw_id AND d.event_id=w.event_id
            WHERE d.event_id=t.event_id AND d.tool_id=t.id AND w.revoked_at IS NULL) AS active_winners,
        (SELECT count(*) FROM event_checkin c
            WHERE c.event_id=t.event_id AND c.revoked_at IS NULL
            AND NOT EXISTS(
                SELECT 1 FROM lottery_winner w
                WHERE w.event_id=c.event_id AND w.checkin_id=c.id AND w.revoked_at IS NULL
            )) AS eligible_candidates
        FROM event_tool t
        JOIN event e ON e.id=t.event_id
        WHERE t.tool_type=:tool_type"""


def _tool_public(db: Session, tool_id: int):
    row = db.execute(text(_tool_base_query() + " AND t.id=:tool_id"), {
        'tool_id': tool_id,
        'tool_type': LOTTERY_TOOL_TYPE
    }).mappings().one_or_none()
    if row is None:
        raise HTTPException(404)
    config = row['config_json'] or {}
    background = _background_asset(db, row['background_key'])
    return {
        'id': row['id'],
        'event_id': row['event_id'],
        'tool_type': row['tool_type'],
        'name': row['name'],
        'enabled': row['enabled'],
        'updated_at': row['updated_at'],
        'screen_path': config.get('screen_path') or DEFAULT_SCREEN_PATH.format(tool_id=row['id']),
        'event_name': row['event_name'],
        'event_venue': row['event_venue'],
        'timezone': row['timezone'],
        'event_status': row['event_status'],
        'effective_status': row['effective_status'],
        'prize_total': row['prize_total'],
        'active_winners': row['active_winners'],
        'eligible_candidates': row['eligible_candidates'],
        'last_draw_at': row['last_draw_at'],
        'has_background': background is not None,
        'background_name': background['file_name'] if background else None,
        'background_updated_at': background['created_at'] if background else None,
        'background_digest': background['sha256'] if background else None
    }


def _tool_event_id(db: Session, tool_id: int) -> int:
    value = db.scalar(text("""SELECT event_id FROM event_tool
        WHERE id=:tool_id AND tool_type=:tool_type"""), {
            'tool_id': tool_id,
            'tool_type': LOTTERY_TOOL_TYPE
        })
    if value is None:
        raise HTTPException(404)
    return int(value)


def _lock_tool(db: Session, tool_id: int):
    row = db.execute(text("""SELECT id, event_id, tool_type, name, enabled, config_json, background_key, updated_at
        FROM event_tool
        WHERE id=:tool_id AND tool_type=:tool_type
        FOR UPDATE"""), {'tool_id': tool_id, 'tool_type': LOTTERY_TOOL_TYPE}).mappings().one_or_none()
    if row is None:
        raise HTTPException(404)
    return dict(row)


def _config_guard(event: dict):
    if event['effective_status'] in ('CANCELLED', 'ENDED'):
        raise HTTPException(409)


def _draw_guard(event: dict, tool: dict):
    if event['status'] != 'PUBLISHED' or event['effective_status'] != 'PUBLISHED':
        raise HTTPException(409)
    if not tool['enabled']:
        raise HTTPException(409)


def _lock_prize(db: Session, event_id: int, tool_id: int, prize_id: int):
    row = db.execute(text("""SELECT id, event_id, tool_id, name, description, quota, sort_no, updated_at
        FROM lottery_prize
        WHERE event_id=:event_id AND tool_id=:tool_id AND id=:prize_id
        FOR UPDATE"""), {
            'event_id': event_id,
            'tool_id': tool_id,
            'prize_id': prize_id
        }).mappings().one_or_none()
    if row is None:
        raise HTTPException(404)
    return dict(row)


def _prize_has_draw(db: Session, event_id: int, prize_id: int) -> bool:
    return bool(db.scalar(text("""SELECT EXISTS(
        SELECT 1 FROM lottery_draw WHERE event_id=:event_id AND prize_id=:prize_id
    )"""), {'event_id': event_id, 'prize_id': prize_id}))


def _prize_public_rows(db: Session, tool_id: int):
    event_id = _tool_event_id(db, tool_id)
    rows = db.execute(text("""WITH eligible AS (
        SELECT count(*) AS value
        FROM event_checkin c
        WHERE c.event_id=:event_id AND c.revoked_at IS NULL
        AND NOT EXISTS(
            SELECT 1 FROM lottery_winner w
            WHERE w.event_id=c.event_id AND w.checkin_id=c.id AND w.revoked_at IS NULL
        )
    )
    SELECT
        p.id, p.event_id, p.tool_id, p.name, p.description, p.quota, p.sort_no, p.updated_at,
        COALESCE((
            SELECT count(*) FROM lottery_winner w
            JOIN lottery_draw d ON d.id=w.draw_id AND d.event_id=w.event_id
            WHERE d.event_id=p.event_id AND d.prize_id=p.id AND w.revoked_at IS NULL
        ), 0) AS drawn_count,
        EXISTS(SELECT 1 FROM lottery_draw d WHERE d.event_id=p.event_id AND d.prize_id=p.id) AS frozen,
        (SELECT value FROM eligible) AS candidate_count
    FROM lottery_prize p
    WHERE p.event_id=:event_id AND p.tool_id=:tool_id
    ORDER BY p.sort_no, p.id"""), {'event_id': event_id, 'tool_id': tool_id}).mappings().all()
    items = []
    for row in rows:
        remaining = int(row['quota']) - int(row['drawn_count'])
        if row['drawn_count'] == 0:
            status = 'UNDRAWN'
        elif remaining > 0:
            status = 'PARTIAL'
        else:
            status = 'FULL'
        items.append({
            'id': row['id'],
            'event_id': row['event_id'],
            'tool_id': row['tool_id'],
            'name': row['name'],
            'description': row['description'],
            'quota': row['quota'],
            'sort_no': row['sort_no'],
            'updated_at': row['updated_at'],
            'drawn_count': row['drawn_count'],
            'remaining_count': remaining,
            'candidate_count': row['candidate_count'],
            'frozen': row['frozen'],
            'status': status
        })
    return items


def _draw_public(db: Session, draw_id: int):
    draw = db.execute(text("""SELECT
        d.id, d.event_id, d.tool_id, d.prize_id, d.operator_id, d.request_key,
        d.draw_count, d.candidate_count, d.created_at,
        p.name AS prize_name,
        a.username AS operator_username
    FROM lottery_draw d
    JOIN lottery_prize p ON p.id=d.prize_id AND p.event_id=d.event_id
    JOIN admin_user a ON a.id=d.operator_id
    WHERE d.id=:draw_id"""), {'draw_id': draw_id}).mappings().one()
    winners = db.execute(text("""SELECT
        w.id, w.event_id, w.draw_id, w.checkin_id, w.ordinal, w.revoked_at, w.revoke_reason,
        c.name, c.phone_norm
    FROM lottery_winner w
    JOIN event_checkin c ON c.id=w.checkin_id AND c.event_id=w.event_id
    WHERE w.draw_id=:draw_id
    ORDER BY w.ordinal, w.id"""), {'draw_id': draw_id}).mappings().all()
    return {
        'id': draw['id'],
        'event_id': draw['event_id'],
        'tool_id': draw['tool_id'],
        'prize_id': draw['prize_id'],
        'prize_name': draw['prize_name'],
        'operator_id': draw['operator_id'],
        'operator_username': draw['operator_username'],
        'request_key': draw['request_key'],
        'draw_count': draw['draw_count'],
        'candidate_count': draw['candidate_count'],
        'created_at': draw['created_at'],
        'winners': [{
            'id': row['id'],
            'checkin_id': row['checkin_id'],
            'ordinal': row['ordinal'],
            'name': row['name'],
            'phone_norm': row['phone_norm'],
            'revoked_at': row['revoked_at'],
            'revoke_reason': row['revoke_reason']
        } for row in winners]
    }


def _draw_screen(draw: dict):
    return {
        'id': draw['id'],
        'prize_id': draw['prize_id'],
        'prize_name': draw['prize_name'],
        'draw_count': draw['draw_count'],
        'candidate_count': draw['candidate_count'],
        'created_at': draw['created_at'],
        'winners': [{
            'id': row['id'],
            'ordinal': row['ordinal'],
            'name_masked': _masked_name(row['name']),
            'phone_masked': _masked(row['phone_norm']),
            'revoked_at': row['revoked_at']
        } for row in draw['winners']]
    }


def _results_public(db: Session, tool_id: int):
    tool = _tool_public(db, tool_id)
    draws = db.execute(text("""SELECT id
        FROM lottery_draw
        WHERE tool_id=:tool_id
        ORDER BY created_at DESC, id DESC
        LIMIT 20"""), {'tool_id': tool_id}).scalars().all()
    return {
        'tool': tool,
        'prizes': _prize_public_rows(db, tool_id),
        'draws': [_draw_public(db, int(draw_id)) for draw_id in draws]
    }


def _screen_public(db: Session, tool_id: int):
    data = _results_public(db, tool_id)
    return {
        'tool': data['tool'],
        'prizes': data['prizes'],
        'draws': [_draw_screen(draw) for draw in data['draws']]
    }


def _rate_limit_draw(request: Request, event_id: int, operator_id: int):
    store = getattr(request.app.state, 'lottery_rate_limits', None)
    if store is None:
        store = {}
        request.app.state.lottery_rate_limits = store
    now = monotonic()
    key = (event_id, operator_id)
    history = [stamp for stamp in store.get(key, []) if now - stamp < 60]
    if len(history) >= 20:
        raise HTTPException(429, headers={'Retry-After': '60'})
    history.append(now)
    store[key] = history
    if len(store) > 1024:
        request.app.state.lottery_rate_limits = {
            k: v for k, v in store.items() if v and now - v[-1] < 180
        }


def _write_with_conflict(db: Session, statement: str, params):
    try:
        return db.execute(text(statement), params)
    except IntegrityError as exc:
        if getattr(exc.orig, 'sqlstate', None) == '23505':
            db.rollback()
            raise HTTPException(409) from None
        raise


class LotteryToolBody(Body):
    name: Annotated[str, AfterValidator(_tool_text)] = LOTTERY_TOOL_NAME
    enabled: StrictBool = True


class LotteryBackgroundBody(Body):
    file_name: Annotated[str, AfterValidator(lambda value: _tool_text(value, maximum=120))]
    content_b64: Annotated[str, Field(min_length=8, max_length=MAX_BACKGROUND_BYTES * 2)]


class LotteryPrizeBody(Body):
    name: Annotated[str, AfterValidator(_tool_text)]
    description: str | None = None
    quota: Annotated[int, Field(gt=0, le=200)]
    sort_no: Annotated[int, Field(gt=0, le=999)]

    @field_validator('description')
    @classmethod
    def clean_description(cls, value: str | None):
        return optional_text(value, maximum=256)


class LotteryDrawBody(Body):
    prize_id: Annotated[int, Field(gt=0, le=2**63 - 1)]
    count: Annotated[int, Field(gt=0, le=50)]
    request_key: Annotated[str, AfterValidator(_request_key)]


class ReasonBody(Body):
    reason: Annotated[str, AfterValidator(lambda value: optional_text(value, maximum=256))]


def build_router(require_operator, require_operator_write, require_super_write=None):
    router = APIRouter()
    database = Depends(ready_session)
    reader = Depends(require_operator)
    writer = Depends(require_operator_write)
    super_writer = Depends(require_super_write or require_operator_write)

    @router.get('/events/{event_id}/lottery-tools', dependencies=[reader])
    def lottery_tools(request: Request, event_id: Id, db: Session = database):
        _event_exists(db, event_id)
        rows = db.execute(text(_tool_base_query() + " AND t.event_id=:event_id ORDER BY t.updated_at DESC, t.id DESC"), {
            'event_id': event_id,
            'tool_type': LOTTERY_TOOL_TYPE
        }).mappings().all()
        items = []
        for row in rows:
            background = _background_asset(db, row['background_key'])
            config = row['config_json'] or {}
            items.append({
                'id': row['id'],
                'event_id': row['event_id'],
                'tool_type': row['tool_type'],
                'name': row['name'],
                'enabled': row['enabled'],
                'updated_at': row['updated_at'],
                'screen_path': config.get('screen_path') or DEFAULT_SCREEN_PATH.format(tool_id=row['id']),
                'event_name': row['event_name'],
                'event_venue': row['event_venue'],
                'timezone': row['timezone'],
                'event_status': row['event_status'],
                'effective_status': row['effective_status'],
                'prize_total': row['prize_total'],
                'active_winners': row['active_winners'],
                'eligible_candidates': row['eligible_candidates'],
                'last_draw_at': row['last_draw_at'],
                'has_background': background is not None,
                'background_name': background['file_name'] if background else None,
                'background_updated_at': background['created_at'] if background else None,
                'background_digest': background['sha256'] if background else None
            })
        return _reply(request, items)

    @router.post('/events/{event_id}/lottery-tools', status_code=201)
    def create_lottery_tool(request: Request, event_id: Id, body: LotteryToolBody,
                            actor: int = writer, db: Session = database):
        event = _lock_event(db, event_id)
        _config_guard(event)
        tool_id = db.scalar(text("""INSERT INTO event_tool(event_id, tool_type, name, enabled, config_json)
            VALUES (:event_id, :tool_type, :name, :enabled, CAST(:config_json AS jsonb))
            RETURNING id"""), {
                'event_id': event_id,
                'tool_type': LOTTERY_TOOL_TYPE,
                'name': body.name,
                'enabled': body.enabled,
                'config_json': json.dumps({'screen_path': DEFAULT_SCREEN_PATH.format(tool_id='pending')})
            })
        config_json = json.dumps({'screen_path': DEFAULT_SCREEN_PATH.format(tool_id=tool_id)})
        db.execute(text("""UPDATE event_tool
            SET config_json=CAST(:config_json AS jsonb), updated_at=now()
            WHERE id=:tool_id"""), {'tool_id': tool_id, 'config_json': config_json})
        row = _tool_public(db, int(tool_id))
        append_audit(db, actor_id=actor, action='lottery_tool.create', target_type='event_tool',
                     target_id=tool_id, reason='create', request_id=request.state.request_id,
                     detail={'name': row['name'], 'enabled': row['enabled']})
        db.commit()
        return _reply(request, row)

    @router.patch('/tools/{tool_id}')
    def update_lottery_tool(request: Request, tool_id: Id, body: LotteryToolBody,
                            actor: int = writer, db: Session = database):
        event = _lock_event(db, _tool_event_id(db, tool_id))
        _config_guard(event)
        before = _lock_tool(db, tool_id)
        db.execute(text("""UPDATE event_tool
            SET name=:name, enabled=:enabled, updated_at=now()
            WHERE id=:tool_id"""), {'tool_id': tool_id, 'name': body.name, 'enabled': body.enabled})
        row = _tool_public(db, tool_id)
        append_audit(db, actor_id=actor, action='lottery_tool.edit', target_type='event_tool',
                     target_id=tool_id, reason='edit', request_id=request.state.request_id,
                     detail={'name': [before['name'], row['name']], 'enabled': [before['enabled'], row['enabled']]})
        db.commit()
        return _reply(request, row)

    @router.post('/tools/{tool_id}/background')
    def upload_lottery_background(request: Request, tool_id: Id, body: LotteryBackgroundBody,
                                  actor: int = writer, db: Session = database):
        event = _lock_event(db, _tool_event_id(db, tool_id))
        _config_guard(event)
        _lock_tool(db, tool_id)
        raw, content_type = _decode_background(body.content_b64)
        asset_key = secrets.token_hex(16)
        digest = hashlib.sha256(raw).hexdigest()
        db.execute(text("""INSERT INTO lottery_background
            (asset_key, event_id, tool_id, file_name, content_type, byte_size, sha256, content)
            VALUES (:asset_key, :event_id, :tool_id, :file_name, :content_type, :byte_size, :sha256, :content)"""), {
                'asset_key': asset_key,
                'event_id': event['id'],
                'tool_id': tool_id,
                'file_name': body.file_name,
                'content_type': content_type,
                'byte_size': len(raw),
                'sha256': digest,
                'content': raw
            })
        db.execute(text("""UPDATE event_tool
            SET background_key=:asset_key, updated_at=now()
            WHERE id=:tool_id"""), {'asset_key': asset_key, 'tool_id': tool_id})
        row = _tool_public(db, tool_id)
        append_audit(db, actor_id=actor, action='lottery_tool.upload_background', target_type='event_tool',
                     target_id=tool_id, reason='upload_background', request_id=request.state.request_id,
                     detail={'background_name': row['background_name'], 'background_digest': row['background_digest']})
        db.commit()
        return _reply(request, row)

    @router.get('/tools/{tool_id}/background', dependencies=[reader])
    def lottery_background(tool_id: Id, db: Session = database):
        tool = _tool_public(db, tool_id)
        if not tool['has_background']:
            raise HTTPException(404)
        row = db.execute(text("""SELECT content, content_type
            FROM lottery_background WHERE asset_key=:asset_key"""), {
                'asset_key': _lock_tool(db, tool_id)['background_key']
            }).mappings().one()
        return Response(content=row['content'], media_type=row['content_type'], headers={'Cache-Control': 'no-store'})

    @router.get('/tools/{tool_id}/prizes', dependencies=[reader])
    def lottery_prizes(request: Request, tool_id: Id, db: Session = database):
        _tool_public(db, tool_id)
        return _reply(request, _prize_public_rows(db, tool_id))

    @router.post('/tools/{tool_id}/prizes', status_code=201)
    def create_lottery_prize(request: Request, tool_id: Id, body: LotteryPrizeBody,
                             actor: int = writer, db: Session = database):
        event = _lock_event(db, _tool_event_id(db, tool_id))
        _config_guard(event)
        _lock_tool(db, tool_id)
        prize_id = _write_with_conflict(db, """INSERT INTO lottery_prize
            (event_id, tool_id, name, description, quota, sort_no)
            VALUES (:event_id, :tool_id, :name, :description, :quota, :sort_no)
            RETURNING id""", {
                'event_id': event['id'],
                'tool_id': tool_id,
                **body.model_dump()
            }).scalar_one()
        row = next(item for item in _prize_public_rows(db, tool_id) if int(item['id']) == int(prize_id))
        append_audit(db, actor_id=actor, action='lottery_prize.create', target_type='lottery_prize',
                     target_id=prize_id, reason='create', request_id=request.state.request_id,
                     detail={'name': row['name'], 'quota': row['quota'], 'sort_no': row['sort_no']})
        db.commit()
        return _reply(request, row)

    @router.patch('/tools/{tool_id}/prizes/{prize_id}')
    def update_lottery_prize(request: Request, tool_id: Id, prize_id: Id, body: LotteryPrizeBody,
                             actor: int = writer, db: Session = database):
        event = _lock_event(db, _tool_event_id(db, tool_id))
        _config_guard(event)
        before = _lock_prize(db, event['id'], tool_id, prize_id)
        if _prize_has_draw(db, event['id'], prize_id):
            raise HTTPException(409)
        _write_with_conflict(db, """UPDATE lottery_prize
            SET name=:name, description=:description, quota=:quota, sort_no=:sort_no, updated_at=now()
            WHERE event_id=:event_id AND tool_id=:tool_id AND id=:prize_id""", {
                'event_id': event['id'],
                'tool_id': tool_id,
                'prize_id': prize_id,
                **body.model_dump()
            })
        row = next(item for item in _prize_public_rows(db, tool_id) if int(item['id']) == int(prize_id))
        append_audit(db, actor_id=actor, action='lottery_prize.edit', target_type='lottery_prize',
                     target_id=prize_id, reason='edit', request_id=request.state.request_id,
                     detail={
                         'name': [before['name'], row['name']],
                         'quota': [before['quota'], row['quota']],
                         'sort_no': [before['sort_no'], row['sort_no']]
                     })
        db.commit()
        return _reply(request, row)

    @router.get('/tools/{tool_id}/results', dependencies=[reader])
    def lottery_results(request: Request, tool_id: Id, db: Session = database):
        return _reply(request, _results_public(db, tool_id))

    @router.get('/tools/{tool_id}/screen', dependencies=[reader])
    def lottery_screen(request: Request, tool_id: Id, db: Session = database):
        return _reply(request, _screen_public(db, tool_id))

    @router.post('/tools/{tool_id}/draw')
    def lottery_draw(request: Request, tool_id: Id, body: LotteryDrawBody,
                     actor: int = writer, db: Session = database):
        event = _lock_event(db, _tool_event_id(db, tool_id))
        tool = _lock_tool(db, tool_id)
        _draw_guard(event, tool)
        prize = _lock_prize(db, event['id'], tool_id, body.prize_id)
        payload_hash = _payload_hash(actor, tool_id, body.prize_id, body.count)
        existing = db.execute(text("""SELECT id, payload_hash
            FROM lottery_draw
            WHERE event_id=:event_id AND request_key=:request_key"""), {
                'event_id': event['id'],
                'request_key': body.request_key
            }).mappings().one_or_none()
        if existing is not None:
            if existing['payload_hash'] != payload_hash:
                raise HTTPException(409)
            db.commit()
            return _reply(request, _draw_public(db, existing['id']))
        _rate_limit_draw(request, event['id'], actor)
        remaining = prize['quota'] - db.scalar(text("""SELECT count(*)
            FROM lottery_winner w
            JOIN lottery_draw d ON d.id=w.draw_id AND d.event_id=w.event_id
            WHERE d.event_id=:event_id AND d.prize_id=:prize_id AND w.revoked_at IS NULL"""), {
                'event_id': event['id'],
                'prize_id': prize['id']
            })
        candidates = [dict(row) for row in db.execute(text("""SELECT c.id, c.name, c.phone_norm
            FROM event_checkin c
            WHERE c.event_id=:event_id AND c.revoked_at IS NULL
            AND NOT EXISTS(
                SELECT 1 FROM lottery_winner w
                WHERE w.event_id=c.event_id AND w.checkin_id=c.id AND w.revoked_at IS NULL
            )
            ORDER BY c.id"""), {'event_id': event['id']}).mappings().all()]
        candidate_count = len(candidates)
        if body.count > remaining or body.count > candidate_count:
            raise HTTPException(409)
        winners = secrets.SystemRandom().sample(candidates, body.count)
        try:
            draw_id = db.scalar(text("""INSERT INTO lottery_draw
                (event_id, tool_id, prize_id, operator_id, request_key, draw_count, candidate_count, payload_hash)
                VALUES (:event_id, :tool_id, :prize_id, :operator_id, :request_key, :draw_count, :candidate_count, :payload_hash)
                RETURNING id"""), {
                    'event_id': event['id'],
                    'tool_id': tool_id,
                    'prize_id': prize['id'],
                    'operator_id': actor,
                    'request_key': body.request_key,
                    'draw_count': body.count,
                    'candidate_count': candidate_count,
                    'payload_hash': payload_hash
                })
        except IntegrityError as exc:
            if getattr(exc.orig, 'sqlstate', None) != '23505':
                raise
            db.rollback()
            replay = db.execute(text("""SELECT id, payload_hash
                FROM lottery_draw
                WHERE event_id=:event_id AND request_key=:request_key"""), {
                    'event_id': event['id'],
                    'request_key': body.request_key
                }).mappings().one_or_none()
            if replay is None:
                raise HTTPException(409) from None
            if replay['payload_hash'] != payload_hash:
                raise HTTPException(409) from None
            return _reply(request, _draw_public(db, replay['id']))
        db.execute(text("""INSERT INTO lottery_winner(event_id, draw_id, checkin_id, ordinal)
            VALUES (:event_id, :draw_id, :checkin_id, :ordinal)"""), [{
                'event_id': event['id'],
                'draw_id': draw_id,
                'checkin_id': row['id'],
                'ordinal': index
            } for index, row in enumerate(winners, start=1)])
        result = _draw_public(db, int(draw_id))
        append_audit(db, actor_id=actor, action='lottery.draw', target_type='lottery_draw',
                     target_id=draw_id, reason='draw', request_id=request.state.request_id,
                     detail={
                         'tool_id': tool_id,
                         'prize_id': prize['id'],
                         'request_key': body.request_key,
                         'candidate_count': candidate_count,
                         'draw_count': body.count
                     })
        db.commit()
        return _reply(request, result)

    @router.post('/tools/{tool_id}/winners/{winner_id}/revoke')
    def revoke_lottery_winner(request: Request, tool_id: Id, winner_id: Id, body: ReasonBody,
                              actor: int = super_writer, db: Session = database):
        event = _lock_event(db, _tool_event_id(db, tool_id))
        _lock_tool(db, tool_id)
        row = db.execute(text("""SELECT
            w.id, w.event_id, w.draw_id, w.checkin_id, w.ordinal, w.revoked_at, w.revoke_reason,
            d.prize_id, d.request_key
        FROM lottery_winner w
        JOIN lottery_draw d ON d.id=w.draw_id AND d.event_id=w.event_id
        WHERE d.tool_id=:tool_id AND w.id=:winner_id
        FOR UPDATE OF w"""), {'tool_id': tool_id, 'winner_id': winner_id}).mappings().one_or_none()
        if row is None:
            raise HTTPException(404)
        before = dict(row)
        if before['revoked_at'] is not None:
            raise HTTPException(409)
        db.execute(text("""UPDATE lottery_winner
            SET revoked_at=now(), revoke_reason=:reason
            WHERE id=:winner_id"""), {'winner_id': winner_id, 'reason': body.reason})
        result = _draw_public(db, int(before['draw_id']))
        append_audit(db, actor_id=actor, action='lottery.revoke_winner', target_type='lottery_winner',
                     target_id=winner_id, reason=body.reason, request_id=request.state.request_id,
                     detail={
                         'checkin_id': before['checkin_id'],
                         'draw_id': before['draw_id'],
                         'prize_id': before['prize_id'],
                         'request_key': before['request_key'],
                         'revoked': [False, True]
                     })
        db.commit()
        return _reply(request, result)

    return router
