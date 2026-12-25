"""Account management. Mount only with the security dependencies described in 02-contract.md."""
import json
from typing import Annotated, Literal

from argon2 import PasswordHasher
from fastapi import APIRouter, Depends, HTTPException, Path, Query, Request
from pydantic import AfterValidator, BaseModel, ConfigDict, Field, SecretStr, StrictBool, model_validator
from sqlalchemy import text
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.db import ready_session

PUBLIC = 'id, username, role, enabled, must_change_password, deleted_at'
Username = Annotated[str, Field(pattern=r'^[a-z0-9_.-]{3,64}$')]
Id = Annotated[int, Path(gt=0, le=2**63-1)]
Page = Annotated[int, Query(ge=1, le=2**31-1)]
Size = Annotated[int, Query(ge=1, le=100)]
hasher = PasswordHasher()


def valid_password(secret: SecretStr):
    value = secret.get_secret_value()
    if not 12 <= len(value) <= 128 or len(set(value)) < 5 or value.casefold() in {
        'password1234', 'password12345', 'administrator', '123456789012', 'qwertyuiop123'
    }:
        raise ValueError('password policy')
    return secret


class Body(BaseModel):
    model_config = ConfigDict(extra='forbid')


class Reset(Body):
    password: Annotated[SecretStr, AfterValidator(valid_password)]


class Create(Reset):
    username: Username
    role: Literal['ASSISTANT'] = 'ASSISTANT'


class Edit(Body):
    username: Username | None = None
    enabled: StrictBool | None = None

    @model_validator(mode='after')
    def require_changes(self):
        if not self.model_fields_set or any(getattr(self, key) is None for key in self.model_fields_set):
            raise ValueError('non-null change required')
        return self


def append_audit(db, *, actor_id, action, target_type, target_id, reason, request_id, detail):
    """Caller supplies only redacted detail and owns the transaction."""
    db.execute(text('''INSERT INTO audit_log
        (actor_id, action, target_type, target_id, reason, request_id, detail_json)
        VALUES (:actor, :action, :kind, :target, :reason, :rid, CAST(:detail AS jsonb))'''),
        dict(actor=actor_id, action=action, kind=target_type, target=target_id,
             reason=reason, rid=request_id, detail=json.dumps(detail)))


def revoke_sessions(db, admin_id):
    db.execute(text('DELETE FROM admin_session WHERE admin_id=:id'), {'id': admin_id})


def _reply(request, data):
    return dict(data=data, error=None, request_id=request.state.request_id)


def _list(db, request, columns, source, order, page, size):
    # One statement so items and count use the same PostgreSQL snapshot, even past the last page.
    row = db.execute(text(f'''SELECT (SELECT count(*) FROM {source}) AS total,
        ARRAY(SELECT row_to_json(p) FROM (SELECT {columns} FROM {source}
        ORDER BY {order} LIMIT :size OFFSET :skip) p) AS items'''),
        dict(size=size, skip=(page-1)*size)).mappings().one()
    return _reply(request, dict(row, page=page, size=size))


def _write(db, statement, params):
    try:
        return dict(db.execute(text(statement + ' RETURNING ' + PUBLIC), params).mappings().one())
    except IntegrityError as exc:
        if getattr(exc.orig, 'sqlstate', None) == '23505':
            db.rollback()
            raise HTTPException(409) from None
        raise


def _assistant(db, id):
    row = db.execute(text(f'SELECT {PUBLIC} FROM admin_user WHERE id=:id AND deleted_at IS NULL FOR UPDATE'),
                     {'id': id}).mappings().one_or_none()
    if row is None:
        raise HTTPException(404)
    if row['role'] != 'ASSISTANT':
        raise HTTPException(403)
    return row


def _finish(db, request, actor, action, row, detail):
    append_audit(db, actor_id=actor, action='admin.' + action, target_type='admin_user',
                 target_id=row['id'], reason=action, request_id=request.state.request_id, detail=detail)
    db.commit()
    return _reply(request, row)


def build_router(require_super, require_super_write):
    router = APIRouter()
    database = Depends(ready_session)
    write = Depends(require_super_write)

    @router.get('/admins', dependencies=[Depends(require_super)])
    def admins(request: Request, page: Page = 1, size: Size = 20, db: Session = database):
        return _list(db, request, PUBLIC, 'admin_user WHERE deleted_at IS NULL', 'id', page, size)

    @router.get('/audit', dependencies=[Depends(require_super)])
    def audit(request: Request, page: Page = 1, size: Size = 20, db: Session = database):
        return _list(db, request, 'id,actor_id,action,target_type,target_id,reason,request_id,detail_json,created_at',
                     'audit_log', 'id DESC', page, size)

    @router.post('/admins', status_code=201)
    def create(request: Request, body: Create, actor: int = write, db: Session = database):
        row = _write(db, 'INSERT INTO admin_user(username,password_hash) VALUES (:name,:hash)',
                     dict(name=body.username, hash=hasher.hash(body.password.get_secret_value())))
        return _finish(db, request, actor, 'create', row, {'role': 'ASSISTANT'})

    @router.patch('/admins/{id}')
    def edit(request: Request, id: Id, body: Edit, actor: int = write, db: Session = database):
        before = _assistant(db, id)
        changes = body.model_dump(exclude_unset=True)
        row = _write(db, '''UPDATE admin_user SET username=coalesce(:username,username),
                     enabled=coalesce(:enabled,enabled) WHERE id=:id''', dict(id=id, **body.model_dump()))
        if body.enabled is False:
            revoke_sessions(db, id)
        diff = {key: [before[key], row[key]] for key in changes if before[key] != row[key]}
        return _finish(db, request, actor, 'edit', row, diff)

    @router.delete('/admins/{id}')
    def delete(request: Request, id: Id, actor: int = write, db: Session = database):
        _assistant(db, id)
        row = _write(db, 'UPDATE admin_user SET enabled=false,deleted_at=now() WHERE id=:id', {'id': id})
        revoke_sessions(db, id)
        return _finish(db, request, actor, 'delete', row, {'deleted': True})

    @router.post('/admins/{id}/reset-password')
    def reset(request: Request, id: Id, body: Reset, actor: int = write, db: Session = database):
        _assistant(db, id)
        row = _write(db, 'UPDATE admin_user SET password_hash=:hash,must_change_password=true WHERE id=:id',
                     dict(id=id, hash=hasher.hash(body.password.get_secret_value())))
        revoke_sessions(db, id)
        return _finish(db, request, actor, 'reset_password', row, {'must_change_password': True})

    return router
