"""Import center APIs for step 05."""
from __future__ import annotations

import base64
import csv
import hashlib
import io
import json
import re
import zipfile
from datetime import datetime, timedelta, timezone
from decimal import Decimal, InvalidOperation
from typing import Annotated, Literal
from urllib.parse import quote
from xml.etree import ElementTree as ET

from fastapi import APIRouter, Depends, HTTPException, Path as ApiPath, Query, Request
from fastapi.responses import Response
from pydantic import Field, field_validator, model_validator
from sqlalchemy import text
from sqlalchemy.orm import Session

from app.accounts import Body, Page, Size, append_audit
from app.db import ready_session
from app.members import member_name, normalize_phone, optional_text, simple_label, year_value

NS = {'x': 'http://schemas.openxmlformats.org/spreadsheetml/2006/main'}
Id = Annotated[int, ApiPath(gt=0, le=2**63 - 1)]
ImportFilter = Annotated[Literal['all', 'member', 'registration'], Query()]
ImportKind = Literal['MEMBER', 'REGISTRATION']
BATCH_TTL_HOURS = 24
MAX_UPLOAD_BYTES = 10 * 1024 * 1024
MAX_UNZIP_BYTES = 50 * 1024 * 1024
MAX_ZIP_ENTRIES = 200
MAX_DATA_ROWS = 5000
ERROR_PREVIEW_LIMIT = 100
TEMPLATE_VERSION = '0.1.0'
XLSX_MIME = 'application/vnd.openxmlformats-officedocument.spreadsheetml.sheet'
MEMBER_HEADERS = ('姓名', '手机号', '性别', '单位', '华科就读专业', '毕业年份', '所属分会', '会员类型')
REGISTRATION_HEADERS = ('姓名', '手机号', '华科就读专业', '毕业年份')
HEADER_MAP = {'MEMBER': MEMBER_HEADERS, 'REGISTRATION': REGISTRATION_HEADERS}
GENDER_MAP = {'男': 'MALE', '女': 'FEMALE', 'MALE': 'MALE', 'FEMALE': 'FEMALE'}
CELL_REF = re.compile(r'([A-Z]+)([1-9][0-9]*)')


class PreviewBody(Body):
    import_type: ImportKind
    event_id: Annotated[int | None, Field(gt=0, le=2**63 - 1)] = None
    file_name: str
    content_b64: str

    @field_validator('file_name')
    @classmethod
    def clean_file_name(cls, value: str):
        return optional_text(value, maximum=255)

    @field_validator('content_b64')
    @classmethod
    def clean_content_b64(cls, value: str):
        if not isinstance(value, str) or not value.strip():
            raise ValueError('base64 required')
        return value.strip()

    @model_validator(mode='after')
    def validate_event_binding(self):
        if self.import_type == 'MEMBER' and self.event_id is not None:
            raise ValueError('member import cannot bind event')
        if self.import_type == 'REGISTRATION' and self.event_id is None:
            raise ValueError('registration import requires event')
        return self


class ConfirmBody(Body):
    confirm_key: Annotated[str, Field(pattern=r'^[0-9a-f]{32}$')]


def _reply(request: Request, data):
    return {'data': data, 'error': None, 'request_id': request.state.request_id}


def _optional_sheet_text(value, *, maximum: int) -> str | None:
    if value in (None, ''):
        return None
    if isinstance(value, bool):
        raise ValueError('格式不正确')
    if isinstance(value, int):
        text_value = str(value)
    elif isinstance(value, Decimal):
        if value != value.to_integral_value():
            raise ValueError('格式不正确')
        text_value = str(value.quantize(Decimal('1')))
    elif isinstance(value, float):
        if not value.is_integer():
            raise ValueError('格式不正确')
        text_value = str(int(value))
    else:
        text_value = str(value)
    if text_value.strip() == '':
        return None
    return optional_text(text_value, maximum=maximum)


def _sheet_year(value) -> int | None:
    text_value = _optional_sheet_text(value, maximum=4)
    if text_value is None:
        return None
    return year_value(int(text_value))


def _sheet_phone(value) -> str:
    text_value = _optional_sheet_text(value, maximum=32)
    if text_value is None:
        raise ValueError('手机号不能为空')
    return normalize_phone(text_value)


def _sheet_gender(value) -> str:
    text_value = _optional_sheet_text(value, maximum=16)
    if text_value is None:
        raise ValueError('性别不能为空')
    mapped = GENDER_MAP.get(text_value.upper(), GENDER_MAP.get(text_value))
    if mapped is None:
        raise ValueError('性别仅支持男/女')
    return mapped


def _branch_names(value) -> list[str]:
    text_value = _optional_sheet_text(value, maximum=256)
    if text_value is None:
        return []
    names: list[str] = []
    for part in text_value.replace('；', ';').split(';'):
        item = part.strip()
        if not item:
            continue
        label = simple_label(item)
        if label not in names:
            names.append(label)
    return names


def _csv_safe(value) -> str:
    text_value = '' if value is None else str(value)
    if text_value.startswith(('=', '+', '-', '@', '\t')):
        return "'" + text_value
    return text_value


def _mask_phone(value: str | None) -> str | None:
    if value is None or len(value) < 8:
        return value
    return f'{value[3:6]}****{value[-4:]}'


def _effective_status(alias: str = 'b'):
    return f"CASE WHEN {alias}.status='PREVIEWED' AND now() >= {alias}.expires_at THEN 'EXPIRED' ELSE {alias}.status END"


def _col_letter(index: int):
    result = []
    while index > 0:
        index, remainder = divmod(index - 1, 26)
        result.append(chr(65 + remainder))
    return ''.join(reversed(result))


def _col_index(ref: str):
    total = 0
    for char in ref:
        total = total * 26 + ord(char) - 64
    return total


def _xml_escape(value: object):
    text_value = '' if value is None else str(value)
    return (text_value.replace('&', '&amp;').replace('<', '&lt;')
            .replace('>', '&gt;').replace('"', '&quot;').replace("'", '&apos;'))


def _sheet_xml(rows: list[tuple[object, ...]]):
    xml_rows = []
    for row_no, values in enumerate(rows, start=1):
        cells = []
        for col_no, value in enumerate(values, start=1):
            ref = f'{_col_letter(col_no)}{row_no}'
            if isinstance(value, (int, float, Decimal)):
                cells.append(f'<c r="{ref}"><v>{value}</v></c>')
            else:
                cells.append(f'<c r="{ref}" t="inlineStr"><is><t>{_xml_escape(value)}</t></is></c>')
        xml_rows.append(f'<row r="{row_no}">{"".join(cells)}</row>')
    return f'''<?xml version="1.0" encoding="UTF-8" standalone="yes"?>
<worksheet xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main">
  <sheetData>
    {''.join(xml_rows)}
  </sheetData>
</worksheet>'''


def _xlsx_bytes(rows: list[tuple[object, ...]]) -> bytes:
    files = {
        '[Content_Types].xml': '''<?xml version="1.0" encoding="UTF-8" standalone="yes"?>
<Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types">
  <Default Extension="rels" ContentType="application/vnd.openxmlformats-package.relationships+xml"/>
  <Default Extension="xml" ContentType="application/xml"/>
  <Override PartName="/xl/workbook.xml" ContentType="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet.main+xml"/>
  <Override PartName="/xl/worksheets/sheet1.xml" ContentType="application/vnd.openxmlformats-officedocument.spreadsheetml.worksheet+xml"/>
  <Override PartName="/xl/styles.xml" ContentType="application/vnd.openxmlformats-officedocument.spreadsheetml.styles+xml"/>
  <Override PartName="/docProps/core.xml" ContentType="application/vnd.openxmlformats-package.core-properties+xml"/>
  <Override PartName="/docProps/app.xml" ContentType="application/vnd.openxmlformats-officedocument.extended-properties+xml"/>
</Types>''',
        '_rels/.rels': '''<?xml version="1.0" encoding="UTF-8" standalone="yes"?>
<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">
  <Relationship Id="rId1" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/officeDocument" Target="xl/workbook.xml"/>
  <Relationship Id="rId2" Type="http://schemas.openxmlformats.org/package/2006/relationships/metadata/core-properties" Target="docProps/core.xml"/>
  <Relationship Id="rId3" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/extended-properties" Target="docProps/app.xml"/>
</Relationships>''',
        'docProps/app.xml': '''<?xml version="1.0" encoding="UTF-8" standalone="yes"?>
<Properties xmlns="http://schemas.openxmlformats.org/officeDocument/2006/extended-properties"
 xmlns:vt="http://schemas.openxmlformats.org/officeDocument/2006/docPropsVTypes">
  <Application>Microsoft Excel</Application>
</Properties>''',
        'docProps/core.xml': '''<?xml version="1.0" encoding="UTF-8" standalone="yes"?>
<cp:coreProperties xmlns:cp="http://schemas.openxmlformats.org/package/2006/metadata/core-properties"
 xmlns:dc="http://purl.org/dc/elements/1.1/"
 xmlns:dcterms="http://purl.org/dc/terms/"
 xmlns:dcmitype="http://purl.org/dc/dcmitype/"
 xmlns:xsi="http://www.w3.org/2001/XMLSchema-instance">
  <dc:title>AEMS Import Template</dc:title>
</cp:coreProperties>''',
        'xl/workbook.xml': '''<?xml version="1.0" encoding="UTF-8" standalone="yes"?>
<workbook xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main"
 xmlns:r="http://schemas.openxmlformats.org/officeDocument/2006/relationships">
  <sheets>
    <sheet name="模板" sheetId="1" r:id="rId1"/>
  </sheets>
</workbook>''',
        'xl/_rels/workbook.xml.rels': '''<?xml version="1.0" encoding="UTF-8" standalone="yes"?>
<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">
  <Relationship Id="rId1" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/worksheet" Target="worksheets/sheet1.xml"/>
  <Relationship Id="rId2" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/styles" Target="styles.xml"/>
</Relationships>''',
        'xl/styles.xml': '''<?xml version="1.0" encoding="UTF-8" standalone="yes"?>
<styleSheet xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main">
  <fonts count="1"><font><sz val="11"/><name val="Calibri"/></font></fonts>
  <fills count="1"><fill><patternFill patternType="none"/></fill></fills>
  <borders count="1"><border/></borders>
  <cellStyleXfs count="1"><xf/></cellStyleXfs>
  <cellXfs count="1"><xf xfId="0"/></cellXfs>
</styleSheet>''',
        'xl/worksheets/sheet1.xml': _sheet_xml(rows)
    }
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, 'w', compression=zipfile.ZIP_DEFLATED) as zipped:
        for path, content in files.items():
            zipped.writestr(path, content)
    return buffer.getvalue()


def _template_bytes(kind: ImportKind) -> bytes:
    sample = ('李华', '13800001234', '男', '华中科技大学', '光学工程', 2012, '光电分会；机械分会', '理事') \
        if kind == 'MEMBER' else ('王敏', '13700001234', '材料科学', 2011)
    return _xlsx_bytes([HEADER_MAP[kind], sample])


def _validate_archive(file_name: str, raw: bytes):
    if not file_name.lower().endswith('.xlsx'):
        raise HTTPException(422)
    if len(raw) == 0 or len(raw) > MAX_UPLOAD_BYTES:
        raise HTTPException(409)
    archive = io.BytesIO(raw)
    if not zipfile.is_zipfile(archive):
        raise HTTPException(422)
    with zipfile.ZipFile(archive) as zipped:
        infos = zipped.infolist()
        if len(infos) > MAX_ZIP_ENTRIES:
            raise HTTPException(409)
        if sum(item.file_size for item in infos) > MAX_UNZIP_BYTES:
            raise HTTPException(409)
        names = {item.filename for item in infos}
        if {'[Content_Types].xml', 'xl/workbook.xml'} - names:
            raise HTTPException(422)
        if not any(name.startswith('xl/worksheets/sheet') for name in names):
            raise HTTPException(422)
        if any(name.endswith('vbaProject.bin') for name in names):
            raise HTTPException(422)
        if any(name.startswith('xl/externalLinks/') for name in names):
            raise HTTPException(422)


def _sheet_cell_value(cell: ET.Element, shared_strings: list[str]):
    if cell.find('x:f', NS) is not None:
        raise HTTPException(422)
    cell_type = cell.attrib.get('t')
    if cell_type == 'inlineStr':
        return ''.join(text for text in cell.itertext() if text)
    value = cell.findtext('x:v', default=None, namespaces=NS)
    if value is None:
        return None
    if cell_type == 's':
        try:
            return shared_strings[int(value)]
        except (IndexError, ValueError) as exc:
            raise HTTPException(422) from exc
    if cell_type == 'b':
        return '1' if value == '1' else '0'
    if re.fullmatch(r'-?[0-9]+', value):
        return int(value)
    try:
        numeric = Decimal(value)
    except InvalidOperation:
        return value
    if numeric == numeric.to_integral_value():
        return int(numeric)
    return numeric


def _sheet_rows(raw: bytes):
    archive = io.BytesIO(raw)
    with zipfile.ZipFile(archive) as zipped:
        shared_strings: list[str] = []
        if 'xl/sharedStrings.xml' in zipped.namelist():
            shared_root = ET.fromstring(zipped.read('xl/sharedStrings.xml'))
            for item in shared_root.findall('x:si', NS):
                shared_strings.append(''.join(text for text in item.itertext() if text))
        sheet_name = sorted(name for name in zipped.namelist() if name.startswith('xl/worksheets/sheet'))[0]
        root = ET.fromstring(zipped.read(sheet_name))
    rows = []
    for row in root.findall('x:sheetData/x:row', NS):
        row_no = int(row.attrib['r'])
        values: dict[int, object] = {}
        for cell in row.findall('x:c', NS):
            ref = cell.attrib.get('r', '')
            match = CELL_REF.fullmatch(ref)
            if not match:
                raise HTTPException(422)
            values[_col_index(match.group(1))] = _sheet_cell_value(cell, shared_strings)
        if values:
            width = max(values)
            rows.append((row_no, [values.get(index) for index in range(1, width + 1)]))
    return rows


def _load_rows(kind: ImportKind, file_name: str, raw: bytes):
    _validate_archive(file_name, raw)
    rows = _sheet_rows(raw)
    if not rows:
        raise HTTPException(422)
    headers = [(_optional_sheet_text(value, maximum=64) or '') for value in rows[0][1]]
    if tuple(headers[:len(HEADER_MAP[kind])]) != HEADER_MAP[kind]:
        raise HTTPException(422)
    parsed = []
    data_rows = 0
    for row_no, values in rows[1:]:
        trimmed = values[:len(HEADER_MAP[kind])]
        if not any(value not in (None, '') for value in trimmed):
            continue
        data_rows += 1
        if data_rows > MAX_DATA_ROWS:
            raise HTTPException(409)
        parsed.append((row_no, trimmed))
    return parsed


def _preview_member_rows(rows: list[tuple[int, list[object]]], branch_lookup: dict[str, dict], type_lookup: dict[str, dict]):
    seen: set[str] = set()
    records = []
    valid = duplicate = error = 0
    for row_no, values in rows:
        try:
            name = member_name(_optional_sheet_text(values[0], maximum=64) or '')
            phone_norm = _sheet_phone(values[1])
            gender = _sheet_gender(values[2])
            employer = _optional_sheet_text(values[3], maximum=120)
            major = _optional_sheet_text(values[4], maximum=120)
            graduation_year = _sheet_year(values[5])
            branch_names = _branch_names(values[6])
            type_label = _optional_sheet_text(values[7], maximum=64)
            unknown_branch = next((name for name in branch_names if name not in branch_lookup or not branch_lookup[name]['enabled']), None)
            if unknown_branch is not None:
                raise ValueError(f'分会不可用：{unknown_branch}')
            if type_label is not None and (type_label not in type_lookup or not type_lookup[type_label]['enabled']):
                raise ValueError(f'会员类型不可用：{type_label}')
            payload = {
                'name': name,
                'phone_norm': phone_norm,
                'gender': gender,
                'employer': employer,
                'major': major,
                'graduation_year': graduation_year,
                'branch_names': branch_names,
                'type_label': type_label
            }
            if phone_norm in seen:
                duplicate += 1
                records.append({
                    'row_no': row_no,
                    'phone_norm': phone_norm,
                    'payload': payload,
                    'preview_status': 'DUPLICATE',
                    'error_text': '批次内重复手机号，保留首个合法行'
                })
            else:
                seen.add(phone_norm)
                valid += 1
                records.append({
                    'row_no': row_no,
                    'phone_norm': phone_norm,
                    'payload': payload,
                    'preview_status': 'VALID',
                    'error_text': None
                })
        except Exception as exc:
            error += 1
            records.append({
                'row_no': row_no,
                'phone_norm': None,
                'payload': {},
                'preview_status': 'ERROR',
                'error_text': str(exc) or '数据格式不正确'
            })
    return records, valid, duplicate, error


def _preview_registration_rows(rows: list[tuple[int, list[object]]]):
    seen: set[str] = set()
    records = []
    valid = duplicate = error = 0
    for row_no, values in rows:
        try:
            name = member_name(_optional_sheet_text(values[0], maximum=64) or '')
            phone_norm = _sheet_phone(values[1])
            major = _optional_sheet_text(values[2], maximum=120)
            graduation_year = _sheet_year(values[3])
            payload = {
                'name': name,
                'phone_norm': phone_norm,
                'major': major,
                'graduation_year': graduation_year
            }
            if phone_norm in seen:
                duplicate += 1
                records.append({
                    'row_no': row_no,
                    'phone_norm': phone_norm,
                    'payload': payload,
                    'preview_status': 'DUPLICATE',
                    'error_text': '批次内重复手机号，保留首个合法行'
                })
            else:
                seen.add(phone_norm)
                valid += 1
                records.append({
                    'row_no': row_no,
                    'phone_norm': phone_norm,
                    'payload': payload,
                    'preview_status': 'VALID',
                    'error_text': None
                })
        except Exception as exc:
            error += 1
            records.append({
                'row_no': row_no,
                'phone_norm': None,
                'payload': {},
                'preview_status': 'ERROR',
                'error_text': str(exc) or '数据格式不正确'
            })
    return records, valid, duplicate, error


def _branch_lookup(db: Session):
    return {row['name']: dict(row) for row in db.execute(text('SELECT id, name, enabled FROM branch')).mappings()}


def _type_lookup(db: Session):
    return {row['label']: dict(row) for row in db.execute(text("""SELECT id, label, enabled
        FROM dict_item WHERE dict_code='MEMBER_TYPE'""")).mappings()}


def _event_row(db: Session, event_id: int):
    row = db.execute(text("""SELECT id, name, status,
        CASE
            WHEN status='CANCELLED' THEN 'CANCELLED'
            WHEN status='ENDED' THEN 'ENDED'
            WHEN status='PUBLISHED' AND now() >= end_at THEN 'ENDED'
            ELSE status
        END AS effective_status
        FROM event WHERE id=:id"""), {'id': event_id}).mappings().one_or_none()
    if row is None:
        raise HTTPException(404)
    return dict(row)


def _lock_event(db: Session, event_id: int):
    row = db.execute(text("""SELECT id, name, status,
        CASE
            WHEN status='CANCELLED' THEN 'CANCELLED'
            WHEN status='ENDED' THEN 'ENDED'
            WHEN status='PUBLISHED' AND now() >= end_at THEN 'ENDED'
            ELSE status
        END AS effective_status
        FROM event WHERE id=:id FOR UPDATE"""), {'id': event_id}).mappings().one_or_none()
    if row is None:
        raise HTTPException(404)
    return dict(row)


def _payload_digest(batch: dict):
    material = f"{batch['id']}|{batch['import_type']}|{batch['event_id'] or ''}|{batch['file_digest']}|{batch['template_version']}"
    return hashlib.sha256(material.encode('utf-8')).hexdigest()


def _batch_public(db: Session, batch_id: int, actor: int):
    row = db.execute(text(f"""SELECT
        b.id, b.import_type, b.event_id, e.name AS event_name,
        b.owner_id, u.username AS owner_username,
        b.template_version, b.file_name, b.file_digest,
        b.total_rows, b.valid_rows, b.duplicate_rows, b.error_rows,
        b.result_created, b.result_skipped, b.result_errors,
        {_effective_status()} AS status,
        b.confirm_key, b.expires_at, b.completed_at, b.created_at, b.updated_at,
        (b.owner_id=:actor) AS is_owner
        FROM import_batch b
        JOIN admin_user u ON u.id=b.owner_id
        LEFT JOIN event e ON e.id=b.event_id
        WHERE b.id=:id"""), {'id': batch_id, 'actor': actor}).mappings().one_or_none()
    if row is None:
        raise HTTPException(404)
    return dict(row)


def _preview_errors(db: Session, batch_id: int):
    return [dict(row) for row in db.execute(text("""SELECT row_no, preview_status, confirm_status, error_text
        FROM import_row
        WHERE batch_id=:id AND (preview_status <> 'VALID' OR confirm_status='ERROR')
        ORDER BY row_no LIMIT :limit"""), {'id': batch_id, 'limit': ERROR_PREVIEW_LIMIT}).mappings()]


def _cleanup_expired_batch(db: Session, batch_id: int):
    db.execute(text('DELETE FROM import_row WHERE batch_id=:id'), {'id': batch_id})
    db.execute(text("""UPDATE import_batch
        SET status='EXPIRED', updated_at=now()
        WHERE id=:id AND status='PREVIEWED'"""), {'id': batch_id})


def _store_preview_rows(db: Session, batch_id: int, records: list[dict]):
    if not records:
        return
    db.execute(text("""INSERT INTO import_row
        (batch_id, row_no, phone_norm, payload_json, preview_status, error_text)
        VALUES (:batch_id, :row_no, :phone_norm, CAST(:payload_json AS jsonb), :preview_status, :error_text)"""), [
            {
                'batch_id': batch_id,
                'row_no': row['row_no'],
                'phone_norm': row['phone_norm'],
                'payload_json': json.dumps(row['payload'], ensure_ascii=True),
                'preview_status': row['preview_status'],
                'error_text': row['error_text']
            }
            for row in records
        ])


def _mark_row(db: Session, row_id: int, *, status: str, error_text: str | None = None):
    db.execute(text("""UPDATE import_row
        SET confirm_status=:status, error_text=COALESCE(:error_text, error_text), updated_at=now()
        WHERE id=:id"""), {'id': row_id, 'status': status, 'error_text': error_text, 'id': row_id})


def _insert_member(db: Session, payload: dict, branch_ids: list[int], type_id: int | None):
    row = db.execute(text("""INSERT INTO member
        (name, phone_norm, gender, employer, major, graduation_year, type_id, enabled)
        VALUES (:name, :phone_norm, :gender, :employer, :major, :graduation_year, :type_id, true)
        ON CONFLICT DO NOTHING
        RETURNING id"""), {
            'name': payload['name'],
            'phone_norm': payload['phone_norm'],
            'gender': payload['gender'],
            'employer': payload['employer'],
            'major': payload['major'],
            'graduation_year': payload['graduation_year'],
            'type_id': type_id
        }).scalar_one_or_none()
    if row is None:
        return None
    if branch_ids:
        db.execute(text("""INSERT INTO member_branch(member_id, branch_id)
            VALUES (:member_id, :branch_id)"""), [{'member_id': row, 'branch_id': branch_id} for branch_id in branch_ids])
    return row


def _insert_registration(db: Session, event_id: int, payload: dict):
    return db.execute(text("""INSERT INTO event_registration
        (event_id, name, phone_norm, major, graduation_year, entry_method)
        VALUES (:event_id, :name, :phone_norm, :major, :graduation_year, 'IMPORT')
        ON CONFLICT DO NOTHING
        RETURNING id"""), {
            'event_id': event_id,
            'name': payload['name'],
            'phone_norm': payload['phone_norm'],
            'major': payload['major'],
            'graduation_year': payload['graduation_year']
        }).scalar_one_or_none()


def build_router(require_operator, require_operator_write):
    router = APIRouter()
    database = Depends(ready_session)
    reader = Depends(require_operator)
    writer = Depends(require_operator_write)

    @router.get('/import-center/overview', dependencies=[reader])
    def overview(request: Request, actor: int = reader, db: Session = database):
        row = db.execute(text(f"""SELECT
            count(*) AS total_batches,
            count(*) FILTER (WHERE {_effective_status()}='PREVIEWED') AS pending_batches,
            count(*) FILTER (WHERE {_effective_status()}='COMPLETED') AS completed_batches,
            count(*) FILTER (WHERE {_effective_status()}='EXPIRED') AS expired_batches
            FROM import_batch b
            WHERE b.owner_id=:actor"""), {'actor': actor}).mappings().one()
        return _reply(request, dict(row))

    @router.get('/import-batches', dependencies=[reader])
    def batches(request: Request, page: Page = 1, size: Size = 20, kind: ImportFilter = 'all',
               actor: int = reader, db: Session = database):
        where = ['b.owner_id=:actor']
        params: dict[str, object] = {'actor': actor, 'size': size, 'skip': (page - 1) * size}
        if kind != 'all':
            params['kind'] = 'MEMBER' if kind == 'member' else 'REGISTRATION'
            where.append('b.import_type=:kind')
        source = ' AND '.join(where)
        row = db.execute(text(f"""SELECT
            (SELECT count(*) FROM import_batch b WHERE {source}) AS total,
            ARRAY(
                SELECT row_to_json(p) FROM (
                    SELECT
                        b.id, b.import_type, b.event_id, e.name AS event_name,
                        b.owner_id, u.username AS owner_username,
                        b.file_name, b.total_rows, b.valid_rows, b.duplicate_rows, b.error_rows,
                        b.result_created, b.result_skipped, b.result_errors,
                        {_effective_status()} AS status,
                        b.expires_at, b.completed_at, b.created_at, b.updated_at,
                        true AS is_owner
                    FROM import_batch b
                    JOIN admin_user u ON u.id=b.owner_id
                    LEFT JOIN event e ON e.id=b.event_id
                    WHERE {source}
                    ORDER BY b.id DESC
                    LIMIT :size OFFSET :skip
                ) p
            ) AS items"""), params).mappings().one()
        return _reply(request, {'items': row['items'] or [], 'page': page, 'size': size, 'total': row['total']})

    @router.get('/import-batches/{id}', dependencies=[reader])
    def detail(request: Request, id: Id, actor: int = reader, db: Session = database):
        batch = _batch_public(db, id, actor)
        if batch['status'] == 'EXPIRED' and batch['completed_at'] is None:
            _cleanup_expired_batch(db, id)
            db.commit()
            batch = _batch_public(db, id, actor)
        batch['error_items'] = _preview_errors(db, id) if batch['is_owner'] else []
        return _reply(request, batch)

    @router.get('/import-batches/{id}/errors', dependencies=[reader])
    def error_report(id: Id, actor: int = reader, db: Session = database):
        batch = _batch_public(db, id, actor)
        if not batch['is_owner']:
            raise HTTPException(404)
        if batch['status'] == 'EXPIRED' and batch['completed_at'] is None:
            _cleanup_expired_batch(db, id)
            db.commit()
            raise HTTPException(409)
        rows = db.execute(text("""SELECT row_no, phone_norm, payload_json, preview_status, confirm_status, error_text
            FROM import_row WHERE batch_id=:id
            AND (preview_status <> 'VALID' OR confirm_status IS DISTINCT FROM 'CREATED')
            ORDER BY row_no"""), {'id': id}).mappings().all()
        stream = io.StringIO()
        writer_csv = csv.writer(stream)
        writer_csv.writerow(['row_no', 'preview_status', 'confirm_status', 'reason', 'name', 'phone_norm'])
        for row in rows:
            payload = row['payload_json'] or {}
            writer_csv.writerow([
                row['row_no'],
                row['preview_status'],
                row['confirm_status'] or '',
                _csv_safe(row['error_text'] or ''),
                _csv_safe(payload.get('name')),
                _csv_safe(_mask_phone(row['phone_norm']) or '')
            ])
        headers = {'Content-Disposition': f"attachment; filename*=UTF-8''import-batch-{id}-errors.csv"}
        return Response(stream.getvalue(), media_type='text/csv; charset=utf-8', headers=headers)

    @router.get('/import-templates/{kind}', dependencies=[reader])
    def template(kind: Literal['member', 'registration'], actor: int = reader):
        actual = 'MEMBER' if kind == 'member' else 'REGISTRATION'
        file_name = '会员导入模板.xlsx' if actual == 'MEMBER' else '报名导入模板.xlsx'
        headers = {'Content-Disposition': f"attachment; filename*=UTF-8''{quote(file_name)}"}
        return Response(_template_bytes(actual), media_type=XLSX_MIME, headers=headers)

    @router.post('/import-preview', status_code=201)
    def preview(request: Request, body: PreviewBody, actor: int = writer, db: Session = database):
        event = _event_row(db, body.event_id) if body.event_id is not None else None
        try:
            raw = base64.b64decode(body.content_b64, validate=True)
        except ValueError as exc:
            raise HTTPException(422) from exc
        parsed = _load_rows(body.import_type, body.file_name, raw)
        if body.import_type == 'MEMBER':
            records, valid, duplicate, error = _preview_member_rows(parsed, _branch_lookup(db), _type_lookup(db))
        else:
            records, valid, duplicate, error = _preview_registration_rows(parsed)
        digest = hashlib.sha256(raw).hexdigest()
        expires_at = datetime.now(timezone.utc) + timedelta(hours=BATCH_TTL_HOURS)
        batch = db.execute(text("""INSERT INTO import_batch
            (owner_id, import_type, event_id, template_version, file_name, file_digest,
             total_rows, valid_rows, duplicate_rows, error_rows, expires_at)
            VALUES (:owner_id, :import_type, :event_id, :template_version, :file_name, :file_digest,
                    :total_rows, :valid_rows, :duplicate_rows, :error_rows, :expires_at)
            RETURNING id"""), {
                'owner_id': actor,
                'import_type': body.import_type,
                'event_id': body.event_id,
                'template_version': TEMPLATE_VERSION,
                'file_name': body.file_name,
                'file_digest': digest,
                'total_rows': len(parsed),
                'valid_rows': valid,
                'duplicate_rows': duplicate,
                'error_rows': error,
                'expires_at': expires_at
            }).mappings().one()
        _store_preview_rows(db, batch['id'], records)
        append_audit(db, actor_id=actor, action='import.preview', target_type='import_batch',
                     target_id=batch['id'], reason=body.import_type.lower(), request_id=request.state.request_id,
                     detail={'import_type': body.import_type, 'event_id': body.event_id, 'total_rows': len(parsed),
                             'valid_rows': valid, 'duplicate_rows': duplicate, 'error_rows': error})
        db.commit()
        public = _batch_public(db, batch['id'], actor)
        public['error_items'] = _preview_errors(db, batch['id'])
        if event is not None:
            public['event_name'] = event['name']
        return _reply(request, public)

    @router.post('/import-batches/{id}/confirm')
    def confirm(request: Request, id: Id, body: ConfirmBody, actor: int = writer, db: Session = database):
        batch = db.execute(text("""SELECT
            b.id, b.owner_id, b.import_type, b.event_id, b.template_version, b.file_digest,
            b.status, b.confirm_key, b.payload_digest, b.expires_at, b.completed_at
            FROM import_batch b WHERE b.id=:id FOR UPDATE"""), {'id': id}).mappings().one_or_none()
        if batch is None or batch['owner_id'] != actor:
            raise HTTPException(404)
        digest = _payload_digest(batch)
        existing = db.execute(text("""SELECT id, payload_digest FROM import_batch
            WHERE owner_id=:owner_id AND confirm_key=:confirm_key
            AND confirm_key IS NOT NULL"""), {'owner_id': actor, 'confirm_key': body.confirm_key}).mappings().one_or_none()
        if existing is not None and existing['id'] != id:
            raise HTTPException(409)
        effective = 'EXPIRED' if batch['status'] == 'PREVIEWED' and batch['expires_at'] <= datetime.now(timezone.utc) else batch['status']
        if effective == 'COMPLETED':
            if batch['confirm_key'] == body.confirm_key and batch['payload_digest'] == digest:
                public = _batch_public(db, id, actor)
                public['error_items'] = _preview_errors(db, id)
                return _reply(request, public)
            raise HTTPException(409)
        if effective == 'EXPIRED':
            _cleanup_expired_batch(db, id)
            db.commit()
            raise HTTPException(409)

        event = None
        if batch['import_type'] == 'REGISTRATION':
            assert batch['event_id'] is not None
            event = _lock_event(db, batch['event_id'])
            if event['status'] != 'PUBLISHED' or event['effective_status'] != 'PUBLISHED':
                raise HTTPException(409)

        rows = db.execute(text("""SELECT id, row_no, phone_norm, payload_json, preview_status
            FROM import_row WHERE batch_id=:id ORDER BY row_no"""), {'id': id}).mappings().all()
        created = skipped = errors = 0
        branch_lookup = {}
        type_lookup = {}
        if batch['import_type'] == 'MEMBER':
            branch_lookup = _branch_lookup(db)
            type_lookup = _type_lookup(db)

        for row in rows:
            payload = row['payload_json'] or {}
            if row['preview_status'] == 'ERROR':
                errors += 1
                _mark_row(db, row['id'], status='ERROR')
                continue
            if row['preview_status'] == 'DUPLICATE':
                skipped += 1
                _mark_row(db, row['id'], status='SKIPPED_DUPLICATE')
                continue

            if batch['import_type'] == 'MEMBER':
                branch_names = payload.get('branch_names') or []
                type_label = payload.get('type_label')
                invalid_branch = next((name for name in branch_names if name not in branch_lookup or not branch_lookup[name]['enabled']), None)
                if invalid_branch is not None:
                    errors += 1
                    _mark_row(db, row['id'], status='ERROR', error_text=f'确认时分会不可用：{invalid_branch}')
                    continue
                if type_label is not None and (type_label not in type_lookup or not type_lookup[type_label]['enabled']):
                    errors += 1
                    _mark_row(db, row['id'], status='ERROR', error_text=f'确认时会员类型不可用：{type_label}')
                    continue
                member_id = _insert_member(
                    db,
                    payload,
                    [branch_lookup[name]['id'] for name in branch_names],
                    type_lookup[type_label]['id'] if type_label else None
                )
                if member_id is None:
                    skipped += 1
                    _mark_row(db, row['id'], status='SKIPPED_DUPLICATE', error_text='业务表中已存在该手机号，未覆盖旧档')
                else:
                    created += 1
                    _mark_row(db, row['id'], status='CREATED')
            else:
                assert batch['event_id'] is not None
                registration_id = _insert_registration(db, batch['event_id'], payload)
                if registration_id is None:
                    skipped += 1
                    _mark_row(db, row['id'], status='SKIPPED_DUPLICATE', error_text='本场已存在该手机号报名，未覆盖旧档')
                else:
                    created += 1
                    _mark_row(db, row['id'], status='CREATED')

        db.execute(text("""UPDATE import_batch
            SET status='COMPLETED', confirm_key=:confirm_key, payload_digest=:payload_digest,
                result_created=:result_created, result_skipped=:result_skipped, result_errors=:result_errors,
                completed_at=now(), updated_at=now()
            WHERE id=:id"""), {
                'id': id,
                'confirm_key': body.confirm_key,
                'payload_digest': digest,
                'result_created': created,
                'result_skipped': skipped,
                'result_errors': errors
            })
        append_audit(db, actor_id=actor, action='import.confirm', target_type='import_batch',
                     target_id=id, reason=batch['import_type'].lower(), request_id=request.state.request_id,
                     detail={'import_type': batch['import_type'], 'event_id': batch['event_id'],
                             'result_created': created, 'result_skipped': skipped, 'result_errors': errors})
        db.commit()
        public = _batch_public(db, id, actor)
        public['error_items'] = _preview_errors(db, id)
        if event is not None:
            public['event_name'] = event['name']
        return _reply(request, public)

    return router
