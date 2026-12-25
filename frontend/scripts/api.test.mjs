import assert from 'node:assert/strict'
import test from 'node:test'
import { ApiError, getData, getStatus, pageQuery } from '../src/api.ts'
import { adminApi, publicCheckinApi } from '../src/admin-api.ts'
import { validUsername, validPassword } from '../src/account-rules.ts'

const request_id = '0123456789abcdef'
test('02 session gates, token rotation and outgoing request bodies', async t => {
  const user = { id: 1, username: 'operator', role: 'SUPER', must_change_password: true }
  let current, data = { user, csrf_token: 'first' }
  const calls = []
  t.mock.method(globalThis, 'fetch', async (path, init) => {
    assert.equal(init.credentials, 'same-origin')
    calls.push([init.method, path, init.body && JSON.parse(init.body), init.headers['X-CSRF-Token']])
    return Response.json({ data, error: null, request_id })
  })
  const api = adminApi(() => current, () => { current = undefined })
  current = await api.login('operator', 'old')
  current = await api.me()
  assert.throws(() => api.admins(1), { status: 403 })
  data = { user: { ...user, must_change_password: false }, csrf_token: 'second' }
  current = await api.change('old', 'new-test-only')
  data = { items: [], page: 2, size: 20, total: 0 }
  assert.deepEqual(await api.admins(2), data)
  assert.deepEqual(await api.audit(2), data)
  data = { id: 2, username: 'helper', role: 'ASSISTANT', enabled: true, must_change_password: true, deleted_at: null }
  assert.deepEqual(await api.create('helper', 'initial-test-only'), data)
  data.username = 'renamed'; await api.rename(2, 'renamed')
  data.enabled = false; await api.enable(2, false)
  assert.deepEqual(await api.reset(2, 'replacement-test-only'), data)
  data.deleted_at = '2026-12-01T10:00:00+08:00'
  assert.deepEqual(await api.remove(2), data)
  current.user.role = 'ASSISTANT'
  assert.throws(() => api.audit(1), { status: 403 })
  assert.throws(() => api.create('blocked', 'unused'), { status: 403 })
  await api.logout()
  assert.deepEqual(calls, [
    ['POST', '/auth/login', { username: 'operator', password: 'old' }], ['GET', '/auth/me'],
    ['POST', '/auth/change-password', { old_password: 'old', new_password: 'new-test-only' }, 'first'],
    ['GET', '/admins?page=2&size=20'], ['GET', '/audit?page=2&size=20'],
    ['POST', '/admins', { username: 'helper', password: 'initial-test-only' }, 'second'],
    ['PATCH', '/admins/2', { username: 'renamed' }, 'second'], ['PATCH', '/admins/2', { enabled: false }, 'second'],
    ['POST', '/admins/2/reset-password', { password: 'replacement-test-only' }, 'second'],
    ['DELETE', '/admins/2', undefined, 'second'], ['POST', '/auth/logout', undefined, 'second']
  ].map(([method, path, body, csrf]) => [method, '/api/v1' + path, body, csrf]))
})
test('account and audit pages retain all public fields and nullable IDs', async t => {
  let data
  const api = adminApi(() => ({ user: { role: 'SUPER', must_change_password: false } }), () => {})
  const fetch = t.mock.method(globalThis, 'fetch', async () => Response.json({ data, error: null, request_id }))
  const account = { id: 2, username: 'helper', enabled: false, role: 'ASSISTANT', must_change_password: true, deleted_at: null }
  data = { items: [account], page: 2, size: 1, total: 2 }
  assert.deepEqual(await api.admins(2, 1), data)
  assert.equal(fetch.mock.calls[0].arguments[0], '/api/v1/admins?page=2&size=1')
  const audit = { id: 3, actor_id: null, action: 'ops.init', target_type: 'admin_user', target_id: null,
    reason: 'CHANGE_001', request_id, detail_json: { enabled: [true, false] }, created_at: '2026-12-01T10:00:00+08:00' }
  data = { items: [audit], page: 1, size: 100, total: 1 }
  assert.deepEqual(await api.audit(1, 100), data)
  assert.equal(fetch.mock.calls[1].arguments[0], '/api/v1/audit?page=1&size=100')
  audit.detail_json = []
  await assert.rejects(api.audit(), { code: 'INVALID_RESPONSE' })
})

test('member center APIs retain normalized fields, nested branches and overview counts', async t => {
  let data
  const api = adminApi(() => ({ user: { role: 'ASSISTANT', must_change_password: false } }), () => {})
  const fetch = t.mock.method(globalThis, 'fetch', async () => Response.json({ data, error: null, request_id }))

  data = { members_total: 2, enabled_members: 1, branches_total: 3, disabled_types: 1 }
  assert.deepEqual(await api.memberOverview(), data)
  assert.equal(fetch.mock.calls[0].arguments[0], '/api/v1/member-center/overview')

  const branch = { id: 1, name: '光电分会', enabled: true }
  const member = {
    id: 2, name: '李华', phone_norm: '+8613800001234', gender: 'MALE', employer: '华科',
    major: '光学工程', graduation_year: 2012, type_id: 3, type_label: '理事',
    enabled: true, deleted_at: null, version: 2, updated_at: '2026-12-25T10:00:00+08:00', branches: [branch]
  }
  data = { items: [member], page: 1, size: 20, total: 1 }
  assert.deepEqual(await api.members({ name: '李', status: 'active', branch_id: 1, type_id: 3 }, 1, 20), data)
  assert.equal(fetch.mock.calls[1].arguments[0], '/api/v1/members?page=1&size=20&name=%E6%9D%8E&branch_id=1&type_id=3&status=active')

  const branchPage = { items: [{ id: 1, name: '光电分会', contact: null, remark: null, enabled: true, member_count: 2, updated_at: '2026-12-25T10:00:00+08:00' }], page: 1, size: 20, total: 1 }
  data = branchPage
  assert.deepEqual(await api.branches(), branchPage)

  const typePage = { items: [{ id: 3, label: '理事', sort_no: 30, enabled: true, member_count: 1, updated_at: '2026-12-25T10:00:00+08:00' }], page: 1, size: 20, total: 1 }
  data = typePage
  assert.deepEqual(await api.memberTypes(), typePage)

  data = member
  assert.deepEqual(await api.createMember({
    name: '李华', phone: '13800001234', gender: 'MALE', employer: null, major: null,
    graduation_year: null, type_id: 3, branch_ids: [1], enabled: true
  }), member)
  assert.deepEqual(await api.updateMember(2, {
    name: '李华', phone: '13800001235', gender: 'MALE', employer: null, major: null,
    graduation_year: null, type_id: 3, branch_ids: [1], enabled: false, version: 2
  }), member)
  assert.deepEqual(await api.deleteMember(2), member)
  assert.deepEqual(await api.restoreMember(2), member)
  data = branchPage.items[0]
  assert.deepEqual(await api.createBranch({ name: '机械分会', contact: null, remark: null, enabled: true }), branchPage.items[0])
  assert.deepEqual(await api.updateBranch(1, { name: '机械分会', contact: null, remark: null, enabled: false }), branchPage.items[0])
  data = typePage.items[0]
  assert.deepEqual(await api.createMemberType({ label: '顾问', sort_no: 40, enabled: true }), typePage.items[0])
  assert.deepEqual(await api.updateMemberType(3, { label: '顾问', sort_no: 50, enabled: false }), typePage.items[0])

  const badMember = { ...member, branches: [{}] }
  data = badMember
  await assert.rejects(api.members(), { code: 'INVALID_RESPONSE' })
})

test('event center APIs keep list counts, detail flags and current member matches', async t => {
  let data
  const api = adminApi(() => ({ user: { role: 'ASSISTANT', must_change_password: false } }), () => {})
  const fetch = t.mock.method(globalThis, 'fetch', async () => Response.json({ data, error: null, request_id }))

  data = { drafts_total: 1, published_total: 2, live_total: 1, ended_total: 3 }
  assert.deepEqual(await api.eventOverview(), data)
  assert.equal(fetch.mock.calls[0].arguments[0], '/api/v1/event-center/overview')

  const event = {
    id: 9,
    name: '2027 新年校友沙龙',
    venue: '光电信息学院报告厅',
    description: '步骤04',
    timezone: 'Asia/Shanghai',
    start_at: '2027-01-10T06:00:00.000Z',
    end_at: '2027-01-10T09:00:00.000Z',
    checkin_start: '2027-01-10T05:30:00.000Z',
    checkin_end: '2027-01-10T08:30:00.000Z',
    status: 'PUBLISHED',
    effective_status: 'PUBLISHED',
    allow_walk_in: true,
    registration_total: 2,
    walk_in_total: 1,
    valid_checkins: 1,
    tools_total: 1,
    updated_at: '2026-12-25T10:00:00+08:00',
    is_writable: true
  }
  data = { items: [event], page: 1, size: 20, total: 1 }
  assert.deepEqual(await api.events({ q: '新年', status: 'published' }, 1, 20), data)
  assert.equal(fetch.mock.calls[1].arguments[0], '/api/v1/events?page=1&size=20&q=%E6%96%B0%E5%B9%B4&status=published')

  data = { ...event, is_checkin_open: false }
  assert.deepEqual(await api.eventDetail(9), data)
  assert.deepEqual(await api.createEvent({
    name: '2027 新年校友沙龙',
    venue: '光电信息学院报告厅',
    description: '步骤04',
    timezone: 'Asia/Shanghai',
    start_at: '2027-01-10T06:00:00.000Z',
    end_at: '2027-01-10T09:00:00.000Z',
    checkin_start: '2027-01-10T05:30:00.000Z',
    checkin_end: '2027-01-10T08:30:00.000Z',
    allow_walk_in: true
  }), data)
  assert.deepEqual(await api.publishEvent(9, { reason: 'publish' }), data)

  const registration = {
    id: 11,
    event_id: 9,
    name: '王敏',
    phone_norm: '+8613700001234',
    major: '材料科学',
    graduation_year: 2011,
    entry_method: 'SELECT',
    deleted_at: null,
    updated_at: '2026-12-25T10:00:00+08:00',
    current_match: {
      matched: true,
      member_name: '王敏',
      type_label: '理事',
      branches: [{ id: 1, name: '软件分会', enabled: true }]
    }
  }
  data = { items: [registration], page: 1, size: 20, total: 1 }
  assert.deepEqual(await api.registrations(9, { match: 'matched', status: 'active' }, 1, 20), data)
  assert.equal(fetch.mock.calls[5].arguments[0], '/api/v1/events/9/registrations?page=1&size=20&match=matched&status=active')

  data = registration
  assert.deepEqual(await api.createRegistration(9, {
    name: '王敏',
    phone: '13700001234',
    major: '材料科学',
    graduation_year: 2011,
    entry_method: 'SELECT'
  }), registration)
  assert.deepEqual(await api.updateRegistration(9, 11, {
    name: '王敏',
    phone: '13700001234',
    major: '材料科学',
    graduation_year: 2011,
    reason: 'edit'
  }), registration)
  assert.deepEqual(await api.removeRegistration(9, 11, { reason: 'remove' }), registration)
  assert.deepEqual(await api.restoreRegistration(9, 11, { reason: 'restore' }), registration)

  const checkin = {
    id: 12,
    registration_id: 11,
    name: '王敏',
    phone_norm: '+8613700001234',
    major: '材料科学',
    graduation_year: 2011,
    entry_method: 'SELECT',
    checked_at: '2026-12-25T10:00:00+08:00',
    revoked_at: null,
    revoke_reason: null,
    receipt_version: 1,
    current_match: registration.current_match
  }
  data = { items: [checkin], page: 2, size: 10, total: 1 }
  assert.deepEqual(await api.checkins(9, { q: '王', match: 'matched', status: 'active', entry: 'select' }, 2, 10), data)
  assert.equal(fetch.mock.calls.at(-1).arguments[0], '/api/v1/events/9/checkins?page=2&size=10&q=%E7%8E%8B&match=matched&status=active&entry=select')

  data = checkin
  assert.deepEqual(await api.revokeCheckin(9, 12, { reason: 'revoke' }), checkin)
  assert.equal(fetch.mock.calls.at(-1).arguments[0], '/api/v1/events/9/checkins/12/revoke')
  assert.deepEqual(await api.resignCheckin(9, 12, { reason: 'resign' }), checkin)
  assert.equal(fetch.mock.calls.at(-1).arguments[0], '/api/v1/events/9/checkins/12/resign')

  const tool = { id: 15, event_id: 9, tool_type: 'LOTTERY', name: '抽奖工具', enabled: true, updated_at: '2026-12-25T10:00:00+08:00' }
  data = { items: [tool], page: 1, size: 20, total: 1 }
  assert.deepEqual(await api.eventTools(9), data)

  const checkinTool = {
    tool_id: 16,
    event_id: 9,
    tool_type: 'CHECKIN_PUBLIC',
    name: '现场签到二维码',
    enabled: true,
    updated_at: '2026-12-25T10:00:00+08:00',
    has_token: true,
    token_version: 2,
    token_expires_at: '2027-01-10T09:00:00.000Z',
    public_path: '/s/demo-token',
    is_open: true,
    allow_walk_in: true,
    valid_checkins: 1,
    revoked_checkins: 0,
    walk_in_checkins: 0,
    pending_anomalies: 0
  }
  data = checkinTool
  assert.deepEqual(await api.checkinTool(9), checkinTool)
  assert.deepEqual(await api.rotateCheckinTool(9), checkinTool)

  const publicState = {
    event: {
      id: 9,
      name: '2027 新年校友沙龙',
      venue: '光电信息学院报告厅',
      description: '步骤06',
      timezone: 'Asia/Shanghai',
      start_at: '2027-01-10T06:00:00.000Z',
      end_at: '2027-01-10T09:00:00.000Z',
      checkin_start: '2027-01-10T05:30:00.000Z',
      checkin_end: '2027-01-10T08:30:00.000Z',
      status: 'PUBLISHED',
      effective_status: 'PUBLISHED',
      allow_walk_in: true,
      is_checkin_open: true
    },
    can_submit: true,
    privacy_notice: '签到信息仅用于活动到场核验与会后对账，默认保留至活动复盘结束。若信息有误，请联系现场工作人员。',
    receipt: {
      checkin_id: 12,
      name_masked: '王*',
      phone_masked: '137****1234',
      checked_at: '2026-12-25T10:00:00+08:00'
    }
  }
  data = publicState
  const publicApi = publicCheckinApi()
  assert.deepEqual(await publicApi.state('demo-token'), publicState)
  assert.deepEqual(await publicApi.submit('demo-token', {
    name: '王敏',
    phone: '13700001234',
    major: '材料科学',
    graduation_year: 2011
  }), publicState)

  data = { ...registration, current_match: { matched: true, member_name: '王敏', type_label: '理事', branches: [{}] } }
  await assert.rejects(() => api.registrations(9), { code: 'INVALID_RESPONSE' })
})

test('lottery APIs keep tool stats, masked screen results and background path', async t => {
  let data
  const session = { user: { role: 'SUPER', must_change_password: false }, csrf_token: 'csrf-lottery' }
  const api = adminApi(() => session, () => {})
  const fetch = t.mock.method(globalThis, 'fetch', async (path) => Response.json({ data, error: null, request_id }))

  const tool = {
    id: 21,
    event_id: 9,
    tool_type: 'LOTTERY',
    name: '主会场抽奖',
    enabled: true,
    updated_at: '2026-12-25T10:00:00+08:00',
    screen_path: '/screen/21',
    event_name: '2027 新年校友沙龙',
    event_venue: '光电信息学院报告厅',
    timezone: 'Asia/Shanghai',
    event_status: 'PUBLISHED',
    effective_status: 'PUBLISHED',
    prize_total: 2,
    active_winners: 1,
    eligible_candidates: 12,
    last_draw_at: '2026-12-25T10:10:00+08:00',
    has_background: true,
    background_name: 'lottery-bg.png',
    background_updated_at: '2026-12-25T10:09:00+08:00',
    background_digest: 'abc123'
  }
  data = [tool]
  assert.deepEqual(await api.lotteryTools(9), data)
  assert.equal(fetch.mock.calls[0].arguments[0], '/api/v1/events/9/lottery-tools')

  const prize = {
    id: 31,
    event_id: 9,
    tool_id: 21,
    name: '一等奖',
    description: '校友纪念礼盒',
    quota: 3,
    sort_no: 10,
    updated_at: '2026-12-25T10:00:00+08:00',
    drawn_count: 1,
    remaining_count: 2,
    candidate_count: 12,
    frozen: true,
    status: 'PARTIAL'
  }
  const draw = {
    id: 41,
    event_id: 9,
    tool_id: 21,
    prize_id: 31,
    prize_name: '一等奖',
    operator_id: 1,
    operator_username: 'admin',
    request_key: 'draw-step07-a',
    draw_count: 1,
    candidate_count: 12,
    created_at: '2026-12-25T10:10:00+08:00',
    winners: [{
      id: 51,
      checkin_id: 61,
      ordinal: 1,
      name: '王敏',
      phone_norm: '+8613700001234',
      revoked_at: null,
      revoke_reason: null
    }]
  }
  data = { tool, prizes: [prize], draws: [draw] }
  assert.deepEqual(await api.lotteryResults(21), data)
  assert.equal(fetch.mock.calls[1].arguments[0], '/api/v1/tools/21/results')

  const screen = {
    tool,
    prizes: [prize],
    draws: [{
      id: 41,
      prize_id: 31,
      prize_name: '一等奖',
      draw_count: 1,
      candidate_count: 12,
      created_at: '2026-12-25T10:10:00+08:00',
      winners: [{
        id: 51,
        ordinal: 1,
        name_masked: '王*',
        phone_masked: '137****1234',
        revoked_at: null
      }]
    }]
  }
  data = screen
  assert.deepEqual(await api.lotteryScreen(21), screen)
  assert.equal(fetch.mock.calls[2].arguments[0], '/api/v1/tools/21/screen')

  data = tool
  assert.deepEqual(await api.createLotteryTool(9, { name: '分会场抽奖', enabled: true }), tool)
  assert.deepEqual(await api.updateLotteryTool(21, { name: '主会场抽奖', enabled: false }), tool)
  assert.deepEqual(await api.uploadLotteryBackground(21, { file_name: 'lottery-bg.png', content_b64: 'ZmFrZQ==' }), tool)
  data = prize
  assert.deepEqual(await api.createLotteryPrize(21, {
    name: '二等奖',
    description: '校友文创礼品',
    quota: 5,
    sort_no: 20
  }), prize)
  assert.deepEqual(await api.updateLotteryPrize(21, 31, {
    name: '一等奖',
    description: '校友纪念礼盒升级版',
    quota: 3,
    sort_no: 10
  }), prize)
  data = draw
  assert.deepEqual(await api.drawLottery(21, { prize_id: 31, count: 1, request_key: 'draw-step07-a' }), draw)
  assert.deepEqual(await api.revokeLotteryWinner(21, 51, { reason: 'super revoke' }), draw)
  assert.equal(fetch.mock.calls[9].arguments[0], '/api/v1/tools/21/winners/51/revoke')
  assert.equal(fetch.mock.calls[9].arguments[1].headers['X-CSRF-Token'], 'csrf-lottery')
  assert.equal(fetch.mock.calls[8].arguments[0], '/api/v1/tools/21/draw')
  assert.equal(fetch.mock.calls[8].arguments[1].headers['X-CSRF-Token'], 'csrf-lottery')
  assert.equal(fetch.mock.calls[7].arguments[0], '/api/v1/tools/21/prizes/31')
  assert.equal(fetch.mock.calls[6].arguments[0], '/api/v1/tools/21/prizes')
  assert.equal(fetch.mock.calls[5].arguments[0], '/api/v1/tools/21/background')
  assert.equal(fetch.mock.calls[4].arguments[0], '/api/v1/tools/21')
  assert.equal(fetch.mock.calls[3].arguments[0], '/api/v1/events/9/lottery-tools')
  assert.equal(fetch.mock.calls[3].arguments[1].headers['X-CSRF-Token'], 'csrf-lottery')
  assert.equal(fetch.mock.calls[5].arguments[1].body, JSON.stringify({ file_name: 'lottery-bg.png', content_b64: 'ZmFrZQ==' }))
  assert.equal(fetch.mock.calls[8].arguments[1].body, JSON.stringify({ prize_id: 31, count: 1, request_key: 'draw-step07-a' }))
  assert.equal(fetch.mock.calls[9].arguments[1].body, JSON.stringify({ reason: 'super revoke' }))
})

test('import center APIs keep batch counts, upload payloads and detail decoding', async t => {
  let data
  const api = adminApi(() => ({ user: { role: 'ASSISTANT', must_change_password: false }, csrf_token: 'csrf-import' }), () => {})
  const fetch = t.mock.method(globalThis, 'fetch', async (path, init) => {
    if (String(path).includes('/import-templates/') || String(path).includes('/errors')) {
      return new Response(new Blob(['ok']), {
        status: 200,
        headers: { 'Content-Disposition': "attachment; filename*=UTF-8''demo.xlsx" }
      })
    }
    return Response.json({ data, error: null, request_id })
  })

  data = { total_batches: 3, pending_batches: 1, completed_batches: 1, expired_batches: 1 }
  assert.deepEqual(await api.importOverview(), data)
  assert.equal(fetch.mock.calls[0].arguments[0], '/api/v1/import-center/overview')

  const batch = {
    id: 8,
    import_type: 'REGISTRATION',
    event_id: 9,
    event_name: '2027 新年校友沙龙',
    owner_id: 1,
    owner_username: 'admin',
    file_name: 'registrations.xlsx',
    total_rows: 4,
    valid_rows: 2,
    duplicate_rows: 1,
    error_rows: 1,
    result_created: 0,
    result_skipped: 0,
    result_errors: 0,
    status: 'PREVIEWED',
    expires_at: '2026-12-25T10:00:00+08:00',
    completed_at: null,
    created_at: '2026-12-25T09:00:00+08:00',
    updated_at: '2026-12-25T09:00:00+08:00',
    is_owner: true
  }
  data = { items: [batch], page: 1, size: 20, total: 1 }
  assert.deepEqual(await api.importBatches({ kind: 'registration' }, 1, 20), data)
  assert.equal(fetch.mock.calls[1].arguments[0], '/api/v1/import-batches?page=1&size=20&kind=registration')

  data = {
    ...batch,
    template_version: '0.1.0',
    file_digest: 'a'.repeat(64),
    confirm_key: null,
    error_items: [{ row_no: 4, preview_status: 'ERROR', confirm_status: null, error_text: '分会不可用' }]
  }
  assert.deepEqual(await api.importBatchDetail(8), data)

  const file = new File(['xlsx'], 'registrations.xlsx', { type: 'application/vnd.openxmlformats-officedocument.spreadsheetml.sheet' })
  assert.deepEqual(await api.previewImport({ import_type: 'REGISTRATION', event_id: 9, file }), data)
  const previewCall = fetch.mock.calls[3].arguments
  assert.equal(previewCall[0], '/api/v1/import-preview')
  assert.equal(previewCall[1].method, 'POST')
  assert.equal(previewCall[1].headers['X-CSRF-Token'], 'csrf-import')
  assert.deepEqual(JSON.parse(previewCall[1].body), {
    import_type: 'REGISTRATION',
    event_id: 9,
    file_name: 'registrations.xlsx',
    content_b64: 'eGxzeA=='
  })

  data = { ...data, status: 'COMPLETED', confirm_key: '1'.repeat(32), result_created: 2, result_skipped: 1, result_errors: 1 }
  assert.deepEqual(await api.confirmImport(8, { confirm_key: '1'.repeat(32) }), data)

  const template = await api.downloadImportTemplate('member')
  assert.equal(template.disposition, "attachment; filename*=UTF-8''demo.xlsx")
  const errors = await api.downloadImportErrors(8)
  assert.equal(errors.disposition, "attachment; filename*=UTF-8''demo.xlsx")

  data = { ...data, error_items: [{}] }
  await assert.rejects(() => api.importBatchDetail(8), { code: 'INVALID_RESPONSE' })
})
test('page bounds match the backend', () => {
  assert.equal(String(pageQuery(2147483647, 100)), 'page=2147483647&size=100')
  for (const args of [[0, 1], [2147483648, 1], [1, 101], [1, 0], [1.5, 20]])
    assert.throws(() => pageQuery(...args), RangeError)
})
test('username and new-password policy uses original characters', () => {
  for (const s of ['abc', 'a_b.c-0', 'z'.repeat(64)]) assert.ok(validUsername(s))
  for (const s of ['ab', 'z'.repeat(65), 'ABC', ' abc', 'abc\n']) assert.equal(validUsername(s), false)
  for (const s of ['Password1234', 'PASSWORD12345', 'Administrator', '123456789012', 'QWERTYUIOP123', 'paßword12345', 'abcd'.repeat(4), 'abcd' + '😀'.repeat(7), 'abcd' + '😀'.repeat(125)])
    assert.equal(validPassword(s), false)
  for (const n of [8, 124]) assert.ok(validPassword('abcd' + '😀'.repeat(n)))
})
test('status accepts only the business ok value', async t => {
  let data
  t.mock.method(globalThis, 'fetch', async (path, options) => {
    assert.equal(path, '/api/v1/status')
    assert.equal(options.mode, 'same-origin')
    return Response.json({ data, error: null, request_id })
  })
  for (const status of ['ok', 'live', 'ready']) {
    data = { status }
    assert.equal((await getStatus()).ready, status === 'ok')
  }
  data = { ready: true }
  await assert.rejects(getStatus(), { code: 'INVALID_RESPONSE' })
})

test('422 keeps ordered locations, numeric indices, types and request ID', async t => {
  const fields = [
    { loc: ['query', 'page'], type: 'int_parsing' },
    { loc: ['body', 'members', 0, 'name'], type: 'missing' }
  ]
  t.mock.method(globalThis, 'fetch', async () => Response.json({
    data: null, error: { code: 'validation_error', message: 'Unprocessable Entity', fields }, request_id
  }, { status: 422 }))
  await assert.rejects(getData('/example', () => assert.fail('unexpected success')), err => {
    assert.ok(err instanceof ApiError)
    assert.equal(err.status, 422)
    assert.equal(err.code, 'validation_error')
    assert.equal(err.requestId, request_id)
    assert.deepEqual(err.fields, fields)
    return true
  })
})
