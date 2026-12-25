"""Member center APIs for step 03."""
import re
from secrets import token_hex
from typing import Annotated, Literal

from fastapi import APIRouter, Depends, HTTPException, Path, Query, Request
from pydantic import AfterValidator, BaseModel, ConfigDict, Field, StrictBool, field_validator, model_validator
from sqlalchemy import text
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.accounts import Body, Page, Size, append_audit
from app.db import ready_session

Id = Annotated[int, Path(gt=0, le=2**63 - 1)]
RefId = Annotated[int, Field(gt=0, le=2**63 - 1)]
Status = Annotated[Literal['active', 'disabled', 'deleted', 'all'], Query()]
GENDER = ('MALE', 'FEMALE')
YEAR_MIN = 1900
YEAR_MAX = 2100
PHONE_PATTERN = re.compile(r'^\+861[3-9][0-9]{9}$')
_FULLWIDTH_DIGITS = str.maketrans('０１２３４５６７８９＋', '0123456789+')


def _reply(request, data):
    return {'data': data, 'error': None, 'request_id': request.state.request_id}


def _trimmed(value: str, *, minimum: int = 1, maximum: int = 120) -> str:
    text_value = value.strip()
    if not minimum <= len(text_value) <= maximum:
        raise ValueError('length')
    if any(ch in text_value for ch in '\r\n\t'):
        raise ValueError('control')
    return text_value


def member_name(value: str) -> str:
    return _trimmed(value, minimum=1, maximum=64)


def simple_label(value: str) -> str:
    return _trimmed(value, minimum=1, maximum=64)


def optional_text(value: str | None, *, maximum: int) -> str | None:
    if value is None:
        return None
    return _trimmed(value, minimum=1, maximum=maximum)


def normalize_phone(value: str) -> str:
    raw = value.translate(_FULLWIDTH_DIGITS)
    if any(part in raw.lower() for part in ('e+', 'e-', 'e', 'ext', 'x')):
        raise ValueError('scientific')
    compact = ''.join(ch for ch in raw if ch not in ' -\u3000\t\r\n')
    if compact.startswith('+86'):
        local = compact[3:]
    elif compact.startswith('0086'):
        local = compact[4:]
    else:
        local = compact
    if not re.fullmatch(r'1[3-9][0-9]{9}', local):
        raise ValueError('phone')
    return '+86' + local


def mask_phone(value: str | None) -> str | None:
    if value is None or not PHONE_PATTERN.fullmatch(value):
        return value
    return f'{value[3:6]}****{value[-4:]}'


def year_value(value: int | None) -> int | None:
    if value is None:
        return None
    if not YEAR_MIN <= value <= YEAR_MAX:
        raise ValueError('year')
    return value


def unique_ids(items: list[int]) -> list[int]:
    seen: list[int] = []
    for item in items:
        if item not in seen:
            seen.append(item)
    return seen


class QueryBody(BaseModel):
    model_config = ConfigDict(extra='forbid')


class MemberQuery(QueryBody):
    name: str | None = None
    phone: Annotated[str | None, AfterValidator(lambda value: None if value in (None, '') else normalize_phone(value))] = None
    branch_id: Annotated[int | None, Query(gt=0, le=2**63 - 1)] = None
    type_id: Annotated[int | None, Query(gt=0, le=2**63 - 1)] = None
    status: Status = 'active'

    @field_validator('name')
    @classmethod
    def clean_name(cls, value: str | None):
        if value in (None, ''):
            return None
        return _trimmed(value, minimum=1, maximum=64)


class MemberBody(Body):
    name: Annotated[str, AfterValidator(member_name)]
    phone: Annotated[str, AfterValidator(normalize_phone)]
    gender: Literal['MALE', 'FEMALE']
    employer: str | None = None
    major: str | None = None
    graduation_year: Annotated[int | None, AfterValidator(year_value)] = None
    type_id: RefId | None = None
    branch_ids: list[RefId] = Field(default_factory=list, max_length=200)
    enabled: StrictBool = True

    @field_validator('employer')
    @classmethod
    def validate_employer(cls, value: str | None):
        return optional_text(value, maximum=120)

    @field_validator('major')
    @classmethod
    def validate_major(cls, value: str | None):
        return optional_text(value, maximum=120)

    @field_validator('branch_ids')
    @classmethod
    def dedupe_branch_ids(cls, value: list[int]):
        return unique_ids(value)


class MemberCreate(MemberBody):
    pass


class MemberEdit(MemberBody):
    version: Annotated[int, Field(ge=1, le=2**31 - 1)]


class BranchBody(Body):
    name: Annotated[str, AfterValidator(simple_label)]
    contact: str | None = None
    remark: str | None = None
    enabled: StrictBool = True

    @field_validator('contact')
    @classmethod
    def validate_contact(cls, value: str | None):
        return optional_text(value, maximum=64)

    @field_validator('remark')
    @classmethod
    def validate_remark(cls, value: str | None):
        return optional_text(value, maximum=256)


class MemberTypeBody(Body):
    label: Annotated[str, AfterValidator(simple_label)]
    sort_no: Annotated[int, Field(ge=0, le=9999)] = 0
    enabled: StrictBool = True


def _branch_rows(db: Session, ids: list[int], existing: set[int]):
    if not ids:
        return []
    rows = db.execute(text('''SELECT id, name, enabled FROM branch
        WHERE id = ANY(:ids) ORDER BY id FOR UPDATE'''), {'ids': ids}).mappings().all()
    if len(rows) != len(ids):
        raise HTTPException(404)
    if any((not row['enabled']) and row['id'] not in existing for row in rows):
        raise HTTPException(409)
    return rows


def _member_type_row(db: Session, type_id: int | None, current_type_id: int | None):
    if type_id is None:
        return None
    row = db.execute(text("""SELECT id, label, enabled FROM dict_item
        WHERE id=:id AND dict_code='MEMBER_TYPE' FOR UPDATE"""),
        {'id': type_id}).mappings().one_or_none()
    if row is None:
        raise HTTPException(404)
    if not row['enabled'] and type_id != current_type_id:
        raise HTTPException(409)
    return row


def _member_state(db: Session, member_id: int):
    row = db.execute(text("""SELECT m.id, m.name, m.phone_norm, m.gender, m.employer, m.major,
        m.graduation_year, m.type_id, m.enabled, m.deleted_at, m.version, m.updated_at,
        COALESCE((SELECT array_agg(branch_id ORDER BY branch_id) FROM member_branch WHERE member_id=m.id), '{}'::bigint[]) AS branch_ids
        FROM member m WHERE id=:id FOR UPDATE"""), {'id': member_id}).mappings().one_or_none()
    if row is None:
        raise HTTPException(404)
    return row


def _member_public(db: Session, member_id: int):
    row = db.execute(text("""SELECT m.id, m.name, m.phone_norm, m.gender, m.employer, m.major,
        m.graduation_year, m.type_id, d.label AS type_label, m.enabled, m.deleted_at, m.version, m.updated_at,
        COALESCE((SELECT json_agg(json_build_object('id', b.id, 'name', b.name, 'enabled', b.enabled) ORDER BY b.name)
            FROM member_branch mb JOIN branch b ON b.id=mb.branch_id WHERE mb.member_id=m.id), '[]'::json) AS branches
        FROM member m
        LEFT JOIN dict_item d ON d.id=m.type_id
        WHERE m.id=:id"""), {'id': member_id}).mappings().one()
    return dict(row)


def _branch_public(db: Session, branch_id: int):
    row = db.execute(text("""SELECT b.id, b.name, b.contact, b.remark, b.enabled, b.updated_at,
        (SELECT count(*) FROM member_branch mb JOIN member m ON m.id=mb.member_id
            WHERE mb.branch_id=b.id AND m.deleted_at IS NULL) AS member_count
        FROM branch b WHERE b.id=:id"""), {'id': branch_id}).mappings().one()
    return dict(row)


def _type_public(db: Session, item_id: int):
    row = db.execute(text("""SELECT d.id, d.label, d.sort_no, d.enabled, d.updated_at,
        (SELECT count(*) FROM member m WHERE m.type_id=d.id AND m.deleted_at IS NULL) AS member_count
        FROM dict_item d WHERE d.id=:id AND d.dict_code='MEMBER_TYPE'"""), {'id': item_id}).mappings().one()
    return dict(row)


def _sync_member_branches(db: Session, member_id: int, before_ids: list[int], after_ids: list[int]):
    before = set(before_ids)
    after = set(after_ids)
    add_ids = sorted(after - before)
    remove_ids = sorted(before - after)
    if add_ids:
        db.execute(text("""INSERT INTO member_branch(member_id, branch_id)
            VALUES (:member_id, :branch_id)"""),
            [{'member_id': member_id, 'branch_id': branch_id} for branch_id in add_ids])
    if remove_ids:
        db.execute(text("""DELETE FROM member_branch
            WHERE member_id=:member_id AND branch_id = ANY(:branch_ids)"""),
            {'member_id': member_id, 'branch_ids': remove_ids})


def _member_detail(before: dict | None, after: dict):
    detail: dict[str, object] = {
        'enabled': after['enabled'],
        'type_id': after['type_id'],
        'branch_ids': [branch['id'] for branch in after['branches']],
    }
    if before is None:
        detail['phone'] = mask_phone(after['phone_norm'])
        detail['created'] = True
        return detail
    diff = {}
    for key in ('name', 'gender', 'employer', 'major', 'graduation_year', 'enabled', 'type_id', 'version'):
        if before[key] != after[key]:
            diff[key] = [before[key], after[key]]
    before_phone, after_phone = mask_phone(before['phone_norm']), mask_phone(after['phone_norm'])
    if before_phone != after_phone:
        diff['phone'] = [before_phone, after_phone]
    before_branches = before['branch_ids']
    after_branches = [branch['id'] for branch in after['branches']]
    if before_branches != after_branches:
        diff['branch_ids'] = [before_branches, after_branches]
    if before['deleted_at'] != after['deleted_at']:
        diff['deleted'] = [before['deleted_at'] is not None, after['deleted_at'] is not None]
    return diff


def _write_with_conflict(db: Session, statement: str, params: dict):
    try:
        return db.execute(text(statement), params)
    except IntegrityError as exc:
        if getattr(exc.orig, 'sqlstate', None) == '23505':
            db.rollback()
            raise HTTPException(409) from None
        raise


def _list_members(db: Session, request: Request, query: MemberQuery, page: int, size: int):
    filters = []
    params: dict[str, object] = {'page_size': size, 'skip': (page - 1) * size}
    if query.status == 'active':
        filters.append('m.deleted_at IS NULL AND m.enabled')
    elif query.status == 'disabled':
        filters.append('m.deleted_at IS NULL AND NOT m.enabled')
    elif query.status == 'deleted':
        filters.append('m.deleted_at IS NOT NULL')
    if query.name is not None:
        filters.append("m.name ILIKE '%' || :name || '%'")
        params['name'] = query.name
    if query.phone is not None:
        filters.append('m.phone_norm = :phone')
        params['phone'] = query.phone
    if query.branch_id is not None:
        filters.append('EXISTS(SELECT 1 FROM member_branch mb WHERE mb.member_id=m.id AND mb.branch_id=:branch_id)')
        params['branch_id'] = query.branch_id
    if query.type_id is not None:
        filters.append('m.type_id = :type_id')
        params['type_id'] = query.type_id
    where = ' AND '.join(filters) if filters else 'TRUE'
    row = db.execute(text(f"""WITH source AS (
        SELECT m.id, m.name, m.phone_norm, m.gender, m.employer, m.major, m.graduation_year,
            m.type_id, d.label AS type_label, m.enabled, m.deleted_at, m.version, m.updated_at,
            COALESCE((SELECT json_agg(json_build_object('id', b.id, 'name', b.name, 'enabled', b.enabled) ORDER BY b.name)
                FROM member_branch mb JOIN branch b ON b.id=mb.branch_id WHERE mb.member_id=m.id), '[]'::json) AS branches
        FROM member m
        LEFT JOIN dict_item d ON d.id=m.type_id
        WHERE {where}
    )
    SELECT
        (SELECT count(*) FROM source) AS total,
        ARRAY(SELECT row_to_json(p) FROM (
            SELECT * FROM source ORDER BY updated_at DESC, id DESC LIMIT :page_size OFFSET :skip
        ) p) AS items"""), params).mappings().one()
    return _reply(request, {'items': row['items'] or [], 'page': page, 'size': size, 'total': row['total']})


def build_router(require_operator, require_operator_write):
    router = APIRouter()
    database = Depends(ready_session)
    reader = Depends(require_operator)
    writer = Depends(require_operator_write)

    @router.get('/member-center/overview', dependencies=[reader])
    def overview(request: Request, db: Session = database):
        row = db.execute(text("""SELECT
            (SELECT count(*) FROM member WHERE deleted_at IS NULL) AS members_total,
            (SELECT count(*) FROM member WHERE deleted_at IS NULL AND enabled) AS enabled_members,
            (SELECT count(*) FROM branch) AS branches_total,
            (SELECT count(*) FROM dict_item WHERE dict_code='MEMBER_TYPE' AND NOT enabled) AS disabled_types""")
        ).mappings().one()
        return _reply(request, dict(row))

    @router.get('/members', dependencies=[reader])
    def members(request: Request, filters: Annotated[MemberQuery, Depends()], page: Page = 1, size: Size = 20,
                db: Session = database):
        return _list_members(db, request, filters, page, size)

    @router.post('/members', status_code=201)
    def create_member(request: Request, body: MemberCreate, actor: int = writer, db: Session = database):
        branch_rows = _branch_rows(db, body.branch_ids, set())
        _member_type_row(db, body.type_id, None)
        _write_with_conflict(db, """INSERT INTO member
            (name, phone_norm, gender, employer, major, graduation_year, type_id, enabled)
            VALUES (:name, :phone, :gender, :employer, :major, :graduation_year, :type_id, :enabled)""",
            body.model_dump())
        member_id = db.scalar(text('SELECT id FROM member WHERE phone_norm=:phone'), {'phone': body.phone})
        _sync_member_branches(db, member_id, [], [row['id'] for row in branch_rows])
        row = _member_public(db, member_id)
        append_audit(db, actor_id=actor, action='member.create', target_type='member', target_id=member_id,
                     reason='create', request_id=request.state.request_id, detail=_member_detail(None, row))
        db.commit()
        return _reply(request, row)

    @router.patch('/members/{id}')
    def edit_member(request: Request, id: Id, body: MemberEdit, actor: int = writer, db: Session = database):
        before = dict(_member_state(db, id))
        if before['deleted_at'] is not None:
            raise HTTPException(409)
        if before['version'] != body.version:
            raise HTTPException(409)
        branch_rows = _branch_rows(db, body.branch_ids, set(before['branch_ids']))
        _member_type_row(db, body.type_id, before['type_id'])
        _write_with_conflict(db, """UPDATE member SET
            name=:name, phone_norm=:phone, gender=:gender, employer=:employer, major=:major,
            graduation_year=:graduation_year, type_id=:type_id, enabled=:enabled,
            version=version+1, updated_at=now()
            WHERE id=:id""", dict(body.model_dump(), id=id))
        _sync_member_branches(db, id, before['branch_ids'], [row['id'] for row in branch_rows])
        row = _member_public(db, id)
        append_audit(db, actor_id=actor, action='member.edit', target_type='member', target_id=id,
                     reason='edit', request_id=request.state.request_id, detail=_member_detail(before, row))
        db.commit()
        return _reply(request, row)

    @router.delete('/members/{id}')
    def delete_member(request: Request, id: Id, actor: int = writer, db: Session = database):
        before = dict(_member_state(db, id))
        if before['deleted_at'] is not None:
            raise HTTPException(404)
        _write_with_conflict(db, """UPDATE member
            SET enabled=false, deleted_at=now(), version=version+1, updated_at=now()
            WHERE id=:id""", {'id': id})
        row = _member_public(db, id)
        append_audit(db, actor_id=actor, action='member.delete', target_type='member', target_id=id,
                     reason='delete', request_id=request.state.request_id, detail=_member_detail(before, row))
        db.commit()
        return _reply(request, row)

    @router.post('/members/{id}/restore')
    def restore_member(request: Request, id: Id, actor: int = writer, db: Session = database):
        before = dict(_member_state(db, id))
        if before['deleted_at'] is None:
            raise HTTPException(409)
        _write_with_conflict(db, """UPDATE member
            SET enabled=true, deleted_at=NULL, version=version+1, updated_at=now()
            WHERE id=:id""", {'id': id})
        row = _member_public(db, id)
        append_audit(db, actor_id=actor, action='member.restore', target_type='member', target_id=id,
                     reason='restore', request_id=request.state.request_id, detail=_member_detail(before, row))
        db.commit()
        return _reply(request, row)

    @router.get('/branches', dependencies=[reader])
    def branches(request: Request, page: Page = 1, size: Size = 20, db: Session = database):
        row = db.execute(text("""WITH source AS (
            SELECT b.id, b.name, b.contact, b.remark, b.enabled, b.updated_at,
                (SELECT count(*) FROM member_branch mb JOIN member m ON m.id=mb.member_id
                    WHERE mb.branch_id=b.id AND m.deleted_at IS NULL) AS member_count
            FROM branch b
        )
        SELECT
            (SELECT count(*) FROM source) AS total,
            ARRAY(SELECT row_to_json(p) FROM (
                SELECT * FROM source ORDER BY updated_at DESC, id DESC LIMIT :size OFFSET :skip
            ) p) AS items"""), {'size': size, 'skip': (page - 1) * size}).mappings().one()
        return _reply(request, {'items': row['items'] or [], 'page': page, 'size': size, 'total': row['total']})

    @router.post('/branches', status_code=201)
    def create_branch(request: Request, body: BranchBody, actor: int = writer, db: Session = database):
        _write_with_conflict(db, """INSERT INTO branch(name, contact, remark, enabled)
            VALUES (:name, :contact, :remark, :enabled)""", body.model_dump())
        branch_id = db.scalar(text('SELECT id FROM branch WHERE name=:name'), {'name': body.name})
        row = _branch_public(db, branch_id)
        append_audit(db, actor_id=actor, action='branch.create', target_type='branch', target_id=branch_id,
                     reason='create', request_id=request.state.request_id,
                     detail={'enabled': row['enabled'], 'member_count': row['member_count']})
        db.commit()
        return _reply(request, row)

    @router.patch('/branches/{id}')
    def edit_branch(request: Request, id: Id, body: BranchBody, actor: int = writer, db: Session = database):
        before = db.execute(text('SELECT id, name, contact, remark, enabled FROM branch WHERE id=:id FOR UPDATE'),
                            {'id': id}).mappings().one_or_none()
        if before is None:
            raise HTTPException(404)
        _write_with_conflict(db, """UPDATE branch SET
            name=:name, contact=:contact, remark=:remark, enabled=:enabled, updated_at=now()
            WHERE id=:id""", dict(body.model_dump(), id=id))
        row = _branch_public(db, id)
        detail = {key: [before[key], row[key]] for key in ('name', 'contact', 'remark', 'enabled') if before[key] != row[key]}
        append_audit(db, actor_id=actor, action='branch.edit', target_type='branch', target_id=id,
                     reason='edit', request_id=request.state.request_id, detail=detail)
        db.commit()
        return _reply(request, row)

    @router.get('/member-types', dependencies=[reader])
    def member_types(request: Request, page: Page = 1, size: Size = 20, db: Session = database):
        row = db.execute(text("""WITH source AS (
            SELECT d.id, d.label, d.sort_no, d.enabled, d.updated_at,
                (SELECT count(*) FROM member m WHERE m.type_id=d.id AND m.deleted_at IS NULL) AS member_count
            FROM dict_item d WHERE d.dict_code='MEMBER_TYPE'
        )
        SELECT
            (SELECT count(*) FROM source) AS total,
            ARRAY(SELECT row_to_json(p) FROM (
                SELECT * FROM source ORDER BY sort_no ASC, id ASC LIMIT :size OFFSET :skip
            ) p) AS items"""), {'size': size, 'skip': (page - 1) * size}).mappings().one()
        return _reply(request, {'items': row['items'] or [], 'page': page, 'size': size, 'total': row['total']})

    @router.post('/member-types', status_code=201)
    def create_member_type(request: Request, body: MemberTypeBody, actor: int = writer, db: Session = database):
        _write_with_conflict(db, """INSERT INTO dict_item(dict_code, item_code, label, sort_no, enabled)
            VALUES ('MEMBER_TYPE', :item_code, :label, :sort_no, :enabled)""",
            dict(body.model_dump(), item_code='MEMBER_TYPE_' + token_hex(4)))
        item_id = db.scalar(text("""SELECT id FROM dict_item
            WHERE dict_code='MEMBER_TYPE' AND label=:label"""), {'label': body.label})
        row = _type_public(db, item_id)
        append_audit(db, actor_id=actor, action='member_type.create', target_type='dict_item', target_id=item_id,
                     reason='create', request_id=request.state.request_id,
                     detail={'label': row['label'], 'sort_no': row['sort_no'], 'enabled': row['enabled']})
        db.commit()
        return _reply(request, row)

    @router.patch('/member-types/{id}')
    def edit_member_type(request: Request, id: Id, body: MemberTypeBody, actor: int = writer, db: Session = database):
        before = db.execute(text("""SELECT id, label, sort_no, enabled FROM dict_item
            WHERE id=:id AND dict_code='MEMBER_TYPE' FOR UPDATE"""), {'id': id}).mappings().one_or_none()
        if before is None:
            raise HTTPException(404)
        _write_with_conflict(db, """UPDATE dict_item SET
            label=:label, sort_no=:sort_no, enabled=:enabled, updated_at=now()
            WHERE id=:id AND dict_code='MEMBER_TYPE'""", dict(body.model_dump(), id=id))
        row = _type_public(db, id)
        detail = {key: [before[key], row[key]] for key in ('label', 'sort_no', 'enabled') if before[key] != row[key]}
        append_audit(db, actor_id=actor, action='member_type.edit', target_type='dict_item', target_id=id,
                     reason='edit', request_id=request.state.request_id, detail=detail)
        db.commit()
        return _reply(request, row)

    return router
