import { ApiError, pageQuery, requestBinary, requestData, type Page } from './api.ts'

type Id = number | string
export interface User { id: Id; username: string; role: 'SUPER' | 'ASSISTANT'; must_change_password: boolean }
export interface Session { user: User; csrf_token: string }
export interface Account extends User { enabled: boolean; deleted_at: string | null }
export interface Audit { id: Id; created_at: string; actor_id: Id | null; action: string; target_type: string; target_id: Id | null; reason: string; request_id: string; detail_json: Record<string, unknown> }
export interface BranchRef { id: Id; name: string; enabled: boolean }
export interface Member {
  id: Id
  name: string
  phone_norm: string
  gender: 'MALE' | 'FEMALE'
  employer: string | null
  major: string | null
  graduation_year: number | null
  type_id: Id | null
  type_label: string | null
  enabled: boolean
  deleted_at: string | null
  version: number
  updated_at: string
  branches: BranchRef[]
}
export interface Branch {
  id: Id
  name: string
  contact: string | null
  remark: string | null
  enabled: boolean
  member_count: number
  updated_at: string
}
export interface MemberType {
  id: Id
  label: string
  sort_no: number
  enabled: boolean
  member_count: number
  updated_at: string
}
export interface MemberCenterOverview {
  members_total: number
  enabled_members: number
  branches_total: number
  disabled_types: number
}
export interface EventCenterOverview {
  drafts_total: number
  published_total: number
  live_total: number
  ended_total: number
}
export interface EventSummary {
  id: Id
  name: string
  venue: string
  description: string | null
  timezone: string
  start_at: string
  end_at: string
  checkin_start: string
  checkin_end: string
  status: 'DRAFT' | 'PUBLISHED' | 'ENDED' | 'CANCELLED'
  effective_status: 'DRAFT' | 'PUBLISHED' | 'ENDED' | 'CANCELLED'
  allow_walk_in: boolean
  registration_total: number
  walk_in_total: number
  valid_checkins: number
  tools_total: number
  updated_at: string
  is_writable: boolean
}
export interface EventDetail extends EventSummary {
  is_checkin_open: boolean
}
export interface EventFilters {
  q?: string
  status?: 'draft' | 'published' | 'live' | 'ended' | 'cancelled' | 'all'
}
export interface EventPayload {
  name: string
  venue: string
  description?: string | null
  timezone: string
  start_at: string
  end_at: string
  checkin_start: string
  checkin_end: string
  allow_walk_in: boolean
}
export interface CurrentMemberMatch {
  matched: boolean
  member_name: string | null
  type_label: string | null
  branches: BranchRef[]
}
export interface EventRegistration {
  id: Id
  event_id: Id
  name: string
  phone_norm: string
  major: string | null
  graduation_year: number | null
  entry_method: 'SELECT' | 'MANUAL' | 'IMPORT' | 'WALK_IN'
  deleted_at: string | null
  updated_at: string
  current_match: CurrentMemberMatch
}
export interface RegistrationFilters {
  match?: 'matched' | 'unmatched' | 'all'
  status?: 'active' | 'deleted' | 'all'
}
export interface RegistrationPayload {
  name: string
  phone: string
  major?: string | null
  graduation_year?: number | null
  entry_method: 'SELECT' | 'MANUAL' | 'IMPORT' | 'WALK_IN'
}
export interface RegistrationUpdatePayload {
  name: string
  phone: string
  major?: string | null
  graduation_year?: number | null
  reason: string
}
export interface ReasonPayload {
  reason: string
}
export interface EventCheckin {
  id: Id
  registration_id: Id
  name: string
  phone_norm: string
  major: string | null
  graduation_year: number | null
  entry_method: 'SELECT' | 'MANUAL' | 'IMPORT' | 'WALK_IN'
  checked_at: string
  revoked_at: string | null
  revoke_reason: string | null
  receipt_version: number
  current_match: CurrentMemberMatch
}
export interface CheckinFilters {
  q?: string
  match?: 'matched' | 'unmatched' | 'all'
  status?: 'active' | 'revoked' | 'all'
  entry?: 'select' | 'manual' | 'import' | 'walk_in' | 'all'
}
export interface EventTool {
  id: Id
  event_id: Id
  tool_type: string
  name: string
  enabled: boolean
  updated_at: string
}
export interface EventCheckinTool {
  tool_id: Id | null
  event_id: Id
  tool_type: string
  name: string
  enabled: boolean
  updated_at: string | null
  has_token: boolean
  token_version: number
  token_expires_at: string | null
  public_path: string | null
  is_open: boolean
  allow_walk_in: boolean
  valid_checkins: number
  revoked_checkins: number
  walk_in_checkins: number
  pending_anomalies: number
}
export interface LotteryTool {
  id: Id
  event_id: Id
  tool_type: string
  name: string
  enabled: boolean
  updated_at: string
  screen_path: string
  event_name: string
  event_venue: string
  timezone: string
  event_status: 'DRAFT' | 'PUBLISHED' | 'ENDED' | 'CANCELLED'
  effective_status: 'DRAFT' | 'PUBLISHED' | 'ENDED' | 'CANCELLED'
  prize_total: number
  active_winners: number
  eligible_candidates: number
  last_draw_at: string | null
  has_background: boolean
  background_name: string | null
  background_updated_at: string | null
  background_digest: string | null
}
export interface LotteryToolPayload {
  name: string
  enabled: boolean
}
export interface LotteryBackgroundPayload {
  file_name: string
  content_b64: string
}
export interface LotteryPrize {
  id: Id
  event_id: Id
  tool_id: Id
  name: string
  description: string | null
  quota: number
  sort_no: number
  updated_at: string
  drawn_count: number
  remaining_count: number
  candidate_count: number
  frozen: boolean
  status: 'UNDRAWN' | 'PARTIAL' | 'FULL'
}
export interface LotteryPrizePayload {
  name: string
  description?: string | null
  quota: number
  sort_no: number
}
export interface LotteryWinner {
  id: Id
  checkin_id: Id
  ordinal: number
  name: string
  phone_norm: string
  revoked_at: string | null
  revoke_reason: string | null
}
export interface LotteryDraw {
  id: Id
  event_id: Id
  tool_id: Id
  prize_id: Id
  prize_name: string
  operator_id: Id
  operator_username: string
  request_key: string
  draw_count: number
  candidate_count: number
  created_at: string
  winners: LotteryWinner[]
}
export interface LotteryResults {
  tool: LotteryTool
  prizes: LotteryPrize[]
  draws: LotteryDraw[]
}
export interface LotteryDrawPayload {
  prize_id: Id
  count: number
  request_key: string
}
export interface LotteryScreenWinner {
  id: Id
  ordinal: number
  name_masked: string
  phone_masked: string
  revoked_at: string | null
}
export interface LotteryScreenDraw {
  id: Id
  prize_id: Id
  prize_name: string
  draw_count: number
  candidate_count: number
  created_at: string
  winners: LotteryScreenWinner[]
}
export interface LotteryScreen {
  tool: LotteryTool
  prizes: LotteryPrize[]
  draws: LotteryScreenDraw[]
}
export interface PublicCheckinEvent {
  id: Id
  name: string
  venue: string
  description: string | null
  timezone: string
  start_at: string
  end_at: string
  checkin_start: string
  checkin_end: string
  status: 'DRAFT' | 'PUBLISHED' | 'ENDED' | 'CANCELLED'
  effective_status: 'DRAFT' | 'PUBLISHED' | 'ENDED' | 'CANCELLED'
  allow_walk_in: boolean
  is_checkin_open: boolean
}
export interface PublicCheckinReceipt {
  checkin_id: Id
  name_masked: string
  phone_masked: string
  checked_at: string
}
export interface PublicCheckinState {
  event: PublicCheckinEvent
  can_submit: boolean
  privacy_notice: string
  receipt: PublicCheckinReceipt | null
}
export interface PublicCheckinSubmitPayload {
  name: string
  phone: string
  major?: string | null
  graduation_year?: number | null
}
export interface ImportCenterOverview {
  total_batches: number
  pending_batches: number
  completed_batches: number
  expired_batches: number
}
export interface ImportBatchError {
  row_no: number
  preview_status: 'VALID' | 'DUPLICATE' | 'ERROR'
  confirm_status: 'CREATED' | 'SKIPPED_DUPLICATE' | 'ERROR' | null
  error_text: string | null
}
export interface ImportBatchSummary {
  id: Id
  import_type: 'MEMBER' | 'REGISTRATION'
  event_id: Id | null
  event_name: string | null
  owner_id: Id
  owner_username: string
  file_name: string
  total_rows: number
  valid_rows: number
  duplicate_rows: number
  error_rows: number
  result_created: number
  result_skipped: number
  result_errors: number
  status: 'PREVIEWED' | 'COMPLETED' | 'EXPIRED'
  expires_at: string
  completed_at: string | null
  created_at: string
  updated_at: string
  is_owner: boolean
}
export interface ImportBatchDetail extends ImportBatchSummary {
  template_version: string
  file_digest: string
  confirm_key: string | null
  error_items: ImportBatchError[]
}
export interface ImportBatchFilters {
  kind?: 'all' | 'member' | 'registration'
}
export interface MemberFilters {
  name?: string
  phone?: string
  branch_id?: Id | null
  type_id?: Id | null
  status?: 'active' | 'disabled' | 'deleted' | 'all'
}
export interface MemberPayload {
  name: string
  phone: string
  gender: 'MALE' | 'FEMALE'
  employer?: string | null
  major?: string | null
  graduation_year?: number | null
  type_id?: Id | null
  branch_ids: Id[]
  enabled: boolean
}
export interface MemberUpdatePayload extends MemberPayload { version: number }
export interface BranchPayload {
  name: string
  contact?: string | null
  remark?: string | null
  enabled: boolean
}
export interface MemberTypePayload {
  label: string
  sort_no: number
  enabled: boolean
}

function object(data: unknown): Record<string, unknown> {
  if (!data || typeof data !== 'object' || Array.isArray(data)) throw Error('object')
  return data as Record<string, unknown>
}
function validId(id: unknown): id is Id {
  return typeof id === 'number' ? Number.isSafeInteger(id) && id > 0 :
    typeof id === 'string' && /^[1-9][0-9]{0,18}$/.test(id) && BigInt(id) <= 9223372036854775807n
}
function user(data: unknown): User {
  const { id, username, role, must_change_password } = object(data)
  if (!validId(id) || typeof username !== 'string' || !['SUPER', 'ASSISTANT'].includes(String(role)) || typeof must_change_password !== 'boolean') throw Error('user')
  return { id, username, role: role as User['role'], must_change_password }
}
function session(data: unknown): Session {
  const row = object(data)
  if (typeof row.csrf_token !== 'string' || !row.csrf_token) throw Error('csrf')
  return { user: user(row.user), csrf_token: row.csrf_token }
}
function decodePage<T>(decode: (data: unknown) => T) {
  return (data: unknown): Page<T> => {
    const { items, page, size, total } = object(data)
    if (!Array.isArray(items) || typeof page !== 'number' || typeof size !== 'number' || typeof total !== 'number' || !Number.isSafeInteger(total) || total < 0) throw Error('page')
    pageQuery(page, size)
    return { items: items.map(decode), page, size, total }
  }
}
function arrayOf<T>(decode: (data: unknown) => T) {
  return (data: unknown): T[] => {
    if (!Array.isArray(data)) throw Error('array')
    return data.map(decode)
  }
}
function account(data: unknown): Account {
  const { enabled, deleted_at } = object(data)
  if (typeof enabled !== 'boolean' || (deleted_at !== null && typeof deleted_at !== 'string')) throw Error('account')
  return { ...user(data), enabled, deleted_at }
}
function audit(data: unknown): Audit {
  const { id, created_at, actor_id, action, target_type, target_id, reason, request_id, detail_json } = object(data)
  if (!validId(id) || (actor_id !== null && !validId(actor_id)) || (target_id !== null && !validId(target_id)) ||
    typeof action !== 'string' || typeof created_at !== 'string' || typeof target_type !== 'string' || typeof reason !== 'string' || typeof request_id !== 'string') throw Error('audit')
  return { id, created_at, actor_id, action, target_type, target_id, reason, request_id, detail_json: object(detail_json) }
}
function numeric(value: unknown, label: string) {
  if (typeof value !== 'number' || !Number.isSafeInteger(value) || value < 0) throw Error(label)
  return value
}
function branchRef(data: unknown): BranchRef {
  const { id, name, enabled } = object(data)
  if (!validId(id) || typeof name !== 'string' || typeof enabled !== 'boolean') throw Error('branchRef')
  return { id, name, enabled }
}
function member(data: unknown): Member {
  const row = object(data)
  const { id, name, phone_norm, gender, employer, major, graduation_year, type_id, type_label,
    enabled, deleted_at, version, updated_at, branches } = row
  const versionNo = typeof version === 'number' ? version : NaN
  if (!validId(id) || typeof name !== 'string' || typeof phone_norm !== 'string' || !['MALE', 'FEMALE'].includes(String(gender)) ||
    (employer !== null && typeof employer !== 'string') || (major !== null && typeof major !== 'string') ||
    (graduation_year !== null && !Number.isSafeInteger(graduation_year)) || (type_id !== null && !validId(type_id)) ||
    (type_label !== null && typeof type_label !== 'string') || typeof enabled !== 'boolean' ||
    (deleted_at !== null && typeof deleted_at !== 'string') || !Number.isSafeInteger(versionNo) || versionNo < 1 ||
    typeof updated_at !== 'string' || !Array.isArray(branches)) throw Error('member')
  return {
    id, name, phone_norm, gender: gender as Member['gender'], employer, major,
    graduation_year: graduation_year as number | null, type_id, type_label,
    enabled, deleted_at, version: versionNo, updated_at, branches: branches.map(branchRef)
  }
}
function branch(data: unknown): Branch {
  const row = object(data)
  const { id, name, contact, remark, enabled, member_count, updated_at } = row
  const count = typeof member_count === 'number' ? member_count : NaN
  if (!validId(id) || typeof name !== 'string' || (contact !== null && typeof contact !== 'string') ||
    (remark !== null && typeof remark !== 'string') || typeof enabled !== 'boolean' ||
    !Number.isSafeInteger(count) || count < 0 || typeof updated_at !== 'string') throw Error('branch')
  return { id, name, contact, remark, enabled, member_count: count, updated_at }
}
function memberType(data: unknown): MemberType {
  const row = object(data)
  const { id, label, sort_no, enabled, member_count, updated_at } = row
  const sort = typeof sort_no === 'number' ? sort_no : NaN
  const count = typeof member_count === 'number' ? member_count : NaN
  if (!validId(id) || typeof label !== 'string' || !Number.isSafeInteger(sort) || sort < 0 ||
    typeof enabled !== 'boolean' || !Number.isSafeInteger(count) || count < 0 ||
    typeof updated_at !== 'string') throw Error('memberType')
  return { id, label, sort_no: sort, enabled, member_count: count, updated_at }
}
function overview(data: unknown): MemberCenterOverview {
  const row = object(data)
  return {
    members_total: numeric(row.members_total, 'members_total'),
    enabled_members: numeric(row.enabled_members, 'enabled_members'),
    branches_total: numeric(row.branches_total, 'branches_total'),
    disabled_types: numeric(row.disabled_types, 'disabled_types')
  }
}
function eventCenterOverview(data: unknown): EventCenterOverview {
  const row = object(data)
  return {
    drafts_total: numeric(row.drafts_total, 'drafts_total'),
    published_total: numeric(row.published_total, 'published_total'),
    live_total: numeric(row.live_total, 'live_total'),
    ended_total: numeric(row.ended_total, 'ended_total')
  }
}
function eventSummary(data: unknown): EventSummary {
  const row = object(data)
  const { id, name, venue, description, timezone, start_at, end_at, checkin_start, checkin_end,
    status, effective_status, allow_walk_in, registration_total, walk_in_total, valid_checkins, tools_total, updated_at, is_writable } = row
  const registrationTotal = typeof registration_total === 'number' ? registration_total : NaN
  const walkInTotal = typeof walk_in_total === 'number' ? walk_in_total : NaN
  const validCheckins = typeof valid_checkins === 'number' ? valid_checkins : NaN
  const toolsTotal = typeof tools_total === 'number' ? tools_total : NaN
  if (!validId(id) || typeof name !== 'string' || typeof venue !== 'string' || (description !== null && typeof description !== 'string') ||
    typeof timezone !== 'string' || typeof start_at !== 'string' || typeof end_at !== 'string' ||
    typeof checkin_start !== 'string' || typeof checkin_end !== 'string' ||
    !['DRAFT', 'PUBLISHED', 'ENDED', 'CANCELLED'].includes(String(status)) ||
    !['DRAFT', 'PUBLISHED', 'ENDED', 'CANCELLED'].includes(String(effective_status)) ||
    typeof allow_walk_in !== 'boolean' || !Number.isSafeInteger(registrationTotal) || registrationTotal < 0 ||
    !Number.isSafeInteger(walkInTotal) || walkInTotal < 0 ||
    !Number.isSafeInteger(validCheckins) || validCheckins < 0 ||
    !Number.isSafeInteger(toolsTotal) || toolsTotal < 0 ||
    typeof updated_at !== 'string' || typeof is_writable !== 'boolean') throw Error('eventSummary')
  return {
    id, name, venue, description, timezone, start_at, end_at, checkin_start, checkin_end,
    status: status as EventSummary['status'], effective_status: effective_status as EventSummary['effective_status'],
    allow_walk_in, registration_total: registrationTotal, walk_in_total: walkInTotal,
    valid_checkins: validCheckins, tools_total: toolsTotal, updated_at, is_writable
  }
}
function eventDetail(data: unknown): EventDetail {
  const row = object(data)
  const { is_checkin_open } = row
  if (typeof is_checkin_open !== 'boolean') throw Error('eventDetail')
  return { ...eventSummary(data), is_checkin_open }
}
function currentMemberMatch(data: unknown): CurrentMemberMatch {
  const row = object(data)
  const { matched, member_name, type_label, branches } = row
  if (typeof matched !== 'boolean' || (member_name !== null && typeof member_name !== 'string') ||
    (type_label !== null && typeof type_label !== 'string') || !Array.isArray(branches)) throw Error('currentMemberMatch')
  return { matched, member_name, type_label, branches: branches.map(branchRef) }
}
function eventRegistration(data: unknown): EventRegistration {
  const row = object(data)
  const { id, event_id, name, phone_norm, major, graduation_year, entry_method, deleted_at, updated_at, current_match } = row
  if (!validId(id) || !validId(event_id) || typeof name !== 'string' || typeof phone_norm !== 'string' ||
    (major !== null && typeof major !== 'string') || (graduation_year !== null && !Number.isSafeInteger(graduation_year)) ||
    !['SELECT', 'MANUAL', 'IMPORT', 'WALK_IN'].includes(String(entry_method)) ||
    (deleted_at !== null && typeof deleted_at !== 'string') || typeof updated_at !== 'string') throw Error('eventRegistration')
  return {
    id, event_id, name, phone_norm, major,
    graduation_year: graduation_year as number | null,
    entry_method: entry_method as EventRegistration['entry_method'],
    deleted_at, updated_at, current_match: currentMemberMatch(current_match)
  }
}
function eventCheckin(data: unknown): EventCheckin {
  const row = object(data)
  const { id, registration_id, name, phone_norm, major, graduation_year, entry_method,
    checked_at, revoked_at, revoke_reason, receipt_version, current_match } = row
  const receiptVersion = typeof receipt_version === 'number' ? receipt_version : NaN
  if (!validId(id) || !validId(registration_id) || typeof name !== 'string' || typeof phone_norm !== 'string' ||
    (major !== null && typeof major !== 'string') || (graduation_year !== null && !Number.isSafeInteger(graduation_year)) ||
    !['SELECT', 'MANUAL', 'IMPORT', 'WALK_IN'].includes(String(entry_method)) ||
    typeof checked_at !== 'string' || (revoked_at !== null && typeof revoked_at !== 'string') ||
    (revoke_reason !== null && typeof revoke_reason !== 'string') ||
    !Number.isSafeInteger(receiptVersion) || receiptVersion < 1) throw Error('eventCheckin')
  return {
    id, registration_id, name, phone_norm, major,
    graduation_year: graduation_year as number | null,
    entry_method: entry_method as EventCheckin['entry_method'],
    checked_at, revoked_at, revoke_reason, receipt_version: receiptVersion, current_match: currentMemberMatch(current_match)
  }
}
function eventTool(data: unknown): EventTool {
  const row = object(data)
  const { id, event_id, tool_type, name, enabled, updated_at } = row
  if (!validId(id) || !validId(event_id) || typeof tool_type !== 'string' || typeof name !== 'string' ||
    typeof enabled !== 'boolean' || typeof updated_at !== 'string') throw Error('eventTool')
  return { id, event_id, tool_type, name, enabled, updated_at }
}
function eventCheckinTool(data: unknown): EventCheckinTool {
  const row = object(data)
  const { tool_id, event_id, tool_type, name, enabled, updated_at, has_token, token_version,
    token_expires_at, public_path, is_open, allow_walk_in, valid_checkins, revoked_checkins,
    walk_in_checkins, pending_anomalies } = row
  const tokenVersion = typeof token_version === 'number' ? token_version : NaN
  const validCheckins = typeof valid_checkins === 'number' ? valid_checkins : NaN
  const revokedCheckins = typeof revoked_checkins === 'number' ? revoked_checkins : NaN
  const walkInCheckins = typeof walk_in_checkins === 'number' ? walk_in_checkins : NaN
  const pendingAnomalies = typeof pending_anomalies === 'number' ? pending_anomalies : NaN
  if ((tool_id !== null && !validId(tool_id)) || !validId(event_id) || typeof tool_type !== 'string' ||
    typeof name !== 'string' || typeof enabled !== 'boolean' || (updated_at !== null && typeof updated_at !== 'string') ||
    typeof has_token !== 'boolean' || !Number.isSafeInteger(tokenVersion) || tokenVersion < 1 ||
    (token_expires_at !== null && typeof token_expires_at !== 'string') ||
    (public_path !== null && typeof public_path !== 'string') || typeof is_open !== 'boolean' ||
    typeof allow_walk_in !== 'boolean' || !Number.isSafeInteger(validCheckins) || validCheckins < 0 ||
    !Number.isSafeInteger(revokedCheckins) || revokedCheckins < 0 ||
    !Number.isSafeInteger(walkInCheckins) || walkInCheckins < 0 ||
    !Number.isSafeInteger(pendingAnomalies) || pendingAnomalies < 0) throw Error('eventCheckinTool')
  return {
    tool_id, event_id, tool_type, name, enabled, updated_at, has_token, token_version: tokenVersion,
    token_expires_at, public_path, is_open, allow_walk_in, valid_checkins: validCheckins,
    revoked_checkins: revokedCheckins, walk_in_checkins: walkInCheckins, pending_anomalies: pendingAnomalies
  }
}
function lotteryTool(data: unknown): LotteryTool {
  const row = object(data)
  const { id, event_id, tool_type, name, enabled, updated_at, screen_path, event_name, event_venue, timezone,
    event_status, effective_status, prize_total, active_winners, eligible_candidates, last_draw_at, has_background,
    background_name, background_updated_at, background_digest } = row
  const prizeTotal = typeof prize_total === 'number' ? prize_total : NaN
  const activeWinners = typeof active_winners === 'number' ? active_winners : NaN
  const eligibleCandidates = typeof eligible_candidates === 'number' ? eligible_candidates : NaN
  if (!validId(id) || !validId(event_id) || typeof tool_type !== 'string' || typeof name !== 'string' ||
    typeof enabled !== 'boolean' || typeof updated_at !== 'string' || typeof screen_path !== 'string' ||
    typeof event_name !== 'string' || typeof event_venue !== 'string' || typeof timezone !== 'string' ||
    !['DRAFT', 'PUBLISHED', 'ENDED', 'CANCELLED'].includes(String(event_status)) ||
    !['DRAFT', 'PUBLISHED', 'ENDED', 'CANCELLED'].includes(String(effective_status)) ||
    !Number.isSafeInteger(prizeTotal) || prizeTotal < 0 ||
    !Number.isSafeInteger(activeWinners) || activeWinners < 0 ||
    !Number.isSafeInteger(eligibleCandidates) || eligibleCandidates < 0 ||
    (last_draw_at !== null && typeof last_draw_at !== 'string') || typeof has_background !== 'boolean' ||
    (background_name !== null && typeof background_name !== 'string') ||
    (background_updated_at !== null && typeof background_updated_at !== 'string') ||
    (background_digest !== null && typeof background_digest !== 'string')) throw Error('lotteryTool')
  return {
    id, event_id, tool_type, name, enabled, updated_at, screen_path, event_name, event_venue, timezone,
    event_status: event_status as LotteryTool['event_status'],
    effective_status: effective_status as LotteryTool['effective_status'],
    prize_total: prizeTotal,
    active_winners: activeWinners,
    eligible_candidates: eligibleCandidates,
    last_draw_at,
    has_background,
    background_name,
    background_updated_at,
    background_digest
  }
}
function lotteryPrize(data: unknown): LotteryPrize {
  const row = object(data)
  const { id, event_id, tool_id, name, description, quota, sort_no, updated_at,
    drawn_count, remaining_count, candidate_count, frozen, status } = row
  const quotaValue = typeof quota === 'number' ? quota : NaN
  const sortNo = typeof sort_no === 'number' ? sort_no : NaN
  const drawnCount = typeof drawn_count === 'number' ? drawn_count : NaN
  const remainingCount = typeof remaining_count === 'number' ? remaining_count : NaN
  const candidateCount = typeof candidate_count === 'number' ? candidate_count : NaN
  if (!validId(id) || !validId(event_id) || !validId(tool_id) || typeof name !== 'string' ||
    (description !== null && typeof description !== 'string') || !Number.isSafeInteger(quotaValue) || quotaValue < 1 ||
    !Number.isSafeInteger(sortNo) || sortNo < 1 || typeof updated_at !== 'string' ||
    !Number.isSafeInteger(drawnCount) || drawnCount < 0 ||
    !Number.isSafeInteger(remainingCount) || remainingCount < 0 ||
    !Number.isSafeInteger(candidateCount) || candidateCount < 0 ||
    typeof frozen !== 'boolean' || !['UNDRAWN', 'PARTIAL', 'FULL'].includes(String(status))) throw Error('lotteryPrize')
  return {
    id, event_id, tool_id, name, description, quota: quotaValue, sort_no: sortNo, updated_at,
    drawn_count: drawnCount, remaining_count: remainingCount, candidate_count: candidateCount, frozen,
    status: status as LotteryPrize['status']
  }
}
function lotteryWinner(data: unknown): LotteryWinner {
  const row = object(data)
  const { id, checkin_id, ordinal, name, phone_norm, revoked_at, revoke_reason } = row
  const ordinalValue = typeof ordinal === 'number' ? ordinal : NaN
  if (!validId(id) || !validId(checkin_id) || !Number.isSafeInteger(ordinalValue) || ordinalValue < 1 ||
    typeof name !== 'string' || typeof phone_norm !== 'string' ||
    (revoked_at !== null && typeof revoked_at !== 'string') ||
    (revoke_reason !== null && typeof revoke_reason !== 'string')) throw Error('lotteryWinner')
  return { id, checkin_id, ordinal: ordinalValue, name, phone_norm, revoked_at, revoke_reason }
}
function lotteryDraw(data: unknown): LotteryDraw {
  const row = object(data)
  const { id, event_id, tool_id, prize_id, prize_name, operator_id, operator_username,
    request_key, draw_count, candidate_count, created_at, winners } = row
  const drawCount = typeof draw_count === 'number' ? draw_count : NaN
  const candidateCount = typeof candidate_count === 'number' ? candidate_count : NaN
  if (!validId(id) || !validId(event_id) || !validId(tool_id) || !validId(prize_id) ||
    typeof prize_name !== 'string' || !validId(operator_id) || typeof operator_username !== 'string' ||
    typeof request_key !== 'string' || !Number.isSafeInteger(drawCount) || drawCount < 1 ||
    !Number.isSafeInteger(candidateCount) || candidateCount < 0 || typeof created_at !== 'string' ||
    !Array.isArray(winners)) throw Error('lotteryDraw')
  return {
    id, event_id, tool_id, prize_id, prize_name, operator_id, operator_username,
    request_key, draw_count: drawCount, candidate_count: candidateCount, created_at, winners: winners.map(lotteryWinner)
  }
}
function lotteryResults(data: unknown): LotteryResults {
  const row = object(data)
  const { tool, prizes, draws } = row
  if (!Array.isArray(prizes) || !Array.isArray(draws)) throw Error('lotteryResults')
  return {
    tool: lotteryTool(tool),
    prizes: prizes.map(lotteryPrize),
    draws: draws.map(lotteryDraw)
  }
}
function lotteryScreenWinner(data: unknown): LotteryScreenWinner {
  const row = object(data)
  const { id, ordinal, name_masked, phone_masked, revoked_at } = row
  const ordinalValue = typeof ordinal === 'number' ? ordinal : NaN
  if (!validId(id) || !Number.isSafeInteger(ordinalValue) || ordinalValue < 1 ||
    typeof name_masked !== 'string' || typeof phone_masked !== 'string' ||
    (revoked_at !== null && typeof revoked_at !== 'string')) throw Error('lotteryScreenWinner')
  return { id, ordinal: ordinalValue, name_masked, phone_masked, revoked_at }
}
function lotteryScreenDraw(data: unknown): LotteryScreenDraw {
  const row = object(data)
  const { id, prize_id, prize_name, draw_count, candidate_count, created_at, winners } = row
  const drawCount = typeof draw_count === 'number' ? draw_count : NaN
  const candidateCount = typeof candidate_count === 'number' ? candidate_count : NaN
  if (!validId(id) || !validId(prize_id) || typeof prize_name !== 'string' ||
    !Number.isSafeInteger(drawCount) || drawCount < 1 ||
    !Number.isSafeInteger(candidateCount) || candidateCount < 0 ||
    typeof created_at !== 'string' || !Array.isArray(winners)) throw Error('lotteryScreenDraw')
  return { id, prize_id, prize_name, draw_count: drawCount, candidate_count: candidateCount, created_at, winners: winners.map(lotteryScreenWinner) }
}
function lotteryScreen(data: unknown): LotteryScreen {
  const row = object(data)
  const { tool, prizes, draws } = row
  if (!Array.isArray(prizes) || !Array.isArray(draws)) throw Error('lotteryScreen')
  return {
    tool: lotteryTool(tool),
    prizes: prizes.map(lotteryPrize),
    draws: draws.map(lotteryScreenDraw)
  }
}
function publicCheckinEvent(data: unknown): PublicCheckinEvent {
  const row = object(data)
  const { id, name, venue, description, timezone, start_at, end_at, checkin_start, checkin_end,
    status, effective_status, allow_walk_in, is_checkin_open } = row
  if (!validId(id) || typeof name !== 'string' || typeof venue !== 'string' ||
    (description !== null && typeof description !== 'string') || typeof timezone !== 'string' ||
    typeof start_at !== 'string' || typeof end_at !== 'string' || typeof checkin_start !== 'string' ||
    typeof checkin_end !== 'string' || !['DRAFT', 'PUBLISHED', 'ENDED', 'CANCELLED'].includes(String(status)) ||
    !['DRAFT', 'PUBLISHED', 'ENDED', 'CANCELLED'].includes(String(effective_status)) ||
    typeof allow_walk_in !== 'boolean' || typeof is_checkin_open !== 'boolean') throw Error('publicCheckinEvent')
  return {
    id, name, venue, description, timezone, start_at, end_at, checkin_start, checkin_end,
    status: status as PublicCheckinEvent['status'],
    effective_status: effective_status as PublicCheckinEvent['effective_status'],
    allow_walk_in, is_checkin_open
  }
}
function publicCheckinReceipt(data: unknown): PublicCheckinReceipt {
  const row = object(data)
  const { checkin_id, name_masked, phone_masked, checked_at } = row
  if (!validId(checkin_id) || typeof name_masked !== 'string' || typeof phone_masked !== 'string' ||
    typeof checked_at !== 'string') throw Error('publicCheckinReceipt')
  return { checkin_id, name_masked, phone_masked, checked_at }
}
function publicCheckinState(data: unknown): PublicCheckinState {
  const row = object(data)
  const { event, can_submit, privacy_notice, receipt } = row
  if (typeof can_submit !== 'boolean' || typeof privacy_notice !== 'string' || (receipt !== null && typeof receipt !== 'object')) {
    throw Error('publicCheckinState')
  }
  return {
    event: publicCheckinEvent(event),
    can_submit,
    privacy_notice,
    receipt: receipt === null ? null : publicCheckinReceipt(receipt)
  }
}
function importOverview(data: unknown): ImportCenterOverview {
  const row = object(data)
  return {
    total_batches: numeric(row.total_batches, 'total_batches'),
    pending_batches: numeric(row.pending_batches, 'pending_batches'),
    completed_batches: numeric(row.completed_batches, 'completed_batches'),
    expired_batches: numeric(row.expired_batches, 'expired_batches')
  }
}
function importBatchError(data: unknown): ImportBatchError {
  const row = object(data)
  const { row_no, preview_status, confirm_status, error_text } = row
  if (typeof row_no !== 'number' || !Number.isSafeInteger(row_no) || row_no < 2 ||
    !['VALID', 'DUPLICATE', 'ERROR'].includes(String(preview_status)) ||
    (confirm_status !== null && !['CREATED', 'SKIPPED_DUPLICATE', 'ERROR'].includes(String(confirm_status))) ||
    (error_text !== null && typeof error_text !== 'string')) throw Error('importBatchError')
  return {
    row_no,
    preview_status: preview_status as ImportBatchError['preview_status'],
    confirm_status: confirm_status as ImportBatchError['confirm_status'],
    error_text
  }
}
function importBatchSummary(data: unknown): ImportBatchSummary {
  const row = object(data)
  const { id, import_type, event_id, event_name, owner_id, owner_username, file_name,
    total_rows, valid_rows, duplicate_rows, error_rows,
    result_created, result_skipped, result_errors,
    status, expires_at, completed_at, created_at, updated_at, is_owner } = row
  const totalRows = numeric(total_rows, 'total_rows')
  const validRows = numeric(valid_rows, 'valid_rows')
  const duplicateRows = numeric(duplicate_rows, 'duplicate_rows')
  const errorRows = numeric(error_rows, 'error_rows')
  const resultCreated = numeric(result_created, 'result_created')
  const resultSkipped = numeric(result_skipped, 'result_skipped')
  const resultErrors = numeric(result_errors, 'result_errors')
  if (!validId(id) || !['MEMBER', 'REGISTRATION'].includes(String(import_type)) ||
    (event_id !== null && !validId(event_id)) || (event_name !== null && typeof event_name !== 'string') ||
    !validId(owner_id) || typeof owner_username !== 'string' || typeof file_name !== 'string' ||
    !['PREVIEWED', 'COMPLETED', 'EXPIRED'].includes(String(status)) ||
    typeof expires_at !== 'string' || (completed_at !== null && typeof completed_at !== 'string') ||
    typeof created_at !== 'string' || typeof updated_at !== 'string' || typeof is_owner !== 'boolean') throw Error('importBatchSummary')
  return {
    id,
    import_type: import_type as ImportBatchSummary['import_type'],
    event_id,
    event_name,
    owner_id,
    owner_username,
    file_name,
    total_rows: totalRows,
    valid_rows: validRows,
    duplicate_rows: duplicateRows,
    error_rows: errorRows,
    result_created: resultCreated,
    result_skipped: resultSkipped,
    result_errors: resultErrors,
    status: status as ImportBatchSummary['status'],
    expires_at,
    completed_at,
    created_at,
    updated_at,
    is_owner
  }
}
function importBatchDetail(data: unknown): ImportBatchDetail {
  const row = object(data)
  const { template_version, file_digest, confirm_key, error_items } = row
  if (typeof template_version !== 'string' || typeof file_digest !== 'string' ||
    (confirm_key !== null && typeof confirm_key !== 'string') || !Array.isArray(error_items)) throw Error('importBatchDetail')
  return {
    ...importBatchSummary(data),
    template_version,
    file_digest,
    confirm_key,
    error_items: error_items.map(importBatchError)
  }
}

const ignore = () => undefined
function target(id: Id) {
  if (!validId(id)) throw new RangeError('无效的账号 ID')
  return `/admins/${id}` as const
}
function entityTarget(base: `/${string}`, id: Id) {
  if (!validId(id)) throw new RangeError('无效的资源 ID')
  return `${base}/${id}` as const
}
function memberQuery(filters: MemberFilters = {}, page = 1, size = 20) {
  const query = pageQuery(page, size)
  if (filters.name) query.set('name', filters.name)
  if (filters.phone) query.set('phone', filters.phone)
  if (filters.branch_id != null) {
    if (!validId(filters.branch_id)) throw new RangeError('无效的分会 ID')
    query.set('branch_id', String(filters.branch_id))
  }
  if (filters.type_id != null) {
    if (!validId(filters.type_id)) throw new RangeError('无效的会员类型 ID')
    query.set('type_id', String(filters.type_id))
  }
  if (filters.status) query.set('status', filters.status)
  return query
}
function eventQuery(filters: EventFilters = {}, page = 1, size = 20) {
  const query = pageQuery(page, size)
  if (filters.q) query.set('q', filters.q)
  if (filters.status) query.set('status', filters.status)
  return query
}
function registrationQuery(filters: RegistrationFilters = {}, page = 1, size = 20) {
  const query = pageQuery(page, size)
  if (filters.match) query.set('match', filters.match)
  if (filters.status) query.set('status', filters.status)
  return query
}
function checkinQuery(filters: CheckinFilters = {}, page = 1, size = 20) {
  const query = pageQuery(page, size)
  if (filters.q) query.set('q', filters.q)
  if (filters.match) query.set('match', filters.match)
  if (filters.status) query.set('status', filters.status)
  if (filters.entry) query.set('entry', filters.entry)
  return query
}
export function lotteryBackgroundPath(toolId: Id) {
  return `/api/v1/tools/${toolId}/background` as const
}
function importBatchQuery(filters: ImportBatchFilters = {}, page = 1, size = 20) {
  const query = pageQuery(page, size)
  if (filters.kind) query.set('kind', filters.kind)
  return query
}
async function encodeFileBase64(file: Blob) {
  const bytes = new Uint8Array(await file.arrayBuffer())
  let binary = ''
  for (let index = 0; index < bytes.length; index += 0x8000)
    binary += String.fromCharCode(...bytes.subarray(index, index + 0x8000))
  return btoa(binary)
}
export function adminApi(current: () => Session | undefined, expired: () => void) {
  function call<T>(path: `/${string}`, decode: (data: unknown) => T, method = 'GET', payload?: object | FormData, superOnly = true) {
    const s = current()
    if (!s) throw new ApiError(401, 'NO_SESSION')
    if (superOnly && (s.user.role !== 'SUPER' || s.user.must_change_password)) throw new ApiError(403, 'FORBIDDEN')
    return requestData(path, decode, () => { if (current() === s) expired() }, method, payload, method === 'GET' ? undefined : s.csrf_token)
  }
  function download(path: `/${string}`, superOnly = false) {
    const s = current()
    if (!s) throw new ApiError(401, 'NO_SESSION')
    if (superOnly && (s.user.role !== 'SUPER' || s.user.must_change_password)) throw new ApiError(403, 'FORBIDDEN')
    return requestBinary(path, () => { if (current() === s) expired() }, 'GET', s.csrf_token)
  }
  return {
    me: () => requestData('/auth/me', session),
    login: (username: string, password: string) => requestData('/auth/login', session, undefined, 'POST', { username, password }),
    change: (old_password: string, new_password: string) => call('/auth/change-password', session, 'POST', { old_password, new_password }, false),
    logout: () => call('/auth/logout', ignore, 'POST', undefined, false),
    admins: (n = 1, size = 20) => call(`/admins?${pageQuery(n, size)}`, decodePage(account)),
    audit: (n = 1, size = 20) => call(`/audit?${pageQuery(n, size)}`, decodePage(audit)),
    create: (username: string, password: string) => call('/admins', account, 'POST', { username, password }),
    rename: (id: Id, username: string) => call(target(id), account, 'PATCH', { username }),
    enable: (id: Id, enabled: boolean) => call(target(id), account, 'PATCH', { enabled }),
    reset: (id: Id, password: string) => call(`${target(id)}/reset-password`, account, 'POST', { password }),
    remove: (id: Id) => call(target(id), account, 'DELETE'),
    memberOverview: () => call('/member-center/overview', overview, 'GET', undefined, false),
    members: (filters: MemberFilters = {}, page = 1, size = 20) => call(`/members?${memberQuery(filters, page, size)}`, decodePage(member), 'GET', undefined, false),
    createMember: (payload: MemberPayload) => call('/members', member, 'POST', payload, false),
    updateMember: (id: Id, payload: MemberUpdatePayload) => call(entityTarget('/members', id), member, 'PATCH', payload, false),
    deleteMember: (id: Id) => call(entityTarget('/members', id), member, 'DELETE', undefined, false),
    restoreMember: (id: Id) => call(`${entityTarget('/members', id)}/restore`, member, 'POST', undefined, false),
    branches: (page = 1, size = 20) => call(`/branches?${pageQuery(page, size)}`, decodePage(branch), 'GET', undefined, false),
    createBranch: (payload: BranchPayload) => call('/branches', branch, 'POST', payload, false),
    updateBranch: (id: Id, payload: BranchPayload) => call(entityTarget('/branches', id), branch, 'PATCH', payload, false),
    memberTypes: (page = 1, size = 20) => call(`/member-types?${pageQuery(page, size)}`, decodePage(memberType), 'GET', undefined, false),
    createMemberType: (payload: MemberTypePayload) => call('/member-types', memberType, 'POST', payload, false),
    updateMemberType: (id: Id, payload: MemberTypePayload) => call(entityTarget('/member-types', id), memberType, 'PATCH', payload, false),
    eventOverview: () => call('/event-center/overview', eventCenterOverview, 'GET', undefined, false),
    events: (filters: EventFilters = {}, page = 1, size = 20) => call(`/events?${eventQuery(filters, page, size)}`, decodePage(eventSummary), 'GET', undefined, false),
    createEvent: (payload: EventPayload) => call('/events', eventDetail, 'POST', payload, false),
    updateEvent: (id: Id, payload: EventPayload) => call(entityTarget('/events', id), eventDetail, 'PATCH', payload, false),
    publishEvent: (id: Id, payload: ReasonPayload) => call(`${entityTarget('/events', id)}/publish`, eventDetail, 'POST', payload, false),
    finishEvent: (id: Id, payload: ReasonPayload) => call(`${entityTarget('/events', id)}/finish`, eventDetail, 'POST', payload, false),
    cancelEvent: (id: Id, payload: ReasonPayload) => call(`${entityTarget('/events', id)}/cancel`, eventDetail, 'POST', payload, false),
    eventDetail: (id: Id) => call(entityTarget('/events', id), eventDetail, 'GET', undefined, false),
    registrations: (eventId: Id, filters: RegistrationFilters = {}, page = 1, size = 20) => call(`${entityTarget('/events', eventId)}/registrations?${registrationQuery(filters, page, size)}`, decodePage(eventRegistration), 'GET', undefined, false),
    createRegistration: (eventId: Id, payload: RegistrationPayload) => call(`${entityTarget('/events', eventId)}/registrations`, eventRegistration, 'POST', payload, false),
    updateRegistration: (eventId: Id, id: Id, payload: RegistrationUpdatePayload) => call(`${entityTarget('/events', eventId)}/registrations/${id}`, eventRegistration, 'PATCH', payload, false),
    removeRegistration: (eventId: Id, id: Id, payload: ReasonPayload) => call(`${entityTarget('/events', eventId)}/registrations/${id}`, eventRegistration, 'DELETE', payload, false),
    restoreRegistration: (eventId: Id, id: Id, payload: ReasonPayload) => call(`${entityTarget('/events', eventId)}/registrations/${id}/restore`, eventRegistration, 'POST', payload, false),
    checkins: (eventId: Id, filters: CheckinFilters = {}, page = 1, size = 20) => call(`${entityTarget('/events', eventId)}/checkins?${checkinQuery(filters, page, size)}`, decodePage(eventCheckin), 'GET', undefined, false),
    revokeCheckin: (eventId: Id, id: Id, payload: ReasonPayload) => call(`${entityTarget('/events', eventId)}/checkins/${id}/revoke`, eventCheckin, 'POST', payload, false),
    resignCheckin: (eventId: Id, id: Id, payload: ReasonPayload) => call(`${entityTarget('/events', eventId)}/checkins/${id}/resign`, eventCheckin, 'POST', payload, false),
    eventTools: (eventId: Id, page = 1, size = 20) => call(`${entityTarget('/events', eventId)}/tools?${pageQuery(page, size)}`, decodePage(eventTool), 'GET', undefined, false),
    checkinTool: (eventId: Id) => call(`${entityTarget('/events', eventId)}/checkin-tool`, eventCheckinTool, 'GET', undefined, false),
    rotateCheckinTool: (eventId: Id) => call(`${entityTarget('/events', eventId)}/checkin-tool/rotate`, eventCheckinTool, 'POST', undefined, false),
    lotteryTools: (eventId: Id) => call(`${entityTarget('/events', eventId)}/lottery-tools`, arrayOf(lotteryTool), 'GET', undefined, false),
    createLotteryTool: (eventId: Id, payload: LotteryToolPayload) => call(`${entityTarget('/events', eventId)}/lottery-tools`, lotteryTool, 'POST', payload, false),
    updateLotteryTool: (toolId: Id, payload: LotteryToolPayload) => call(`/tools/${toolId}`, lotteryTool, 'PATCH', payload, false),
    uploadLotteryBackground: (toolId: Id, payload: LotteryBackgroundPayload) => call(`/tools/${toolId}/background`, lotteryTool, 'POST', payload, false),
    lotteryPrizes: (toolId: Id) => call(`/tools/${toolId}/prizes`, arrayOf(lotteryPrize), 'GET', undefined, false),
    createLotteryPrize: (toolId: Id, payload: LotteryPrizePayload) => call(`/tools/${toolId}/prizes`, lotteryPrize, 'POST', payload, false),
    updateLotteryPrize: (toolId: Id, prizeId: Id, payload: LotteryPrizePayload) => call(`/tools/${toolId}/prizes/${prizeId}`, lotteryPrize, 'PATCH', payload, false),
    lotteryResults: (toolId: Id) => call(`/tools/${toolId}/results`, lotteryResults, 'GET', undefined, false),
    drawLottery: (toolId: Id, payload: LotteryDrawPayload) => call(`/tools/${toolId}/draw`, lotteryDraw, 'POST', payload, false),
    revokeLotteryWinner: (toolId: Id, winnerId: Id, payload: ReasonPayload) => call(`/tools/${toolId}/winners/${winnerId}/revoke`, lotteryDraw, 'POST', payload),
    lotteryScreen: (toolId: Id) => call(`/tools/${toolId}/screen`, lotteryScreen, 'GET', undefined, false),
    importOverview: () => call('/import-center/overview', importOverview, 'GET', undefined, false),
    importBatches: (filters: ImportBatchFilters = {}, page = 1, size = 20) => call(`/import-batches?${importBatchQuery(filters, page, size)}`, decodePage(importBatchSummary), 'GET', undefined, false),
    importBatchDetail: (id: Id) => call(entityTarget('/import-batches', id), importBatchDetail, 'GET', undefined, false),
    previewImport: async (payload: { import_type: 'MEMBER' | 'REGISTRATION'; event_id?: Id; file: File }) => {
      return call('/import-preview', importBatchDetail, 'POST', {
        import_type: payload.import_type,
        event_id: payload.event_id,
        file_name: payload.file.name,
        content_b64: await encodeFileBase64(payload.file)
      }, false)
    },
    confirmImport: (id: Id, payload: { confirm_key: string }) => call(`${entityTarget('/import-batches', id)}/confirm`, importBatchDetail, 'POST', payload, false),
    downloadImportTemplate: (kind: 'member' | 'registration') => download(`/import-templates/${kind}`, false),
    downloadImportErrors: (id: Id) => download(`${entityTarget('/import-batches', id)}/errors`, false)
  }
}
export function publicCheckinApi() {
  return {
    state: (token: string) => requestData(`/public/checkin/${encodeURIComponent(token)}` as `/${string}`, publicCheckinState),
    submit: (token: string, payload: PublicCheckinSubmitPayload) => requestData(
      `/public/checkin/${encodeURIComponent(token)}` as `/${string}`, publicCheckinState, undefined, 'POST', payload
    )
  }
}
export type AdminApi = ReturnType<typeof adminApi>
