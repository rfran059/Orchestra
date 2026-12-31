import { ROUTES_AREA, SIDEBAR_NAV_AREA } from '@hermes/plugin-sdk'
import { useEffect, useReducer, useRef } from 'react'
import { jsx, jsxs } from 'react/jsx-runtime'

export const ROUTE_PATH = '/plugins/orchestra'

export const ROLES = Object.freeze(['scout', 'coder', 'thinker', 'specialist', 'reviewer'])
const RECORDED_ROLES = Object.freeze([...ROLES, 'model'])
export const EFFORTS = Object.freeze(['none', 'minimal', 'low', 'medium', 'high', 'xhigh', 'max', 'ultra'])
const ALIAS_KEYS = Object.freeze([
  'provider', 'model', 'vision', 'context_tokens', 'reasoning_effort',
  'enabled', 'availability', 'parallel', 'request_limit', 'window_seconds',
  'description', 'intelligence', 'speed', 'judge_only',
])
const ALIAS_OPTIONAL = Object.freeze(['parallel', 'description', 'intelligence', 'speed', 'judge_only'])
const RATING_FIELDS = Object.freeze(['intelligence', 'speed'])
const LEGACY_INTELLIGENCE = Object.freeze({ basic: 25, standard: 60, advanced: 90 })
const LEGACY_SPEED = Object.freeze({ slow: 25, balanced: 50, fast: 90 })
const INTELLIGENCE_TIERS = Object.freeze(['basic', 'standard', 'advanced'])
const SPEED_CLASSES = Object.freeze(['fast', 'balanced', 'slow'])
const INTAKE_RATINGS = Object.freeze({ intelligence: INTELLIGENCE_TIERS, speed: SPEED_CLASSES })
const INTAKE_SCOPES = Object.freeze({ bounded: 'basic', scoped: 'standard', cross_system: 'advanced' })
const TOP_KEYS = Object.freeze(['enabled', 'max_parallel', 'max_brief_bytes', 'aliases', 'roles', 'review', 'provider_guard'])
const PROVIDER_GUARD_KEYS = Object.freeze(['provider', 'check_availability', 'limit_enabled', 'limit'])
const REVIEW_MODES = Object.freeze({ off: 'Off', on_demand: 'On demand', required: 'Required' })
const REVIEW_DEFAULTS = Object.freeze({ mode: 'off', primary_alias: null, fallback_alias: null, required_workflows: Object.freeze([]) })
const JUDGE_ALIAS_FIELDS = ['primary_alias', 'fallback_alias']
const REVIEW_LABELS = Object.freeze({ mode: 'Workflow Judge mode', primary_alias: 'Workflow Judge model',
  fallback_alias: 'Fallback judge model', required_workflows: 'Workflows requiring a judge' })
const NEW_ALIAS = Object.freeze({ provider: '', model: '', vision: false, context_tokens: 32768,
  reasoning_effort: null, enabled: false, availability: 'configured', request_limit: 0, window_seconds: 86400 })
const ALIAS_NUMBERS = ['context_tokens', 'request_limit', 'window_seconds']
const ALIAS_ADD = Object.freeze({ name: '', provider: '', model: '', intelligence: '50', speed: '50', vision: false, judge_only: false })
const TASK_CAP_LABEL = 'Max parallel'
const ALIAS_NAME = /^[a-z][a-z0-9_-]{0,47}$/
const PROVIDER = /^[A-Za-z0-9][A-Za-z0-9_.-]{0,63}(?::[A-Za-z0-9][A-Za-z0-9_.-]{0,63})?$/
const MODEL = /^[A-Za-z0-9][A-Za-z0-9_.:+@-]*(?:\/[A-Za-z0-9][A-Za-z0-9_.:+@-]*)*$/
const RUN_ID = /^[0-9a-f]{32}$/
const WORKFLOW_STATES = Object.freeze(['planned', 'building', 'verifying', 'review', 'ready', 'complete', 'blocked'])
const QUEUE_PAGE_SIZE = 30
// Keep one extra character so an overlong paste remains invalid rather than becoming a different exact ID.
const QUEUE_ID_INPUT_LIMIT = 33
const EMPTY_QUEUE = Object.freeze({ filters: Object.freeze({ state: '', workflow: '', run_id: '', needs: '' }) })
const QUEUE_FIELDS = Object.freeze(['id', 'version', 'workflow', 'state', 'revision', 'blocked_from', 'policy_stale', 'needs_operator'])
const QUEUE_BLOCKED_FROM = Object.freeze(['planned', 'building', 'verifying', 'review'])
const QUEUE_NEEDS = Object.freeze({ stale_policy: 'Stale policy', pending_checks: 'Checks not all passed',
  judge_verdict: 'Judge verdict missing', approval: 'Readiness not approved', blocked: 'Blocked' })
// Mirrors engine/workflow.py; test_contract.py checks every ID and ordered check list.
const WORKFLOW_CHECKS = Object.freeze({
  "investigate": ["question_scoped", "sources_collected", "findings_corroborated", "recommendation_recorded"],
  "feature": ["requirements_defined", "implementation_complete", "tests_added", "tests_pass"],
  "bugfix": ["defect_reproduced", "root_cause_identified", "regression_test_added", "fix_verified"],
  "refactor": ["baseline_captured", "scope_defined", "tests_pass", "behavior_preserved"],
  "ship": ["release_notes_ready", "release_checks_pass", "artifact_inventory_verified", "rollback_plan_ready"],
  "artifact": ["review_scope_defined", "artifact_identified", "requirements_checked", "disposition_recorded"]
})
const EVIDENCE_FIELDS = Object.freeze(['artifact', 'revision', 'checks', 'approval'])
const JUDGE_FIELDS = Object.freeze(['artifact', 'revision', 'decision', 'report_digest', 'reviewed_version', 'recorded_by'])
const JUDGE_LABELS = Object.freeze({ pass: 'Pass', rework: 'Needs rework', stop: 'Stop this run' })
const JUDGE_BINDING_FIELDS = Object.freeze(['source', 'alias', 'provider', 'model', 'reasoning_effort'])
const OPERATOR_ACTION_LABELS = Object.freeze({ record_check: 'Record check', record_judge_verdict: 'Record judge verdict',
  run_workflow_judge: 'Run Orchestra Workflow Judge', approve: 'Approve', archive: 'Archive' })
const CHECK_FIELDS = Object.freeze(['outcome', 'actor'])
const APPROVAL_FIELDS = Object.freeze(['actor', 'decision', 'artifact', 'revision'])
const OUTCOMES = Object.freeze({ pass: 'Passed', fail: 'Failed', not_verified: 'Not verified', blocked: 'Blocked' })
const RECEIPT_KINDS = Object.freeze({ test: 'Test', build: 'Build', lint: 'Lint' })
const RECEIPT_COMPARISONS = Object.freeze({ matches: 'Matches', stale: 'Stale', unverified: 'Unverified', not_requested: 'Not requested' })
const COVERAGE_SURFACES = Object.freeze({ fixture: 'Fixture', cli: 'CLI', api: 'API', browser: 'Browser', 'native-desktop': 'Native Desktop' })
const RECEIPT_MAX_BYTES = 16_384
const CHECK_ACTORS = Object.freeze({ agent: 'Agent', host: 'Host', operator: 'Operator' })
const ABSOLUTE_PATH_PREFIX = /^(?:file:)?(?:[a-z]:)?[\\/]/i
const ENDPOINT_PREFIX = /^(?:(?:https?|wss?|ftp|mailto):|(?:localhost|(?:[a-z0-9-]+\.)+[a-z0-9-]+):[0-9]+(?:\/|$))/i
const SECRET_FAMILIES = '(?:sk-|sk_(?:live|test)_|gh[oprsu]_|github_pat_|glpat-|xox[baprs]-)'
const FIXED_SECRET_SHAPES = 'akia[0-9a-z]{16}|aiza[0-9a-z_-]{35}'
const SECRET_BOUNDARY = '(?<![A-Za-z0-9])'
const SECRET_PREFIX = new RegExp(`${SECRET_BOUNDARY}(?:${SECRET_FAMILIES}|${FIXED_SECRET_SHAPES})`, 'i')
const SECRET_TEXT = new RegExp(`${SECRET_BOUNDARY}(?:${SECRET_FAMILIES}[A-Za-z0-9_-]+|${FIXED_SECRET_SHAPES})`, 'gi')

export const LIMITS = Object.freeze({ events: 30, runs: 20, workflows: 20, text: 160 })
export const TABS = Object.freeze([['overview', 'Overview'], ['timeline', 'Timeline'], ['settings', 'Settings']])
const AUDIT_FILTERS = Object.freeze({ all: 'All events', routes: 'Routes', policy: 'Policy', workflows: 'Workflows' })
const AUDIT_EVENTS = Object.freeze({
  route_admitted: { category: 'routes', label: 'Route admitted', tone: 'ok' },
  route_refused: { category: 'routes', label: 'Route refused', tone: 'bad' },
  policy_saved: { category: 'policy', label: 'Policy saved' },
  policy_reset: { category: 'policy', label: 'Policy reset', tone: 'warn' },
  workflow: { category: 'workflows', label: 'Workflow activity' },
})
const CHILD_OUTCOMES = Object.freeze({
  completed: 'Completed', failed: 'Failed', interrupted: 'Interrupted',
  never_started: 'Never started', unknown: 'Unknown',
})
const ROUTE_REASONS = Object.freeze({
  configured: 'Used a configured alias', fallback: 'Used a fallback alias',
  bound_start: 'Bound start recorded', policy_disabled: 'Routing policy is disabled',
  provider_identity_conflict: 'Provider identities conflict', batch_limit: 'Task limit for this call reached',
  brief_limit: 'Brief exceeds the byte limit', alias_not_in_role_chain: 'Requested alias is not in the role chain',
  route_pin_stale: 'Policy changed since intake; confirm the route again',
  route_pin_mismatch: 'The confirmed binding does not match this policy; confirm the route again',
  bound_start_stale: 'Policy changed before the child could start; preview the route again',
  no_eligible_route: 'No eligible route', inactive: 'Alias is disabled or not marked configured',
  vision_required: 'Task requires vision', context_window: 'Context window is too small',
  provider_identity_unverified: 'Provider identity is unverified', legacy_usage_unverified: 'Prior admissions could not be verified',
  admission_limit: 'Rolling admission limit reached',
  provider_guard_unsupported: 'This Hermes host does not support the active provider guard',
  excluded_for_redo: 'Excluded for this redo', intelligence_unrated: 'Intelligence tier is not declared',
  intelligence_below_floor: 'Intelligence tier is below the scope requirement',
})
const WORKFLOW_ACTIONS = Object.freeze({
  create: 'Created', start: 'Started', submit: 'Submitted', record_check: 'Check recorded',
  request_review: 'Review requested', approve: 'Approved', complete: 'Session reported completion', block: 'Blocked',
  record_judge_verdict: 'Judge verdict recorded',
  resume: 'Resumed', revise: 'Revised', archive: 'Archived',
})

const MAX_ERROR = 240
// The native bridge serializes an HTTP failure as Error("<status>: <raw body>").
// Only the policy endpoint's own bounded refusal envelope on these statuses is
// a definitive no-change response; proxies, timeouts, malformed bodies, and
// anything else stay ambiguous until an exact policy+revision readback.
const POLICY_REJECTION_STATUSES = Object.freeze([409, 413, 415, 422])
// Include room for JSON escaping around a MAX_ERROR-length diagnostic.
const MAX_POLICY_REFUSAL_WIRE = 2048
const PROJECTS_PATH_LIMIT = 4096
const EMPTY_PROJECTS = Object.freeze({ directory: '', text: '', loaded: false, loading: false, saving: false, error: '', saved: false })

export function nextTab(current, key) {
  const index = TABS.findIndex(([id]) => id === current)
  if (index < 0) return null
  let next = null
  if (key === 'ArrowRight') next = (index + 1) % TABS.length
  else if (key === 'ArrowLeft') next = (index - 1 + TABS.length) % TABS.length
  else if (key === 'Home') next = 0
  else if (key === 'End') next = TABS.length - 1
  return next === null ? null : TABS[next][0]
}

const T = {
  text: 'var(--foreground, #e5e7eb)',
  muted: 'var(--muted-foreground, #9ca3af)',
  border: 'var(--border, #33343a)',
  card: 'var(--card, rgba(255,255,255,0.035))',
  accent: 'var(--accent, rgba(255,255,255,0.08))',
  ok: 'var(--success, #22c55e)',
  warn: 'var(--warning, #f59e0b)',
  bad: 'var(--destructive, #ef4444)',
  mono: 'ui-monospace, SFMono-Regular, Menlo, Consolas, monospace',
}

const S = {
  page: { display: 'flex', flexDirection: 'column', gap: '14px', width: '100%', maxWidth: '1080px', margin: '0 auto', padding: '20px 20px 32px', color: T.text, fontSize: '13px', lineHeight: 1.5, boxSizing: 'border-box' },
  header: { display: 'flex', alignItems: 'flex-start', justifyContent: 'space-between', gap: '12px', flexWrap: 'wrap' },
  h1: { margin: 0, fontSize: '22px', lineHeight: 1.2, fontWeight: 650, letterSpacing: '-0.01em' },
  sub: { margin: '4px 0 0', color: T.muted, fontSize: '12px' },
  tabs: { display: 'flex', gap: '4px', flexWrap: 'wrap', borderBottom: `1px solid ${T.border}`, paddingBottom: '0' },
  tab: (active) => ({
    appearance: 'none', background: 'transparent', border: 'none', borderBottom: active ? `2px solid ${T.text}` : '2px solid transparent',
    color: active ? T.text : T.muted, padding: '7px 12px', fontSize: '13px', cursor: 'pointer', fontWeight: active ? 600 : 400,
  }),
  card: { border: `1px solid ${T.border}`, borderRadius: '10px', background: T.card, padding: '14px 16px', display: 'flex', flexDirection: 'column', gap: '10px', minWidth: 0 },
  cardTitle: { margin: 0, fontSize: '12px', fontWeight: 650, letterSpacing: '0.05em', textTransform: 'uppercase', color: T.muted },
  grid: { display: 'grid', gridTemplateColumns: 'repeat(auto-fit, minmax(min(100%, 170px), 1fr))', gap: '10px' },
  metric: { border: `1px solid ${T.border}`, borderRadius: '9px', padding: '10px 12px' },
  metricLabel: { color: T.muted, fontSize: '11px' },
  metricValue: { fontSize: '18px', fontWeight: 600, marginTop: '2px', fontVariantNumeric: 'tabular-nums' },
  row: { display: 'flex', alignItems: 'center', gap: '8px', flexWrap: 'wrap' },
  actionRow: { display: 'flex', alignItems: 'center', gap: '8px', flexWrap: 'nowrap' },
  spacer: { justifyContent: 'space-between' },
  table: { width: '100%', borderCollapse: 'collapse', fontSize: '12px' },
  th: { textAlign: 'left', color: T.muted, fontWeight: 500, padding: '6px 8px', borderBottom: `1px solid ${T.border}` },
  td: { padding: '7px 8px', borderBottom: `1px solid ${T.border}`, verticalAlign: 'top', overflowWrap: 'anywhere' },
  mono: { fontFamily: T.mono, fontSize: '11.5px' },
  pill: (tone) => ({
    display: 'inline-flex', alignItems: 'center', padding: '1px 7px', borderRadius: '999px', fontSize: '11px', border: `1px solid ${T.border}`,
    color: tone === 'ok' ? T.ok : tone === 'warn' ? T.warn : tone === 'bad' ? T.bad : T.muted,
  }),
  banner: (tone) => ({
    border: `1px solid ${tone === 'bad' ? T.bad : tone === 'warn' ? T.warn : T.border}`, borderRadius: '8px', padding: '8px 10px',
    display: 'flex', alignItems: 'center', justifyContent: 'space-between', gap: '10px', flexWrap: 'wrap', fontSize: '12px',
  }),
  btn: (primary) => ({
    appearance: 'none', border: `1px solid ${primary ? 'transparent' : T.border}`, borderRadius: '7px', padding: '6px 12px', fontSize: '12px',
    background: primary ? T.text : 'transparent', color: primary ? 'var(--background, #111)' : T.text, cursor: 'pointer', fontWeight: 550,
  }),
  input: { backgroundColor: 'var(--background, #111)', color: T.text, border: `1px solid ${T.border}`, borderRadius: '6px', padding: '5px 8px', fontSize: '12px', width: '112px', fontVariantNumeric: 'tabular-nums' },
  option: { backgroundColor: 'var(--background, #111)', color: T.text },
  textarea: { background: 'transparent', color: T.text, border: `1px solid ${T.border}`, borderRadius: '8px', padding: '10px', fontSize: '12px', fontFamily: T.mono, width: '100%', boxSizing: 'border-box', resize: 'vertical', minHeight: '280px' },
  error: { color: T.bad, fontSize: '12px', margin: 0, overflowWrap: 'anywhere' },
  muted: { color: T.muted, fontSize: '12px', margin: 0 },
  change: { margin: 0, fontSize: '12px', fontWeight: 550, overflowWrap: 'anywhere' },
  chip: { display: 'inline-flex', padding: '2px 8px', borderRadius: '6px', border: `1px solid ${T.border}`, fontFamily: T.mono, fontSize: '11px' },
}

export function initialState() {
  return {
    status: 'loading', refreshing: false, overview: null, error: '', message: null, savedUnverified: false, policyReadFailed: false,
    pendingSave: null, baseRevision: null, draft: null, text: '', parallelText: '', briefText: '', dirty: false,
    aliasDrafts: {}, aliasAdd: { ...ALIAS_ADD }, aliasError: '', aliasSaveSeq: 0, aliasSavePending: false,
    jsonError: '', tab: 'overview', timelineFilter: 'all', timelineCriteria: {}, saving: false, workflowDetail: null,
    migration: { text: '' }, runActivity: { input: '' }, previewGeneration: 0,
    workflowQueue: EMPTY_QUEUE, providerHealth: null, providerGuardInput: null, projects: { ...EMPTY_PROJECTS },
  }
}

const isObj = (value) => value !== null && typeof value === 'object' && !Array.isArray(value)
const isInt = (value, min, max) => Number.isSafeInteger(value) && value >= min && value <= max
const has = (object, key) => Object.prototype.hasOwnProperty.call(object, key)

export function readCheckReceiptPreview(text) {
  const invalid = { ok: false, error: 'Use a valid evidence-preview JSON report, not a raw check receipt.' }
  if (typeof text !== 'string' || text.length > RECEIPT_MAX_BYTES || new TextEncoder().encode(text).length > RECEIPT_MAX_BYTES) {
    return RECEIPT_TOO_LARGE
  }
  const keysAre = (object, keys) => isObj(object)
    && Object.keys(object).length === keys.length && keys.every((key) => has(object, key))
  let preview
  try { preview = JSON.parse(text) } catch { return invalid }
  const baseKeys = ['schema', 'status', 'reason', 'records']
  const previewKeys = isObj(preview) && has(preview, 'coverage') ? [...baseKeys, 'coverage'] : baseKeys
  if (!keysAre(preview, previewKeys) || preview.schema !== 'orchestra.check-evidence-preview.v1'
      || preview.status !== 'previewed' || preview.reason !== null || !Array.isArray(preview.records)
      || preview.records.length < 1 || preview.records.length > 32) return invalid
  const records = []
  for (const [index, row] of preview.records.entries()) {
    if (!keysAre(row, ['position', 'kind', 'reported_verdict', 'reported_exit_code', 'checkout_status', 'checkout_reason'])) return invalid
    const { kind, reported_verdict, reported_exit_code: code, checkout_status } = row
    if (row.position !== index + 1 || typeof kind !== 'string' || !has(RECEIPT_KINDS, kind)
        || typeof reported_verdict !== 'string' || !has(OUTCOMES, reported_verdict)
        || typeof checkout_status !== 'string' || !has(RECEIPT_COMPARISONS, checkout_status)
        || (row.checkout_reason !== null && typeof row.checkout_reason !== 'string')
        || (code !== null && !Number.isSafeInteger(code)) || (reported_verdict === 'pass' && code !== 0)
        || (reported_verdict === 'fail' && !(code > 0)) || (reported_verdict === 'blocked' && code !== null)) return invalid
    records.push({ kind, reported_verdict, checkout_status })
  }
  let coverage
  if (has(preview, 'coverage')) {
    if (!Array.isArray(preview.coverage) || preview.coverage.length < 1 || preview.coverage.length > 16) return invalid
    const ids = new Set()
    coverage = []
    for (const row of preview.coverage) {
      if (!keysAre(row, ['id', 'behavior', 'surface', 'expected', 'check', 'observed'])) return invalid
      const { id, behavior, surface, expected, check, observed } = row
      const text = (value) => typeof value === 'string' && value.trim().length > 0 && value.length <= 120
        && !/[\u0000-\u001f\u007f]/.test(value)
      if (typeof id !== 'string' || !/^[a-z][a-z0-9-]{0,47}$/.test(id) || ids.has(id)
          || !text(behavior) || !text(expected) || typeof surface !== 'string' || !has(COVERAGE_SURFACES, surface)
          || !(check === null || (Number.isSafeInteger(check) && check >= 1 && check <= records.length))
          || (surface === 'native-desktop' && check !== null)) return invalid
      if ((check === null && observed !== 'not_exercised')
          || (check !== null && observed !== records[check - 1].reported_verdict)) return invalid
      ids.add(id)
      coverage.push({ id, behavior, surface, expected, check, observed })
    }
  }
  return coverage ? { ok: true, records, coverage } : { ok: true, records }
}

const RECEIPT_TOO_LARGE = Object.freeze({ ok: false, error: 'Receipt previews are limited to 16 KiB.' })

async function readCheckReceiptFile(file) {
  if (file.size > RECEIPT_MAX_BYTES) return RECEIPT_TOO_LARGE
  try {
    const bytes = await file.arrayBuffer()
    if (bytes.byteLength > RECEIPT_MAX_BYTES) return RECEIPT_TOO_LARGE
    return readCheckReceiptPreview(new TextDecoder('utf-8', { fatal: true }).decode(bytes))
  } catch {
    return { ok: false, error: 'Could not read an evidence-preview JSON file as UTF-8.' }
  }
}

export function redactSecrets(value) {
  return typeof value === 'string' ? value.replace(SECRET_TEXT, '[redacted]') : ''
}

export function safeText(value, max = LIMITS.text) {
  if (typeof value !== 'string') return ''
  const text = redactSecrets(value).replace(/\s+/g, ' ').trim()
  return text.length > max ? `${text.slice(0, max - 1).trimEnd()}…` : text
}

export function cloneJson(value) {
  return JSON.parse(JSON.stringify(value))
}

export function deepEqual(left, right) {
  if (left === right) return true
  if (Array.isArray(left) || Array.isArray(right)) {
    return Array.isArray(left) && Array.isArray(right) && left.length === right.length && left.every((item, i) => deepEqual(item, right[i]))
  }
  if (!isObj(left) || !isObj(right)) return false
  const keys = Object.keys(left)
  return keys.length === Object.keys(right).length && keys.every((key) => has(right, key) && deepEqual(left[key], right[key]))
}

export function policyEqual(left, right) {
  if (!deepEqual(left, right)) return false
  if (!isObj(left) || !isObj(right)) return true
  const names = (policy) => isObj(policy.aliases) ? Object.keys(policy.aliases) : []
  const leftNames = names(left), rightNames = names(right)
  return leftNames.length === rightNames.length && leftNames.every((name, index) => name === rightNames[index])
}

export function dumpPolicy(policy) {
  return JSON.stringify(policy, null, 2)
}

function identifier(value, pattern) {
  if (typeof value !== 'string' || value.length > 192 || !pattern.test(value)) return false
  return !(value.includes('://') || ENDPOINT_PREFIX.test(value) || ABSOLUTE_PATH_PREFIX.test(value)
    || SECRET_PREFIX.test(value))
}

function pinnedIdentifier(value, pattern) {
  return identifier(value, pattern) && !['auto', 'inherit', 'default'].includes(value.toLowerCase())
}

function wellFormedText(value) {
  if (typeof value.isWellFormed === 'function') return value.isWellFormed()
  for (let index = 0; index < value.length; index++) {
    const code = value.charCodeAt(index)
    if (code >= 0xd800 && code <= 0xdbff) {
      const next = value.charCodeAt(index + 1)
      if (!(next >= 0xdc00 && next <= 0xdfff)) return false
      index++
    } else if (code >= 0xdc00 && code <= 0xdfff) return false
  }
  return true
}

/**
 * Validates the panel's complete policy form against engine/policy.py's
 * constraints. The form requires every field whereas the server also accepts
 * omitted optional fields and applies defaults; this client check is stricter
 * and the server remains authoritative.
 */
function readReview(raw) {
  if (!isObj(raw) || Object.keys(raw).some((key) => !has(REVIEW_DEFAULTS, key))) return null
  const review = { ...REVIEW_DEFAULTS, ...raw }
  const { mode, primary_alias, fallback_alias, required_workflows } = review
  if (typeof mode !== 'string' || !has(REVIEW_MODES, mode) || !Array.isArray(required_workflows)
      || required_workflows.length > Object.keys(WORKFLOW_CHECKS).length
      || required_workflows.some((name) => typeof name !== 'string' || !has(WORKFLOW_CHECKS, name))
      || required_workflows.length !== new Set(required_workflows).size
      || [primary_alias, fallback_alias].some((name) => name !== null && !identifier(name, ALIAS_NAME))
      || (primary_alias !== null && primary_alias === fallback_alias)) return null
  return review
}

function readProviderGuard(raw) {
  if (!isObj(raw) || Object.keys(raw).some((key) => !PROVIDER_GUARD_KEYS.includes(key))
      || !identifier(raw.provider, PROVIDER)) return null
  const { provider, check_availability = false, limit_enabled = false, limit = 1 } = raw
  if (typeof check_availability !== 'boolean' || typeof limit_enabled !== 'boolean' || !isInt(limit, 1, 1000000)) return null
  return { provider, check_availability, limit_enabled, limit }
}

function providerGuardInput(state) {
  const guard = state.draft?.provider_guard
  return state.providerGuardInput ?? { provider: guard?.provider ?? '',
    check_availability: guard?.check_availability ?? false, limit_enabled: guard?.limit_enabled ?? false,
    limit: String(guard?.limit ?? 1) }
}

function providerGuardProblem(input) {
  const { provider, check_availability, limit_enabled, limit } = input
  if (check_availability || limit_enabled) {
    if (!identifier(provider, PROVIDER) || !provider.startsWith('custom:') || provider !== provider.toLowerCase()) {
      return 'An active provider guard requires a canonical Hermes provider ID in lowercase custom:<name> form configured in Hermes, for example custom:local.'
    }
  } else if (provider && !identifier(provider, PROVIDER)) {
    return 'Enter a Hermes provider ID, not a URL or credential.'
  }
  if (limit_enabled && (!/^\d+$/.test(limit) || !isInt(Number(limit), 1, 1000000))) {
    return 'Provider model limit must be a whole number from 1 to 1000000.'
  }
  return ''
}

function readProviderHealth(raw) {
  if (!isObj(raw) || typeof raw.supported !== 'boolean' || !['online', 'offline', 'unknown'].includes(raw.status)
      || (raw.revision !== null && !isInt(raw.revision, 0, Number.MAX_SAFE_INTEGER))
      || (raw.provider !== null && !pinnedIdentifier(raw.provider, PROVIDER))) return null
  return { supported: raw.supported, revision: raw.revision, provider: raw.provider, status: raw.status }
}

function withoutProviderObservation(health) {
  return health ? { supported: health.supported, revision: null, provider: null, status: 'unknown' } : null
}

function providerOffline(overview, health, alias) {
  const guard = overview?.policy?.provider_guard
  return guard?.check_availability === true && health?.supported === true && health.status === 'offline'
    && health.revision === overview.revision && health.provider === guard.provider && alias.provider === guard.provider
}

export function policyProblem(raw) {
  if (!isObj(raw)) return 'Policy must be a JSON object.'
  for (const key of Object.keys(raw)) if (!TOP_KEYS.includes(key)) return `Unknown policy field: ${key}.`
  if (typeof raw.enabled !== 'boolean') return 'enabled must be true or false.'
  if (!isInt(raw.max_parallel, 1, 12)) return 'max_parallel must be a whole number from 1 to 12.'
  if (!isInt(raw.max_brief_bytes, 1024, 64000)) return 'max_brief_bytes must be a whole number from 1024 to 64000.'
  if (!isObj(raw.aliases) || !isObj(raw.roles)) return 'aliases and roles must be JSON objects.'
  if (has(raw, 'provider_guard') && !readProviderGuard(raw.provider_guard)) return 'Choose a provider ID and a whole-number worker limit from 1 to 1000000.'
  if (has(raw, 'review')) {
    const review = readReview(raw.review)
    if (!review) return 'Choose valid, distinct Workflow Judge aliases and a supported review mode.'
    if (review.mode === 'required' && !review.required_workflows.length) return 'Select at least one workflow that requires a judge verdict.'
  }
  if (Object.keys(raw.aliases).length > 48) return 'Configure at most 48 aliases.'
  const identities = new Set()
  for (const [name, alias] of Object.entries(raw.aliases)) {
    if (!identifier(name, ALIAS_NAME)) return 'Alias names must be lowercase IDs of up to 48 characters, not credentials.'
    if (!isObj(alias)) return `Alias ${name} must be an object.`
    for (const key of Object.keys(alias)) if (!ALIAS_KEYS.includes(key) && !has(INTAKE_RATINGS, key)) return `Alias ${name} has an unknown field: ${key}.`
    for (const key of ALIAS_KEYS) if (!ALIAS_OPTIONAL.includes(key) && !has(alias, key)) return `Alias ${name} is missing ${key}.`
    if (has(alias, 'description') && (typeof alias.description !== 'string' || alias.description.length > 400
        || alias.description.includes('\u0000') || alias.description !== alias.description.trim()
        || !wellFormedText(alias.description))) {
      return `Alias ${name} description must be trimmed text of at most 400 characters.`
    }
    for (const [key, options] of Object.entries(INTAKE_RATINGS)) {
      if (has(alias, key) && !(isInt(alias[key], 0, 999) || options.includes(alias[key]))) return `Alias ${name} ${key} must be an integer from 0 to 999.`
    }
    if (!pinnedIdentifier(alias.provider, PROVIDER)) return `Alias ${name} needs a provider ID, not a URL or credential.`
    if (!pinnedIdentifier(alias.model, MODEL)) return `Alias ${name} needs a model ID, not a URL or credential.`
    if (typeof alias.vision !== 'boolean') return `Alias ${name} vision must be true or false.`
    if (has(alias, 'judge_only') && typeof alias.judge_only !== 'boolean') return `Alias ${name} judge_only must be true or false.`
    if (!isInt(alias.context_tokens, 1024, 10000000)) return `Alias ${name} context_tokens is out of range.`
    if (alias.reasoning_effort !== null && !EFFORTS.includes(alias.reasoning_effort)) return `Alias ${name} reasoning_effort is unsupported.`
    if (typeof alias.enabled !== 'boolean') return `Alias ${name} enabled must be true or false.`
    if (!['configured', 'manual'].includes(alias.availability)) return `Alias ${name} availability must be configured or manual.`
    if (!isInt(alias.request_limit, 0, 1000000)) return `Alias ${name} request_limit is out of range.`
    if (has(alias, 'parallel') && !isInt(alias.parallel, 0, 1000000)) return `Alias ${name} parallel is out of range.`
    if (!isInt(alias.window_seconds, 60, 2678400)) return `Alias ${name} window_seconds is out of range.`
    const identity = `${alias.provider.toLowerCase()}\u0000${alias.model}`
    if (identities.has(identity)) return 'Two aliases cannot name the same provider and model.'
    identities.add(identity)
  }
  for (const [role, chain] of Object.entries(raw.roles)) {
    if (!ROLES.includes(role)) return `Unknown role: ${role}.`
    if (!Array.isArray(chain) || chain.length < 1 || chain.length > 4) return `${role} must name one to four aliases.`
    if (new Set(chain).size !== chain.length) return `${role} must not repeat an alias.`
    for (const name of chain) if (typeof name !== 'string' || !has(raw.aliases, name)) return `${role} names an alias that is not configured.`
  }
  return null
}

function coerceAlias(raw) {
  if (policyProblem({ enabled: false, max_parallel: 4, max_brief_bytes: 12000, aliases: { a: raw }, roles: {} })) return null
  return {
    provider: raw.provider, model: raw.model, vision: raw.vision, context_tokens: raw.context_tokens,
    reasoning_effort: raw.reasoning_effort, enabled: raw.enabled, availability: raw.availability,
    request_limit: raw.request_limit, window_seconds: raw.window_seconds,
    ...(has(raw, 'parallel') ? { parallel: raw.parallel } : {}),
    ...(has(raw, 'description') ? { description: raw.description.trim() } : {}),
    ...(has(raw, 'intelligence') ? { intelligence: raw.intelligence } : {}),
    ...(has(raw, 'speed') ? { speed: raw.speed } : {}),
    ...(raw.judge_only ? { judge_only: true } : {}),
  }
}

export function coercePolicy(raw) {
  if (policyProblem(raw)) return null
  const aliases = {}
  for (const [name, alias] of Object.entries(raw.aliases)) aliases[name] = coerceAlias(alias)
  const roles = {}
  for (const [role, chain] of Object.entries(raw.roles)) roles[role] = [...chain]
  const review = readReview(raw.review ?? {})
  return { enabled: raw.enabled, max_parallel: raw.max_parallel, max_brief_bytes: raw.max_brief_bytes, aliases, roles,
    ...(has(raw, 'provider_guard') ? { provider_guard: readProviderGuard(raw.provider_guard) } : {}),
    ...(!deepEqual(review, REVIEW_DEFAULTS) ? { review: { ...review, required_workflows: review.required_workflows.slice() } } : {}) }
}

function routeReason(value) {
  if (!identifier(value, ALIAS_NAME)) return ''
  return has(ROUTE_REASONS, value) ? ROUTE_REASONS[value] : 'Unrecognized routing reason'
}

function reviewChangeLines(changes) {
  if (!isObj(changes)) return []
  return Object.entries(REVIEW_LABELS).flatMap(([field, label]) => {
    const pair = changes[field]
    if (!Array.isArray(pair) || pair.length !== 2 || deepEqual(pair[0], pair[1])) return []
    const show = (value) => {
      if (field === 'mode') return typeof value === 'string' && has(REVIEW_MODES, value) ? REVIEW_MODES[value] : undefined
      if (field !== 'required_workflows') return value === null ? 'Not set' : identifier(value, ALIAS_NAME) ? value : undefined
      if (!Array.isArray(value) || value.length > Object.keys(WORKFLOW_CHECKS).length
          || !value.every((item) => typeof item === 'string' && has(WORKFLOW_CHECKS, item))) return undefined
      return value.join(', ') || 'None'
    }
    const [from, to] = pair.map(show)
    return from === undefined || to === undefined ? [] : [`${label}: ${from} → ${to}`]
  })
}

function normalizePolicyChanges(raw) {
  if (!isObj(raw)) return []
  const lines = []
  const show = (value, field) => field === 'availability' && value === 'manual'
    ? 'held' : value === true ? 'on' : value === false ? 'off' : value == null ? 'none' : String(value)
  for (const [field, label] of [['enabled', 'Legacy routing field'], ['max_parallel', TASK_CAP_LABEL], ['max_brief_bytes', 'Max brief bytes']]) {
    const pair = raw[field]
    if (!Array.isArray(pair) || pair.length !== 2) continue
    const valid = field === 'enabled' ? pair.every((value) => typeof value === 'boolean')
      : pair.every((value) => isInt(value, 0, Number.MAX_SAFE_INTEGER))
    if (valid && pair[0] !== pair[1]) lines.push(`${label}: ${show(pair[0], field)} → ${show(pair[1], field)}`)
  }
  lines.push(...reviewChangeLines(raw.review))
  const guard = raw.provider_guard
  if (isObj(guard)) {
    if (guard.provider_changed === true) lines.push('Hermes provider: changed')
    for (const [field, label] of [['check_availability', 'Check availability'], ['limit_enabled', 'Limit distinct models']]) {
      const pair = guard[field]
      if (Array.isArray(pair) && pair.length === 2 && pair.every((value) => typeof value === 'boolean') && pair[0] !== pair[1]) {
        lines.push(`${label}: ${show(pair[0], field)} → ${show(pair[1], field)}`)
      }
    }
    const limit = guard.limit
    if (Array.isArray(limit) && limit.length === 2 && limit.every((value) => isInt(value, 1, 1000000)) && limit[0] !== limit[1]) {
      lines.push(`Provider model limit: ${limit[0]} → ${limit[1]}`)
    }
  }
  const aliases = raw.aliases
  if (isObj(aliases)) {
    for (const [key, label] of [['added', 'Added'], ['removed', 'Removed']]) {
      const names = (Array.isArray(aliases[key]) ? aliases[key] : []).filter((name) => identifier(name, ALIAS_NAME)).slice(0, 8)
      const total = isInt(aliases[`${key}_total`], names.length, 48) ? aliases[`${key}_total`] : names.length
      if (names.length) lines.push(`${label} ${names.join(', ')}${total > names.length ? ` (+${total - names.length} more)` : ''}`)
    }
    const labels = new Map(POLICY_ALIAS_FIELDS)
    const changed = (Array.isArray(aliases.changed) ? aliases.changed : []).flatMap((item) => {
      if (!isObj(item) || !identifier(item.name, ALIAS_NAME) || !Array.isArray(item.fields)) return []
      const fields = [...new Set(item.fields)].filter((field) => typeof field === 'string' && labels.has(field))
      return fields.length ? [{ name: item.name, fields }] : []
    }).slice(0, 12)
    const total = isInt(aliases.changed_total, changed.length, 48) ? aliases.changed_total : changed.length
    changed.forEach((item, index) => lines.push(`Changed ${item.name}: ${item.fields.map((field) => labels.get(field)).join(', ')}${index === changed.length - 1 && total > changed.length ? ` (+${total - changed.length} more)` : ''}`))
  }
  const order = raw.alias_order
  if (isObj(order) && Array.isArray(order.from) && Array.isArray(order.to)
      && order.from.length >= 1 && order.from.length <= 8 && order.from.length === order.to.length
      && isInt(order.total, order.from.length, 48)
      && order.from.every((name) => identifier(name, ALIAS_NAME))
      && order.to.every((name) => identifier(name, ALIAS_NAME))
      && order.from.join('\0') !== order.to.join('\0')) {
    const fmt = (names) => `${names.join(', ')}${order.total > names.length ? ` (+${order.total - names.length} more)` : ''}`
    lines.push(`Alias order: ${fmt(order.from)} → ${fmt(order.to)}`)
  }
  if (isObj(raw.roles)) {
    for (const [role, chain] of Object.entries(raw.roles).slice(0, ROLES.length)) {
      if (!ROLES.includes(role) || !isObj(chain) || !Array.isArray(chain.from) || !Array.isArray(chain.to)
          || chain.from.length > 4 || chain.to.length > 4
          || !chain.from.every((name) => identifier(name, ALIAS_NAME)) || !chain.to.every((name) => identifier(name, ALIAS_NAME))) continue
      const text = (names) => names.length ? names.join(' → ') : 'Not routed'
      lines.push(`Role ${role}: ${text(chain.from)} → ${text(chain.to)}`)
    }
  }
  return lines.slice(0, 30).map((line) => safeText(line, 240))
}

function normalizeOutcomes(raw) {
  if (!Array.isArray(raw)) return []
  return raw.slice(0, 64).flatMap((item) => {
    if (!isObj(item) || !identifier(item.alias, ALIAS_NAME)) return []
    const fields = ['tracked', 'pending', 'completed', 'failed', 'interrupted', 'never_started']
    if (!fields.every((field) => isInt(item[field], 0, Number.MAX_SAFE_INTEGER))) return []
    const total = item.pending + item.completed + item.failed + item.interrupted + item.never_started
    if (total !== item.tracked) return []
    return [{ alias: item.alias, tracked: item.tracked, pending: item.pending, completed: item.completed,
      failed: item.failed, interrupted: item.interrupted, never_started: item.never_started }]
  })
}

function normalizeAuditEvent(item) {
  if (!isObj(item) || typeof item.kind !== 'string' || !item.kind) return null
  const kind = has(AUDIT_EVENTS, item.kind) ? item.kind : 'unknown'
  const category = AUDIT_EVENTS[kind]?.category
  const detail = isObj(item.detail) ? item.detail : {}
  const revision = isInt(detail.revision, 0, Number.MAX_SAFE_INTEGER) ? detail.revision : null
  const workflow = category === 'workflows' ? {
    runId: identifier(detail.id, RUN_ID) ? detail.id : null,
    workflow: typeof detail.workflow === 'string' && has(WORKFLOW_CHECKS, detail.workflow) ? detail.workflow : null,
    state: WORKFLOW_STATES.includes(detail.state) ? detail.state : null,
    action: typeof detail.action === 'string' && has(WORKFLOW_ACTIONS, detail.action) ? detail.action : null,
  } : null
  let summary = ''
  if (category === 'policy' && revision !== null) summary = `Policy r${revision}`
  if (category === 'workflows') {
    summary = [
      identifier(detail.workflow, ALIAS_NAME) ? detail.workflow : '',
      WORKFLOW_STATES.includes(detail.state) ? detail.state : '',
      typeof detail.action === 'string' && has(WORKFLOW_ACTIONS, detail.action) ? WORKFLOW_ACTIONS[detail.action] : '',
    ].filter(Boolean).join(' · ')
  }
  const policyChanges = kind === 'policy_saved' ? normalizePolicyChanges(detail.changes) : []
  return {
    id: isInt(item.id, 0, Number.MAX_SAFE_INTEGER) ? item.id : null,
    at: Number.isFinite(item.at) && item.at >= 0 ? item.at : null,
    kind,
    summary,
    ...(policyChanges.length ? { policyChanges } : {}),
    revision,
    workflow,
    route: category === 'routes' ? {
      role: RECORDED_ROLES.includes(detail.role) ? detail.role : '',
      alias: kind === 'route_admitted' && identifier(detail.alias, ALIAS_NAME) ? detail.alias : '',
      revision,
      reason: routeReason(detail.reason),
      ...(kind === 'route_admitted' && detail.reason === 'bound_start' && typeof detail.child_outcome === 'string'
        && has(CHILD_OUTCOMES, detail.child_outcome) ? { childOutcome: detail.child_outcome } : {}),
      skipped: (Array.isArray(detail.skipped) ? detail.skipped : []).slice(0, 4).flatMap((row) => {
        if (!isObj(row) || !identifier(row.alias, ALIAS_NAME)) return []
        const reason = routeReason(row.reason)
        return reason ? [{ alias: row.alias, reason }] : []
      }),
    } : null,
  }
}

function exactFields(value, fields) {
  return isObj(value) && Object.keys(value).length === fields.length && fields.every((key) => has(value, key))
}

function readWorkflowCatalog(raw) {
  const catalog = new Map()
  if (!Array.isArray(raw) || raw.length > LIMITS.workflows) return catalog
  for (const item of raw) {
    if (!isObj(item) || typeof item.id !== 'string' || !has(WORKFLOW_CHECKS, item.id)) continue
    const { id, title, checks } = item
    const required = WORKFLOW_CHECKS[id]
    const valid = !catalog.has(id) && Array.isArray(checks) && checks.length === required.length
      && required.every((check, index) => checks[index] === check)
    catalog.set(id, valid ? { id, title: safeText(typeof title === 'string' ? title : id, 80), checks: required.slice() } : null)
  }
  return catalog
}

function readWorkflowChecks(evidence, artifact, revision, required) {
  const fields = evidence && has(evidence, 'judge_verdict') ? [...EVIDENCE_FIELDS, 'judge_verdict'] : EVIDENCE_FIELDS
  if (!required || !artifact || revision === null || !exactFields(evidence, fields)
      || evidence.artifact !== artifact || evidence.revision !== revision || !exactFields(evidence.checks, required)) return null
  const checks = []
  for (const id of required) {
    const cell = evidence.checks[id]
    if (!exactFields(cell, CHECK_FIELDS) || typeof cell.outcome !== 'string' || !has(OUTCOMES, cell.outcome)
        || !(cell.actor === null ? cell.outcome === 'not_verified' : typeof cell.actor === 'string' && has(CHECK_ACTORS, cell.actor))
        || ((cell.outcome === 'pass' || cell.outcome === 'fail') && cell.actor !== 'host' && cell.actor !== 'operator')) return null
    checks.push({ id, outcome: cell.outcome, actor: cell.actor })
  }
  return checks
}

function matchesJudgeRecord(record, item, artifact, revision, state) {
  const binding = record?.judge
  const recorderMatches = record?.recorded_by === 'operator' ? exactFields(record, JUDGE_FIELDS)
    : record?.recorded_by === 'workflow_judge' && exactFields(record, [...JUDGE_FIELDS, 'judge'])
      && exactFields(binding, JUDGE_BINDING_FIELDS) && ['primary', 'fallback', 'main'].includes(binding.source)
      && (binding.source === 'main' ? binding.alias === null : identifier(binding.alias, ALIAS_NAME))
      && identifier(binding.provider, PROVIDER) && identifier(binding.model, MODEL)
      && (binding.reasoning_effort === null || EFFORTS.includes(binding.reasoning_effort))
  const fromSubmission = record?.recorded_by === 'workflow_judge'
    && ((state === 'verifying' && record.decision === 'pass') || (state === 'blocked' && item.blocked_from === 'verifying'))
  return recorderMatches && has(JUDGE_LABELS, record.decision)
    && identifier(record.report_digest, /^[0-9a-f]{64}$/)
    && record.artifact === artifact && record.revision === revision && isInt(record.reviewed_version, 1, item.version - 1)
    && (fromSubmission || (state === 'blocked' && item.blocked_from === 'review')
      || (record.decision === 'pass' && ['review', 'ready', 'complete'].includes(state)))
}

function normalizeWorkflowRun(item, required, policyRevision) {
  if (!isObj(item)) return null
  const state = WORKFLOW_STATES.includes(item.state) ? item.state : ''
  if (!state || !identifier(item.id, RUN_ID) || !isInt(item.version, 1, Number.MAX_SAFE_INTEGER)) return null
  const artifact = identifier(item.artifact, /^[0-9a-f]{64}$/) ? item.artifact : ''
  const revision = isInt(item.revision, 0, Number.MAX_SAFE_INTEGER) ? item.revision : null
  const verdict = item.evidence?.judge_verdict
  if (item.evidence && has(item.evidence, 'judge_verdict') && !matchesJudgeRecord(verdict, item, artifact, revision, state)) return null
  const checks = readWorkflowChecks(item.evidence, artifact, revision, required)
  const passed = checks?.filter((cell) => cell.outcome === 'pass').length ?? null
  const total = checks?.length ?? null
  const record = item.evidence?.approval
  if (state === 'complete' && (item.blocked_from !== null || record !== null || !checks
      || checks.some(({ outcome }) => outcome === 'fail' || outcome === 'blocked'))) return null
  const approval = Boolean(state === 'ready' && item.blocked_from === null && checks && passed === total && exactFields(record, APPROVAL_FIELDS)
    && record.actor === 'operator' && record.decision === 'approved'
    && record.artifact === artifact && record.revision === revision)
  return {
    id: item.id, version: item.version, workflow: identifier(item.workflow, ALIAS_NAME) ? item.workflow : 'Unknown workflow', state,
    artifact, revision, checks, passed, total, approval,
    ...(verdict ? { judge_verdict: { ...verdict } } : {}),
    policy_stale: item.policy_stale === true || (revision !== null && policyRevision !== undefined && revision !== policyRevision),
    blocked_from: WORKFLOW_STATES.includes(item.blocked_from) ? item.blocked_from : '',
  }
}

export function catalogKey(provider, model) {
  return `${String(provider).toLowerCase()}\u0000${String(model)}`
}

function normalizeCatalogMetadata(raw) {
  if (!isObj(raw)) return null
  const context = isInt(raw.context_tokens, 1024, 10000000) ? raw.context_tokens : null
  const vision = typeof raw.vision === 'boolean' ? raw.vision : null
  const reasoning = typeof raw.reasoning === 'boolean' ? raw.reasoning : null
  let efforts = null
  if (Array.isArray(raw.reasoning_efforts)) {
    efforts = [...new Set(raw.reasoning_efforts.filter((item) => typeof item === 'string' && EFFORTS.includes(item)))]
  }
  if (reasoning === false && efforts === null) efforts = []
  return { context_tokens: context, vision, reasoning, reasoning_efforts: efforts }
}

export function normalizeModelCatalog(raw) {
  if (!Array.isArray(raw) || raw.length > 48) return null
  const catalog = {}
  for (const item of raw) {
    if (!isObj(item) || !pinnedIdentifier(item.provider, PROVIDER) || !pinnedIdentifier(item.model, MODEL)) return null
    const metadata = normalizeCatalogMetadata(item)
    if (!metadata) return null
    catalog[catalogKey(item.provider, item.model)] = metadata
  }
  return catalog
}

function withModelMetadata(alias, metadata, initializeEffort = false) {
  if (!isObj(alias) || !isObj(metadata)) return alias
  let next = alias
  let changed = false
  const set = (field, value) => {
    if (next[field] === value) return
    if (!changed) { next = { ...alias }; changed = true }
    next[field] = value
  }
  if (isInt(metadata.context_tokens, 1024, 10000000)) set('context_tokens', metadata.context_tokens)
  if (typeof metadata.vision === 'boolean') set('vision', metadata.vision)
  if (initializeEffort && (metadata.reasoning === false || Array.isArray(metadata.reasoning_efforts))) {
    const options = thinkingOptions(metadata)
    if (!options.includes(alias.reasoning_effort)) set('reasoning_effort', initialEffort(options))
  }
  return next
}

export function applyPolicyMetadata(policy, catalog, previous = null) {
  if (!isObj(policy) || !isObj(policy.aliases) || !isObj(catalog)) return policy
  // Initialize effort only for a deliberate new binding. An unmodified model row
  // or a renamed row keeps its saved value, even when the catalog changes.
  const previousAliases = isObj(previous?.aliases) ? previous.aliases : null
  const removedBindings = new Set(previousAliases ? Object.entries(previousAliases)
    .filter(([name]) => !has(policy.aliases, name))
    .map(([, alias]) => catalogKey(alias.provider, alias.model)) : [])
  const aliases = {}
  let changed = false
  for (const [name, alias] of Object.entries(policy.aliases)) {
    const key = isObj(alias) && typeof alias.provider === 'string' && typeof alias.model === 'string'
      ? catalogKey(alias.provider, alias.model) : null
    const prior = previousAliases && has(previousAliases, name) ? previousAliases[name] : null
    const initialize = previousAliases !== null && (prior
      ? catalogKey(prior.provider, prior.model) !== key : !removedBindings.has(key))
    const next = key && has(catalog, key) ? withModelMetadata(alias, catalog[key], initialize) : alias
    if (next !== alias) changed = true
    aliases[name] = next
  }
  return changed ? { ...policy, aliases } : policy
}

function metadataFor(catalog, provider, model) {
  if (!isObj(catalog) || typeof provider !== 'string' || typeof model !== 'string') return null
  const key = catalogKey(provider, model)
  return has(catalog, key) ? catalog[key] : null
}

export function contextDisplay(tokens) {
  if (!isInt(tokens, 1024, 10000000)) return '—'
  const millions = tokens >= 1_000_000
  let suffix = millions ? 'M' : 'K'
  let value = Number((tokens / (millions ? 1_000_000 : 1000)).toPrecision(3))
  if (!millions && value >= 1000) {
    suffix = 'M'
    value = Number((value / 1000).toPrecision(3))
  }
  return `${value}${suffix}`
}

function thinkingOptions(metadata) {
  if (metadata && metadata.reasoning === false) return []
  return Array.isArray(metadata?.reasoning_efforts) ? metadata.reasoning_efforts : []
}

function initialEffort(options) {
  return options.find((level) => level !== 'none') ?? options[0] ?? null
}

export async function readModelCatalog(ctx, provider, model) {
  if (!pinnedIdentifier(provider, PROVIDER) || !pinnedIdentifier(model, MODEL)) {
    return { ok: false, error: 'Use valid provider and model IDs.' }
  }
  try {
    const query = new URLSearchParams({ provider, model })
    const raw = await ctx.rest(`/model-catalog?${query.toString()}`)
    if (!isObj(raw) || raw.ok !== true) return { ok: false, error: errorText(raw?.error) }
    if (raw.provider !== provider || raw.model !== model) {
      return { ok: false, error: 'Model metadata did not match the requested model.' }
    }
    const entry = normalizeCatalogMetadata(raw)
    if (!entry) return { ok: false, error: 'Model metadata response was malformed.' }
    return { ok: true, key: catalogKey(provider, model), entry }
  } catch (error) {
    return { ok: false, error: errorText(error) }
  }
}

export async function enrichPolicyMetadata(ctx, policy, catalog, previous = null) {
  if (!isObj(policy) || !isObj(policy.aliases)) return { policy, catalog: isObj(catalog) ? catalog : {} }
  const fetched = { ...(isObj(catalog) ? catalog : {}) }
  const seen = new Set()
  for (const alias of Object.values(policy.aliases)) {
    if (!isObj(alias) || typeof alias.provider !== 'string' || typeof alias.model !== 'string') continue
    const key = catalogKey(alias.provider, alias.model)
    if (seen.has(key) || has(fetched, key)) continue
    seen.add(key)
    const result = await readModelCatalog(ctx, alias.provider, alias.model)
    if (result.ok) fetched[result.key] = result.entry
  }
  return { policy: applyPolicyMetadata(policy, fetched, previous), catalog: fetched }
}

function delegationReadback(raw) {
  if (raw === undefined) return {}
  return { delegation: {
    max_concurrent_children: isInt(raw?.max_concurrent_children, 1, Number.MAX_SAFE_INTEGER) ? raw.max_concurrent_children : null,
    session_slots: raw?.session_slots === true,
  } }
}

function usesHermesParallel(overview) {
  return Boolean(overview?.delegation) || Object.values(overview?.policy.aliases ?? {}).some((alias) => has(alias, 'parallel'))
}

function sessionParallelDisplay(overview) {
  return String(overview?.delegation?.max_concurrent_children ?? 'Unavailable')
}

function readRoutingCheck(raw) {
  if (!isObj(raw) || !['simulated', 'unverified', 'no_routes'].includes(raw.status)
      || !isInt(raw.sampled, 0, 12) || !isInt(raw.selected, 0, raw.sampled)
      || (raw.status === 'simulated') !== (raw.sampled > 0)) return null
  return { status: raw.status, sampled: raw.sampled, selected: raw.selected }
}

export function normalizeOverview(raw) {
  if (!isObj(raw)) return { ok: false, error: 'Overview response was not a JSON object.' }
  if (raw.ok !== true) return { ok: false, error: safeText(typeof raw.error === 'string' ? raw.error : 'Overview request failed.', 240) }
  if (!isInt(raw.revision, 0, Number.MAX_SAFE_INTEGER)) return { ok: false, error: 'Overview revision must be a non-negative integer.' }
  // Keep the committed policy identical to /policy; the catalog can change independently.
  const policy = coercePolicy(raw.policy)
  if (!policy) return { ok: false, error: 'Server returned an unrecognized policy shape.' }
  const modelCatalog = normalizeModelCatalog(raw.model_catalog)
  const modelCatalogAvailable = Boolean(modelCatalog)
  const modelInfo = modelCatalog || {}
  const dateLimit = 8_640_000_000_000 // JavaScript Date range in epoch seconds.
  const admissionsAsOf = isInt(raw.admissions_as_of, 0, dateLimit) ? raw.admissions_as_of : null
  const active = (Array.isArray(raw.active) ? raw.active : []).slice(0, 64).map((item) => {
    const alias = isObj(item) && identifier(item.alias, ALIAS_NAME) ? item.alias : ''
    const used = isInt(item?.used, 0, Number.MAX_SAFE_INTEGER) ? item.used : null
    const limit = isInt(item?.limit, 0, Number.MAX_SAFE_INTEGER) ? item.limit : null
    const configured = has(policy.aliases, alias) ? policy.aliases[alias] : null
    const row = { alias, used, limit }
    if (admissionsAsOf !== null && configured && limit === configured.request_limit && limit > 0 && used >= limit
        && isInt(item?.reopens_at, admissionsAsOf + 1, Math.min(dateLimit, admissionsAsOf + configured.window_seconds))) {
      row.reopensAt = item.reopens_at
    }
    return row
  })
  const outcomes = normalizeOutcomes(raw.outcomes)
  const events = (Array.isArray(raw.events) ? raw.events : []).slice(0, LIMITS.events).map(normalizeAuditEvent).filter(Boolean)
  const auditAvailable = Array.isArray(raw.events) && events.length === Math.min(raw.events.length, LIMITS.events)
  const catalog = readWorkflowCatalog(raw.workflows)
  const workflows = [...catalog.values()].filter(Boolean)
  const runs = (Array.isArray(raw.runs) ? raw.runs : []).slice(0, LIMITS.runs)
    .map((item) => normalizeWorkflowRun(item, catalog.get(item?.workflow)?.checks, raw.revision)).filter(Boolean)
  return { ok: true, overview: {
    revision: raw.revision, policy, active, outcomes, admissionsAsOf, events, runs, workflows, auditAvailable,
    activityAvailable: true, activityError: '', modelCatalog: modelInfo, modelCatalogAvailable,
    ...(typeof raw.workflow_engine_passed === 'boolean' ? { workflowEnginePassed: raw.workflow_engine_passed } : {}),
    ...(has(raw, 'routing_check') ? { routingCheck: readRoutingCheck(raw.routing_check) } : {}),
    ...delegationReadback(raw.delegation),
  } }
}

export function errorText(error) {
  if (typeof error === 'string' && error.trim()) return safeText(error, 240)
  if (isObj(error) && typeof error.message === 'string' && error.message.trim()) return safeText(error.message, 240)
  return 'Request failed.'
}

export async function readOverview(ctx) {
  try {
    return normalizeOverview(await ctx.rest('/overview'))
  } catch (error) {
    return { ok: false, error: errorText(error) }
  }
}

const ROUTE_HISTORY_PAGE = 30
const ROUTE_EVENT_KINDS = ['route_admitted', 'route_refused']

function routeFiltersValid({ kind, role, alias }) {
  return (!kind || ROUTE_EVENT_KINDS.includes(kind)) && (!role || RECORDED_ROLES.includes(role))
    && (!alias || identifier(alias, ALIAS_NAME))
}

export async function readRouteActivity(ctx, { kind, role, alias }, before = null) {
  if (!routeFiltersValid({ kind, role, alias }) || (before !== null && !isInt(before, 1, Number.MAX_SAFE_INTEGER))) {
    return { ok: false, error: 'Use a supported outcome, role and exact alias.' }
  }
  const query = new URLSearchParams(Object.entries({ kind, role, alias, before }).filter(([, value]) => value))
  try {
    const raw = await ctx.rest(`/route-activity${query.size ? `?${query}` : ''}`)
    if (raw?.ok !== true) return { ok: false, error: errorText(raw?.error) }
    const invalid = { ok: false, error: 'Orchestra returned an invalid route activity page.' }
    if (!Array.isArray(raw.events) || raw.events.length > ROUTE_HISTORY_PAGE) return invalid
    const events = []
    let previous = before
    for (const item of raw.events) {
      const event = normalizeAuditEvent(item)
      if (!event?.route || !ROUTE_EVENT_KINDS.includes(event.kind) || (kind && event.kind !== kind)
          || !Number.isSafeInteger(event.at) || !isInt(event.id, 1, Number.MAX_SAFE_INTEGER)
          || (previous !== null && event.id >= previous) || (role && event.route.role !== role)) return invalid
      if (alias && (event.kind === 'route_admitted' ? event.route.alias !== alias
        : !event.route.skipped.some((row) => row.alias === alias))) return invalid
      events.push(event)
      previous = event.id
    }
    if (raw.next_before !== null && (events.length !== ROUTE_HISTORY_PAGE || raw.next_before !== previous)) return invalid
    return { ok: true, page: { schema: 'orchestra.route-activity.v1', filters: { kind, role, alias }, before,
      next_before: raw.next_before, events } }
  } catch (error) {
    return { ok: false, error: errorText(error) }
  }
}

function exactQueueRunId(value) {
  return typeof value === 'string' && value.length === 32 && RUN_ID.test(value)
}

export async function readWorkflowQueue(ctx, { state = '', workflow = '', run_id = '', needs = '' } = {}, cursor = null) {
  if ((state !== '' && !WORKFLOW_STATES.includes(state))
      || (workflow !== '' && (typeof workflow !== 'string' || !has(WORKFLOW_CHECKS, workflow)))
      || (needs !== '' && (typeof needs !== 'string' || !has(QUEUE_NEEDS, needs)))
      || (run_id !== '' && !exactQueueRunId(run_id)) || (cursor !== null && !exactQueueRunId(cursor))) {
    return { ok: false, error: 'Invalid workflow queue filters or cursor.' }
  }
  // All supplied values are exact allowlisted tokens or lowercase hexadecimal IDs.
  const query = Object.entries({ state, workflow, needs, run_id, cursor }).filter(([, value]) => value)
    .map(([key, value]) => `${key}=${value}`).join('&')
  try {
    const raw = await ctx.rest(`/workflow-runs${query ? `?${query}` : ''}`)
    if (raw?.ok !== true) return { ok: false, error: errorText(raw?.error) }
    const invalid = { ok: false, error: 'Orchestra returned an invalid workflow queue page.' }
    if (!exactFields(raw, ['ok', 'runs', 'next_cursor']) || !Array.isArray(raw.runs) || raw.runs.length > QUEUE_PAGE_SIZE) return invalid
    let previous = cursor
    for (const row of raw.runs) {
      if (!exactFields(row, QUEUE_FIELDS) || !exactQueueRunId(row.id) || (previous !== null && row.id >= previous)
          || !isInt(row.version, 1, Number.MAX_SAFE_INTEGER) || !isInt(row.revision, 0, Number.MAX_SAFE_INTEGER)
          || typeof row.workflow !== 'string' || !has(WORKFLOW_CHECKS, row.workflow) || !WORKFLOW_STATES.includes(row.state)
          || typeof row.policy_stale !== 'boolean'
          || !Array.isArray(row.needs_operator) || row.needs_operator.length > Object.keys(QUEUE_NEEDS).length
          || row.needs_operator.some((code, index) => typeof code !== 'string' || !has(QUEUE_NEEDS, code)
            || row.needs_operator.indexOf(code) !== index)
          || (row.state === 'blocked' ? !QUEUE_BLOCKED_FROM.includes(row.blocked_from) : row.blocked_from !== null)
          || (needs && !row.needs_operator.includes(needs))
          || (state && row.state !== state) || (workflow && row.workflow !== workflow) || (run_id && row.id !== run_id)) return invalid
      previous = row.id
    }
    if (raw.next_cursor !== null && (raw.runs.length !== QUEUE_PAGE_SIZE || raw.next_cursor !== previous)) return invalid
    return { ok: true, page: { runs: raw.runs, next_cursor: raw.next_cursor } }
  } catch (error) {
    return { ok: false, error: errorText(error) }
  }
}

export async function readRunActivity(ctx, id, before = null) {
  if (!identifier(id, RUN_ID) || (before !== null && !isInt(before, 1, Number.MAX_SAFE_INTEGER))) {
    return { ok: false, error: 'Enter an exact workflow run ID.' }
  }
  try {
    const raw = await ctx.rest(`/activity?run_id=${id}${before === null ? '' : `&before=${before}`}`)
    if (raw?.ok !== true) return { ok: false, error: errorText(raw?.error) }
    const unreadable = { ok: false, error: 'Orchestra returned an invalid run activity page.' }
    if (raw.run_id !== id || !Array.isArray(raw.events) || raw.events.length > LIMITS.events) return unreadable
    let previous = before
    const events = []
    for (const item of raw.events) {
      const event = normalizeAuditEvent(item)
      if (event?.kind !== 'workflow' || event.workflow.runId !== id || !event.workflow.action
          || !event.workflow.workflow || !event.workflow.state || event.at === null
          || !isInt(event.id, 1, Number.MAX_SAFE_INTEGER) || (previous !== null && event.id >= previous)) return unreadable
      events.push(event)
      previous = event.id
    }
    if (raw.next_before !== null && (events.length !== LIMITS.events || raw.next_before !== previous)) return unreadable
    return { ok: true, page: { run_id: id, before, next_before: raw.next_before, events } }
  } catch (error) {
    return { ok: false, error: errorText(error) }
  }
}

function readWorkflowHistory(raw, runVersion) {
  if (!exactFields(raw, ['entries', 'partial']) || typeof raw.partial !== 'boolean'
      || !Array.isArray(raw.entries) || raw.entries.length > 20) return null
  let previous = Number.MAX_SAFE_INTEGER + 1
  for (const event of raw.entries) {
    if (!exactFields(event, ['id', 'at', 'action', 'state', 'version', 'artifact'])
        || !isInt(event.id, 1, previous - 1) || !Number.isSafeInteger(event.at)
        || !has(WORKFLOW_ACTIONS, event.action) || event.action === 'archive' || !WORKFLOW_STATES.includes(event.state)
        || (event.version !== null && !isInt(event.version, 1, runVersion))
        || (event.artifact !== null && !identifier(event.artifact, /^[0-9a-f]{64}$/))) return null
    previous = event.id
  }
  return raw
}

export async function readWorkflowRun(ctx, id) {
  if (!identifier(id, RUN_ID)) return { ok: false, error: 'Invalid workflow run ID.' }
  try {
    const raw = await ctx.rest(`/workflow-runs/${id}`)
    if (raw?.ok !== true) return { ok: false, error: errorText(raw?.error) }
    const item = raw.run
    const workflow = item?.workflow
    const required = typeof workflow === 'string' && has(WORKFLOW_CHECKS, workflow) ? WORKFLOW_CHECKS[workflow] : null
    const run = normalizeWorkflowRun(item, required)
    const actions = item?.allowed_actions
    if (!run || run.id !== id || !run.checks || (run.state === 'ready' && !run.approval)
        || typeof item.policy_stale !== 'boolean' || !Array.isArray(actions)
        || actions.length > Object.keys(OPERATOR_ACTION_LABELS).length
        || actions.some((action) => typeof action !== 'string' || !has(OPERATOR_ACTION_LABELS, action))) {
      return { ok: false, error: 'The server did not return matching workflow details and evidence.' }
    }
    return { ok: true, run: { ...run, allowed_actions: actions.slice() }, operatorWrites: raw.operator_writes === true,
      history: readWorkflowHistory(raw.history, run.version) }
  } catch (error) {
    return { ok: false, error: errorText(error) }
  }
}

async function recordWorkflowCheck(ctx, run, check, outcome) {
  const { id, artifact, revision, version } = run
  let acknowledged
  try {
    acknowledged = await ctx.rest(`/workflow-runs/${id}/checks`, {
      method: 'POST', body: { version, artifact, check, outcome },
    })
  } catch (error) {
    return { ok: false, error: errorText(error) }
  }
  const expected = { ok: true, id, version: version + 1, artifact, revision, check, outcome }
  if (!deepEqual(acknowledged, expected)) return { ok: false, error: errorText(acknowledged?.error) }
  const result = await readWorkflowRun(ctx, id)
  const stored = result.run?.checks.find((cell) => cell.id === check)
  if (!result.ok || result.run.version !== expected.version || result.run.artifact !== artifact || result.run.revision !== revision
      || stored?.outcome !== outcome || stored.actor !== 'operator') {
    return { ok: false, error: 'The recorded check did not match the run readback.' }
  }
  return result
}

async function runWorkflowJudge(ctx, run, artifactText) {
  const { id, artifact, revision, version } = run
  try {
    const receipt = await ctx.rest(`/workflow-runs/${id}/workflow-judge`, {
      method: 'POST', timeoutMs: 60_000, body: { version, artifact, artifact_text: artifactText, confirm: true },
    })
    const verdict = receipt?.judge_verdict
    if (!deepEqual(receipt, { ok: true, id, version: version + 1, artifact, revision, judge_verdict: verdict })
        || verdict?.recorded_by !== 'workflow_judge' || verdict.reviewed_version !== version) {
      return { ok: false, error: errorText(receipt?.error) }
    }
    const result = await readWorkflowRun(ctx, id)
    const stored = result.run
    if (!result.ok || stored.version !== receipt.version || stored.approval || !deepEqual(stored.judge_verdict, verdict)
        || !deepEqual(stored.checks, run.checks) || stored.state !== (verdict.decision === 'pass' ? 'review' : 'blocked')) {
      return { ok: false, error: 'The Workflow Judge verdict did not match the run readback.' }
    }
    return result
  } catch (error) {
    return { ok: false, error: errorText(error) }
  }
}

async function recordJudgeVerdict(ctx, run, decision, digest) {
  const { id, artifact, revision, version } = run
  const verdict = { decision, report_digest: digest, artifact, revision, reviewed_version: version, recorded_by: 'operator' }
  try {
    const receipt = await ctx.rest(`/workflow-runs/${id}/judge-verdict`, {
      method: 'POST', body: { version, artifact, decision, report_digest: digest },
    })
    if (!deepEqual(receipt, { ok: true, id, version: version + 1, artifact, revision, judge_verdict: verdict })) {
      return { ok: false, error: errorText(receipt?.error) }
    }
    const result = await readWorkflowRun(ctx, id)
    const stored = result.run
    if (!result.ok || stored.version !== receipt.version || stored.approval || !deepEqual(stored.judge_verdict, verdict)
        || !deepEqual(stored.checks, run.checks) || stored.state !== (decision === 'pass' ? 'review' : 'blocked')) {
      return { ok: false, error: 'The judge verdict did not match the run readback.' }
    }
    return result
  } catch (error) {
    return { ok: false, error: errorText(error) }
  }
}

async function approveWorkflowRun(ctx, run) {
  const { id, artifact, version, revision } = run
  let receipt
  try {
    receipt = await ctx.rest(`/workflow-runs/${id}/approval`, { method: 'POST', body: { version, artifact } })
  } catch (error) {
    return { ok: false, error: errorText(error) }
  }
  const approval = { actor: 'operator', decision: 'approved', artifact, revision }
  if (!deepEqual(receipt, { ok: true, id, version: version + 1, artifact, revision, approval })) {
    return { ok: false, error: errorText(receipt?.error) }
  }
  const result = await readWorkflowRun(ctx, id)
  const stored = result.run
  if (!result.ok || !stored.approval || stored.version !== receipt.version || stored.artifact !== artifact
      || stored.revision !== revision || !deepEqual(stored.checks, run.checks) || !deepEqual(stored.judge_verdict, run.judge_verdict)) {
    return { ok: false, error: 'The stored approval did not match the run readback.' }
  }
  return result
}

async function archiveWorkflowRun(ctx, run) {
  const { id, version, artifact, revision, state, workflow } = run
  const path = `/workflow-runs/${id}/archive`
  try {
    const reply = await ctx.rest(path, { method: 'POST', body: { version, artifact } })
    const receipt = reply?.receipt
    if (typeof receipt?.policy_stale !== 'boolean' || (run.policy_stale && !receipt.policy_stale)
        || !deepEqual(reply, { ok: true, receipt: { id, version, artifact, revision, state, policy_stale: receipt.policy_stale } })) {
      return null
    }
    const marker = await ctx.rest(path)
    return deepEqual(marker, { ok: true, archive: { id, workflow, state, action: 'archive' } }) ? receipt : null
  } catch {
    return null
  }
}

export function normalizePolicyReadback(raw) {
  if (!isObj(raw)) return { ok: false, error: 'Policy response was not a JSON object.' }
  if (raw.ok !== true) {
    return { ok: false, error: safeText(typeof raw.error === 'string' ? raw.error : 'Policy request failed.', MAX_ERROR) }
  }
  if (!isInt(raw.revision, 0, Number.MAX_SAFE_INTEGER)) {
    return { ok: false, error: 'Policy revision must be a non-negative integer.' }
  }
  const coerced = coercePolicy(raw.policy)
  if (!coerced) return { ok: false, error: 'Server returned an unrecognized policy shape.' }
  const modelCatalog = normalizeModelCatalog(raw.model_catalog)
  const policy = modelCatalog ? applyPolicyMetadata(coerced, modelCatalog) : coerced
  return { ok: true, revision: raw.revision, policy, ...delegationReadback(raw.delegation) }
}

export async function readPolicy(ctx) {
  try {
    return normalizePolicyReadback(await ctx.rest('/policy'))
  } catch (error) {
    return { ok: false, error: errorText(error) }
  }
}

export function normalizeProjectsReadback(raw) {
  if (!isObj(raw) || raw.ok !== true) {
    const message = isObj(raw) && typeof raw.error === 'string' && raw.error.trim()
      ? raw.error.trim() : 'Projects directory request failed.'
    return { ok: false, error: safeText(message, MAX_ERROR) }
  }
  if (typeof raw.projects_directory !== 'string' || !raw.projects_directory.trim()
      || raw.projects_directory.length > PROJECTS_PATH_LIMIT) {
    return { ok: false, error: 'The server did not return a usable projects directory.' }
  }
  return { ok: true, projects_directory: raw.projects_directory }
}

export async function readProjects(ctx) {
  try {
    return normalizeProjectsReadback(await ctx.rest('/projects'))
  } catch (error) {
    return { ok: false, error: errorText(error) }
  }
}

/** PUT the exact directory, then confirm the effective value with a fresh GET. */
export async function saveProjects(ctx, directory) {
  if (typeof directory !== 'string' || !directory.trim() || directory.length > PROJECTS_PATH_LIMIT) {
    return { ok: false, saved: false, error: 'Enter a projects directory path to save.' }
  }
  let saved
  try {
    saved = await ctx.rest('/projects', { method: 'PUT', body: { projects_directory: directory } })
  } catch (error) {
    return { ok: false, saved: false, error: `Projects directory was not saved: ${errorText(error)}` }
  }
  const written = normalizeProjectsReadback(saved)
  if (!written.ok) return { ok: false, saved: false, error: `Projects directory was not saved: ${written.error}` }
  let raw
  try {
    raw = await ctx.rest('/projects')
  } catch (error) {
    return { ok: false, saved: true, error: `Saved, but readback failed: ${errorText(error)}` }
  }
  const readback = normalizeProjectsReadback(raw)
  if (!readback.ok) return { ok: false, saved: true, error: `Saved, but readback failed: ${readback.error}` }
  if (readback.projects_directory !== written.projects_directory) {
    return { ok: false, saved: true,
      error: `Saved, but readback shows a different directory: ${readback.projects_directory}` }
  }
  return { ok: true, saved: true, directory: readback.projects_directory }
}

/** Policy-only state is rendered with activity explicitly unavailable, never as empty activity. */
export function policyOnlyOverview(revision, policy, activityError = 'Activity is unavailable.', modelCatalog = null, delegation) {
  if (!isInt(revision, 0, Number.MAX_SAFE_INTEGER)) return null
  const coerced = coercePolicy(policy)
  if (!coerced) return null
  const catalog = isObj(modelCatalog) ? modelCatalog : {}
  return {
    revision, policy: coercePolicy(applyPolicyMetadata(coerced, catalog)), active: [], outcomes: [], events: [], runs: [], workflows: [],
    activityAvailable: false, activityError: safeText(activityError || 'Activity is unavailable.', MAX_ERROR),
    modelCatalog: catalog, modelCatalogAvailable: Boolean(modelCatalog), ...delegationReadback(delegation),
  }
}

function policyRefusal(error) {
  if (!error || typeof error.message !== 'string' || error.message.length > MAX_POLICY_REFUSAL_WIRE) return null
  // The pinned preload forwards this single ipcRenderer.invoke wrapper to plugins.
  const match = /^(?:Error invoking remote method 'hermes:api': Error: )?(\d{3}): ([\s\S]*)$/.exec(error.message)
  if (!match) return null
  const status = Number(match[1])
  if (!POLICY_REJECTION_STATUSES.includes(status)) return null
  const typed = Number.isInteger(error.statusCode) ? error.statusCode
    : Number.isInteger(error.status) ? error.status : null
  if (typed !== null && typed !== status) return null
  let body
  try {
    body = JSON.parse(match[2])
  } catch {
    return null
  }
  if (!isObj(body) || Object.keys(body).length !== 3 || body.ok !== false
      || body.code !== 'orchestra_policy_not_written' || !has(body, 'error')) return null
  if (typeof body.error !== 'string' || !body.error.trim() || body.error.length > MAX_ERROR) return null
  return safeText(body.error.trim(), MAX_ERROR)
}

/**
 * PUT the exact base revision + policy, then read the policy-only endpoint back.
 * Only equal revision and equal requested policy counts as verified. No retry or
 * conflict rebase. Only a positive policy-endpoint refusal envelope is a
 * definitive failure; transport, intermediary, malformed, and timeout outcomes
 * stay ambiguous and lock saving until policy readback or deliberate discard.
 */
export async function savePolicy(ctx, revision, policy) {
  if (!isInt(revision, 0, Number.MAX_SAFE_INTEGER)) {
    return { ok: false, saved: false, verified: false, ambiguous: false, error: 'Base revision must be a non-negative integer.' }
  }
  const requested = coercePolicy(policy)
  if (!requested) return { ok: false, saved: false, verified: false, ambiguous: false, error: 'Policy draft is not valid.' }
  let saved
  try {
    saved = await ctx.rest('/policy', { method: 'PUT', body: { revision, policy: requested } })
  } catch (error) {
    const refusal = policyRefusal(error)
    if (refusal !== null) {
      return { ok: false, saved: false, verified: false, ambiguous: false, error: refusal }
    }
    return { ok: false, saved: false, verified: false, ambiguous: true, policy: requested,
      error: `Save outcome is unknown; refresh to check for revision ${revision + 1}. ${errorText(error)}` }
  }
  if (!isObj(saved) || saved.ok !== true) {
    return { ok: false, saved: false, verified: false, ambiguous: true, policy: requested,
      error: 'Save outcome is unknown (unrecognized response). Refresh to verify whether it was stored.' }
  }
  // The store keeps the base revision for an exact no-op and increments it for an update.
  if (!isInt(saved.revision, 0, Number.MAX_SAFE_INTEGER)
      || (saved.revision !== revision && saved.revision !== revision + 1)) {
    return { ok: false, saved: false, verified: false, ambiguous: true, policy: requested,
      error: 'Save outcome is unknown (malformed success response). Refresh to verify whether it was stored.' }
  }
  const written = coercePolicy(saved.policy)
  if (!written) {
    return { ok: false, saved: false, verified: false, ambiguous: true, policy: requested,
      error: 'Save outcome is unknown (malformed success response). Refresh to verify whether it was stored.' }
  }
  let readback
  try {
    readback = await ctx.rest('/policy')
  } catch (error) {
    return { ok: false, saved: true, verified: false, revision: saved.revision, policy: requested,
      error: `Saved, but readback failed: ${errorText(error)}` }
  }
  const normalized = normalizePolicyReadback(readback)
  if (!normalized.ok) {
    return { ok: false, saved: true, verified: false, revision: saved.revision, policy: requested,
      error: `Saved, but readback failed: ${normalized.error}` }
  }
  const responseMatches = policyEqual(written, requested)
  const readbackMatches = normalized.revision === saved.revision && policyEqual(normalized.policy, requested)
  if (!responseMatches || !readbackMatches) {
    const reason = !responseMatches && !readbackMatches ? 'the save response and readback did not match the requested policy'
      : !responseMatches ? 'the save response did not match the requested policy'
        : `readback shows a different state (revision ${normalized.revision})`
    return { ok: false, saved: true, verified: false, revision: saved.revision, policy: requested,
      readback: { revision: normalized.revision, policy: normalized.policy, ...delegationReadback(normalized.delegation) },
      error: `Saved at revision ${saved.revision}, but ${reason}. Not verified.` }
  }
  return { ok: true, saved: true, verified: true, revision: saved.revision, policy: requested, ...delegationReadback(normalized.delegation) }
}

export function aliasAutoPolicy(overviewPolicy, draft, aliasReview = null) {
  if (!isObj(overviewPolicy) || !isObj(draft) || !isObj(draft.aliases) || !isObj(draft.roles)) return null
  const merged = cloneJson(overviewPolicy)
  merged.aliases = cloneJson(draft.aliases)
  merged.roles = cloneJson(draft.roles)
  if (aliasReview) merged.review = cloneJson(aliasReview)
  return coercePolicy(merged)
}

export function aliasResidualDraft(draft, savedPolicy) {
  const saved = coercePolicy(savedPolicy)
  if (!isObj(draft) || !saved) return null
  return coercePolicy({ ...cloneJson(draft), aliases: cloneJson(saved.aliases), roles: cloneJson(saved.roles) })
}

function dirtyAgainst(state, draft) {
  return !state.overview || state.baseRevision !== state.overview.revision || !policyEqual(draft, state.overview.policy)
}

function policyDraft(state, draft) {
  return { ...state, draft, text: dumpPolicy(draft), dirty: dirtyAgainst(state, draft), message: null }
}

const AUTO_CONTROL_KEYS = ['review', 'provider_guard', 'max_parallel', 'max_brief_bytes']

export function controlAutoPolicy(base, edits, keys) {
  const candidate = { ...base }
  for (const key of keys) {
    if (!AUTO_CONTROL_KEYS.includes(key)) return null
    if (has(edits, key)) candidate[key] = edits[key]
    else delete candidate[key]
  }
  return coercePolicy(candidate)
}

function queueControl(state, key) {
  const pending = (state.controlSavePending ?? []).filter(entry => entry !== key)
  const changed = !deepEqual(state.draft[key] ?? null, state.overview?.policy[key] ?? null)
  return { ...state, controlSavePending: changed ? [...pending, key] : pending }
}

function routingDraftEditable(state) {
  return Boolean(state.draft && !state.jsonEditing && !state.jsonError && !state.refreshing && !state.policyReadFailed
    && !state.saving && !state.savedUnverified && !isStale(state))
}

function renameJudgeAlias(review, from, to) {
  return review && Object.fromEntries(Object.entries(review).map(([field, value]) =>
    [field, JUDGE_ALIAS_FIELDS.includes(field) && value === from ? to : value]))
}

function usesJudgeAlias(review, name) {
  return JUDGE_ALIAS_FIELDS.some((field) => review?.[field] === name)
}

function editAlias(state, action) {
  const editor = state.aliasEditor
  if (action.type === 'alias-editor/cancel') return editor ? { ...state, aliasEditor: null, aliasDetails: null } : state
  if (!routingDraftEditable(state)) return state
  if (action.type === 'alias-editor/open') {
    const key = action.name ?? null
    if (editor || (key === null ? Object.keys(state.draft.aliases).length >= 48 : !has(state.draft.aliases, key))) return state
    return { ...state, aliasDetails: state.aliasDetails === key ? key : null,
      aliasEditor: { key, fields: { intelligence: '', speed: '',
      ...(key === null ? NEW_ALIAS : state.draft.aliases[key]), name: key ?? '' }, error: '' } }
  }
  if (action.type === 'alias-editor/details') {
    if (!has(state.draft.aliases, action.name) || (editor && editor.key !== action.name)) return state
    return { ...state, aliasDetails: state.aliasDetails === action.name ? null : action.name }
  }
  if (!editor || (has(action, 'name') && editor.key !== action.name)) return state
  const fail = (error) => ({ ...state, aliasEditor: { ...editor, error } })
  if (action.type === 'alias-editor/field') {
    if (!has(editor.fields, action.field)) return state
    return { ...state, aliasEditor: { ...editor, fields: { ...editor.fields, [action.field]: action.value }, error: '' } }
  }
  const aliases = { ...state.draft.aliases }
  let roles = state.draft.roles
  if (action.type === 'alias-editor/remove') {
    if (editor.key === null || !has(aliases, editor.key)) return state
    if (usesJudgeAlias(state.draft.review, editor.key)) return fail('Change the Workflow Judge selection before removing this alias.')
    const references = ROLES.filter((role) => roles[role]?.includes(editor.key))
    if (references.length) return fail(`Remove this alias from these role chains first: ${references.join(', ')}.`)
    delete aliases[editor.key]
  } else if (action.type === 'alias-editor/apply') {
    const { name, ...alias } = editor.fields
    if (!identifier(name, ALIAS_NAME)) return fail('Use a lowercase alias ID of up to 48 characters.')
    if (editor.key !== name && has(aliases, name)) return fail('This alias already exists.')
    for (const field of ALIAS_NUMBERS) {
      const value = String(alias[field])
      alias[field] = /^\d+$/.test(value) ? Number(value) : NaN
    }
    for (const field of Object.keys(INTAKE_RATINGS)) if (alias[field] === '') delete alias[field]
    if (editor.key === null && state.overview?.delegation?.session_slots) alias.parallel = 0
    if (editor.key !== null && editor.key !== name) {
      delete aliases[editor.key]
      roles = Object.fromEntries(Object.entries(roles).map(([role, chain]) =>
        [role, chain.map((id) => id === editor.key ? name : id)]))
    }
    aliases[name] = alias
  } else return state
  const review = action.type === 'alias-editor/apply' && editor.key !== null
    ? renameJudgeAlias(state.draft.review, editor.key, editor.fields.name) : state.draft.review
  const draft = { ...state.draft, aliases, roles, ...(review ? { review } : {}) }
  const problem = policyProblem(draft)
  return problem ? fail(problem) : policyDraft({ ...state, aliasEditor: null, aliasDetails: null }, draft)
}

function editAliasTable(state, action) {
  if (!routingDraftEditable(state) || state.aliasEditor) return state
  const aliases = { ...state.draft.aliases }
  let roles = state.draft.roles
  let review = state.draft.review
  // Alias saves carry edits to saved references, not unrelated judge drafts.
  let aliasReview = state.aliasReview ?? state.overview?.policy.review
  if (action.type === 'alias/add') {
    const name = action.name
    if (!identifier(name, ALIAS_NAME) || has(aliases, name) || Object.keys(aliases).length >= 48 || !isObj(action.alias)) return state
    aliases[name] = { ...NEW_ALIAS, description: '', ...(state.overview?.delegation?.session_slots ? { parallel: 0 } : {}), ...action.alias }
  } else if (action.type === 'alias/rename') {
    const from = action.name, to = action.to
    if (!has(aliases, from) || !identifier(to, ALIAS_NAME) || (to !== from && has(aliases, to))) return state
    if (to !== from) {
      review = renameJudgeAlias(review, from, to)
      aliasReview = renameJudgeAlias(aliasReview, from, to)
      const renamed = {}
      for (const [name, alias] of Object.entries(aliases)) renamed[name === from ? to : name] = alias
      for (const key of Object.keys(aliases)) delete aliases[key]
      Object.assign(aliases, renamed)
      roles = Object.fromEntries(Object.entries(roles).map(([role, chain]) =>
        [role, chain.map((name) => name === from ? to : name)]))
    }
  } else if (action.type === 'alias/remove') {
    if (!has(aliases, action.name)) return state
    if (usesJudgeAlias(aliasReview, action.name) || usesJudgeAlias(review, action.name)) {
      return { ...state, aliasError: 'Change the Workflow Judge selection and wait for it to save before removing this alias.' }
    }
    delete aliases[action.name]
    roles = Object.fromEntries(Object.entries(roles)
      .map(([role, chain]) => [role, chain.filter((name) => name !== action.name)])
      .filter(([, chain]) => chain.length > 0))
  } else if (action.type === 'alias/move') {
    const keys = Object.keys(aliases)
    const from = keys.indexOf(action.name)
    const to = from + action.delta
    if (from < 0 || ![-1, 1].includes(action.delta) || !isInt(to, 0, keys.length - 1)) return state
    const moved = keys[to]
    keys[to] = keys[from]
    keys[from] = moved
    const reordered = {}
    for (const name of keys) reordered[name] = aliases[name]
    for (const name of Object.keys(aliases)) delete aliases[name]
    Object.assign(aliases, reordered)
  } else if (action.type === 'alias/set-model') {
    if (!has(aliases, action.name) || typeof action.provider !== 'string' || typeof action.model !== 'string') return state
    aliases[action.name] = { ...aliases[action.name], provider: action.provider, model: action.model }
  } else if (action.type === 'alias/edit') {
    const { name, field, value } = action
    if (!has(aliases, name)) return state
    let next
    if (['enabled', 'vision', 'judge_only'].includes(field) && typeof value === 'boolean') next = value
    else if (field === 'reasoning_effort' && (value === null || EFFORTS.includes(value))) next = value
    else if (field === 'availability' && ['configured', 'manual'].includes(value)) next = value
    else if (field === 'description' && value !== null && typeof value === 'string' && value.length <= 400 && !value.includes('\u0000')
      && value === value.trim()) next = value
    else if (RATING_FIELDS.includes(field) && (value === null || isInt(value, 0, 999)
      || INTAKE_RATINGS[field].includes(value))) next = value
    else if (field === 'context_tokens' && isInt(value, 1024, 10000000)) next = value
    else if (field === 'parallel' && state.overview?.delegation?.session_slots && isInt(value, 0, 999)) next = value
    else if (field === 'request_limit' && isInt(value, 0, 1000000)) next = value
    else if (field === 'window_seconds' && isInt(value, 60, 2678400)) next = value
    else if (['provider', 'model'].includes(field) && typeof value === 'string') next = value
    else return state
    const updated = { ...aliases[name] }
    if ((next === null && RATING_FIELDS.includes(field)) || (field === 'judge_only' && next === false)) delete updated[field]
    else updated[field] = next
    if (field === 'enabled' && typeof next === 'boolean') updated.availability = 'configured'
    aliases[name] = updated
  } else return state
  const draft = { ...state.draft, aliases, roles, ...(review ? { review } : {}) }
  const problem = policyProblem(draft) || (aliasReview ? policyProblem({ ...draft, review: aliasReview }) : '')
  if (problem) return { ...state, aliasError: problem }
  const drafts = { ...state.aliasDrafts }
  if (action.type === 'alias/edit') {
    delete drafts[`${action.name}:${action.field}`]
    if (['provider', 'model'].includes(action.field)) {
      delete drafts[`${action.name}:provider`]
      delete drafts[`${action.name}:model`]
    }
  } else if (action.type === 'alias/set-model') {
    delete drafts[`${action.name}:provider`]
    delete drafts[`${action.name}:model`]
  } else if (action.type === 'alias/rename') {
    if (action.to !== action.name) {
      const oldPrefix = `${action.name}:`
      for (const key of Object.keys(drafts)) {
        if (!key.startsWith(oldPrefix)) continue
        drafts[`${action.to}:${key.slice(oldPrefix.length)}`] = drafts[key]
        delete drafts[key]
      }
      delete drafts[`${action.to}:name`]
    }
  } else if (action.type === 'alias/remove') {
    for (const key of Object.keys(drafts)) {
      if (key.startsWith(`${action.name}:`)) delete drafts[key]
    }
  }
  const aliasDetails = action.type === 'alias/rename' && state.aliasDetails === action.name
    ? action.to
    : action.type === 'alias/remove' && state.aliasDetails === action.name ? null : state.aliasDetails
  const changed = !policyEqual(state.draft, draft)
  return { ...policyDraft(state, draft), jsonError: '', aliasDetails, aliasReview,
    aliasDrafts: drafts ?? {}, aliasAdd: action.type === 'alias/add' ? { ...ALIAS_ADD } : state.aliasAdd, aliasError: '',
    aliasSaveSeq: changed ? (state.aliasSaveSeq ?? 0) + 1 : state.aliasSaveSeq,
    aliasSavePending: changed ? true : Boolean(state.aliasSavePending) }
}

function editRole(state, { role, operation, index, name, delta }) {
  if (!routingDraftEditable(state) || state.aliasEditor || !ROLES.includes(role)) return state
  const roles = { ...state.draft.roles }
  const chain = [...(roles[role] ?? [])]
  if (operation === 'add') {
    if (!has(state.draft.aliases, name) || chain.includes(name) || chain.length >= 4) return state
    chain.push(name)
  } else if (isInt(index, 0, chain.length - 1)) {
    if (operation === 'remove') chain.splice(index, 1)
    else if (operation === 'move' && [-1, 1].includes(delta) && isInt(index + delta, 0, chain.length - 1)) {
      const [alias] = chain.splice(index, 1)
      chain.splice(index + delta, 0, alias)
    } else return state
  } else return state
  if (chain.length) roles[role] = chain
  else delete roles[role]
  return policyDraft(state, { ...state.draft, roles })
}

function aliasAddPending(state) {
  const add = state.aliasAdd
  return Boolean(add) && Object.entries(ALIAS_ADD).some(([field, value]) => add[field] !== value)
}

function hasPendingAliasDrafts(state) {
  return Object.keys(state.aliasDrafts ?? {}).length > 0
}

function fromSaved(state, overview, extra = {}) {
  return {
    ...state, status: 'ready', refreshing: false, overview, baseRevision: overview.revision,
    draft: cloneJson(overview.policy), text: dumpPolicy(overview.policy),
    parallelText: String(overview.policy.max_parallel), briefText: String(overview.policy.max_brief_bytes),
    dirty: false, jsonError: '', error: '', savedUnverified: false, policyReadFailed: false, pendingSave: null,
    providerGuardInput: null, controlSavePending: [], jsonEditing: false,
    aliasEditor: null, aliasDetails: null, aliasSavePending: false, aliasReview: null,
    aliasDrafts: hasPendingAliasDrafts(state) ? state.aliasDrafts : {},
    aliasAdd: aliasAddPending(state) ? state.aliasAdd : { ...ALIAS_ADD }, aliasError: '', ...extra,
  }
}

function restoreVerifiedSave(state, overview, residualDraft, controlKeys = []) {
  const saved = fromSaved(state, overview, {
    saving: false, message: { kind: 'ok', text: `Saved and verified at revision ${overview.revision}.` },
  })
  const residual = residualDraft ? coercePolicy(residualDraft) : null
  if (!residual) return saved
  return { ...saved, draft: residual, text: dumpPolicy(residual), dirty: dirtyAgainst(saved, residual),
    parallelText: state.parallelText, briefText: state.briefText, providerGuardInput: state.providerGuardInput,
    controlSavePending: (state.controlSavePending ?? []).filter(key => !controlKeys.includes(key)) }
}

function samePolicyRevision(left, right) {
  return Boolean(left && left.revision === right.revision && policyEqual(left.policy, right.policy))
}

function withoutActivity(overview, error) {
  return policyOnlyOverview(overview.revision, overview.policy, error,
    overview.modelCatalogAvailable ? overview.modelCatalog : null, overview.delegation)
}

function predatesAcknowledgedSave(overview, pendingSave) {
  return pendingSave?.acknowledged && overview.revision < pendingSave.revision
}

export function reducer(state, action) {
  const next = reducePanel(state, action)
  // Invalidate past previews even if a refresh or edit restores the same inputs.
  if (next !== state && (action.type === 'load/start' || action.type === 'save/start'
      || action.type === 'migration/use' || action.type === 'alias-catalog/merge'
      || action.type.startsWith('draft/') || action.type.startsWith('alias/')
      || (action.type.startsWith('alias-editor/') && next.draft !== state.draft))) {
    return { ...next, previewGeneration: state.previewGeneration + 1 }
  }
  return next
}

function observeRunVersion(detail, runs, previous) {
  if (!detail || detail.receipt) return detail
  // Remember newer queue summaries for this open run even when the page is cleared.
  const observedVersion = Math.max(detail.observedVersion ?? 0,
    previous?.id === detail.id ? previous.observedVersion ?? 0 : 0,
    runs?.find((run) => run.id === detail.id)?.version ?? 0)
  return observedVersion > (detail.observedVersion ?? 0) ? { ...detail, observedVersion } : detail
}

function knownWorkflowVersion(detail, overview) {
  return Math.max(detail.observedVersion ?? 0, overview.runs.find((run) => run.id === detail.id)?.version ?? 0)
}

function reducePanel(state, action) {
  switch (action.type) {
    case 'projects/load-start':
      return { ...state, projects: { ...(state.projects ?? EMPTY_PROJECTS), loading: true, error: '' } }
    case 'projects/load-ok': {
      if (typeof action.directory !== 'string' || !action.directory.trim() || action.directory.length > PROJECTS_PATH_LIMIT) return state
      const projects = state.projects ?? EMPTY_PROJECTS
      return { ...state, projects: { ...projects, directory: action.directory,
        text: projects.text === projects.directory ? action.directory : projects.text,
        loaded: true, loading: false, error: '' } }
    }
    case 'projects/load-fail':
      return { ...state, projects: { ...(state.projects ?? EMPTY_PROJECTS), loading: false,
        error: safeText(typeof action.error === 'string' && action.error.trim() ? action.error : 'Projects directory unavailable.', MAX_ERROR) } }
    case 'projects/edit':
      if ((state.projects ?? EMPTY_PROJECTS).saving || typeof action.value !== 'string' || action.value.length > PROJECTS_PATH_LIMIT) return state
      return { ...state, projects: { ...(state.projects ?? EMPTY_PROJECTS), text: action.value, error: '', saved: false } }
    case 'projects/save-start':
      return { ...state, projects: { ...(state.projects ?? EMPTY_PROJECTS), saving: true, error: '', saved: false } }
    case 'projects/save-ok': {
      if (typeof action.directory !== 'string' || !action.directory.trim() || action.directory.length > PROJECTS_PATH_LIMIT) return state
      return { ...state, projects: { ...(state.projects ?? EMPTY_PROJECTS), directory: action.directory, text: action.directory,
        loaded: true, loading: false, saving: false, error: '', saved: true } }
    }
    case 'projects/save-fail':
      return { ...state, projects: { ...(state.projects ?? EMPTY_PROJECTS), saving: false,
        error: safeText(typeof action.error === 'string' && action.error.trim() ? action.error : 'Projects directory was not saved.', MAX_ERROR) } }
    case 'provider-health/result': {
      const providerHealth = readProviderHealth(action.observation) ?? withoutProviderObservation(state.providerHealth)
      return deepEqual(state.providerHealth, providerHealth) ? state : { ...state, providerHealth }
    }
    case 'provider-health/reset':
      return state.providerHealth ? { ...state, providerHealth: null } : state
    case 'workflow/queue':
      return { ...state, workflowQueue: action.queue,
        workflowDetail: observeRunVersion(state.workflowDetail, action.queue.page?.runs) }
    case 'workflow/detail':
      return { ...state, workflowDetail: observeRunVersion(action.detail, state.workflowQueue.page?.runs, state.workflowDetail) }
    case 'workflow/archived': {
      const { receipt } = action
      return { ...state, workflowDetail: { id: receipt.id, receipt },
        overview: { ...state.overview, lastLoadedActivity: true,
          runs: state.overview.runs.filter((run) => run.id !== receipt.id) } }
    }
    case 'alias-catalog/merge': {
      if (!state.overview || !state.draft || typeof action.key !== 'string') return state
      const entry = normalizeCatalogMetadata(action.entry)
      if (!entry) return state
      const catalog = { ...(state.overview.modelCatalog || {}), [action.key]: entry }
      const draft = state.jsonEditing ? state.draft : applyPolicyMetadata(state.draft, catalog)
      if (draft === state.draft && state.overview.modelCatalogAvailable && deepEqual(catalog, state.overview.modelCatalog)) return state
      const overview = { ...state.overview, modelCatalog: catalog, modelCatalogAvailable: true }
      if (draft === state.draft) return { ...state, overview }
      return { ...state, overview, draft, text: dumpPolicy(draft), jsonError: '', dirty: dirtyAgainst({ ...state, overview }, draft) }
    }
    case 'load/start':
      return { ...state, status: state.overview ? 'ready' : 'loading', refreshing: Boolean(state.overview), message: null }
    case 'load/fail':
      if (!state.overview) return { ...state, status: 'error', refreshing: false, error: action.error }
      return {
        ...state, status: 'ready', refreshing: false, error: '', policyReadFailed: true,
        overview: withoutActivity(state.overview, action.error),
        message: { kind: 'error', text: `Refresh failed: ${action.error}` },
      }
    case 'load/ok': {
      let overview = action.overview
      const current = state.overview
      if (action.activityPending && current?.activityAvailable && samePolicyRevision(current, overview)) {
        overview = { ...current, lastLoadedActivity: true,
          modelCatalog: overview.modelCatalog, modelCatalogAvailable: overview.modelCatalogAvailable,
          ...delegationReadback(overview.delegation) }
      }
      if (state.savedUnverified) {
        const target = state.pendingSave
        if (target && overview.revision === target.revision && policyEqual(overview.policy, target.policy)) {
          const residual = target.aliasOnly ? aliasResidualDraft(state.draft, overview.policy)
            : target.controlKeys?.length ? controlAutoPolicy(state.draft, overview.policy, target.controlKeys) : null
          return restoreVerifiedSave(state, overview, residual, target.controlKeys)
        }
        return {
          ...state, status: 'ready', refreshing: false, error: '', policyReadFailed: false,
          overview: overview.activityAvailable && predatesAcknowledgedSave(overview, target)
            ? withoutActivity(overview, 'Activity predates the acknowledged save.') : overview,
          pendingSave: { ...target, conflict: true },
          message: { kind: 'error', text: `The requested policy could not be verified at server revision ${overview.revision}. Your draft was kept.` },
        }
      }
      if (!state.overview || !hasDraftEdits(state)) {
        return fromSaved(state, overview, {
          message: action.keepMessage ? state.message : null,
          error: '',
        })
      }
      // Keep the user's draft; a newer server revision will show the stale banner and lock saving.
      return { ...state, status: 'ready', refreshing: false, overview, error: '', policyReadFailed: false }
    }
    case 'snapshot/ok': {
      const { overview } = action
      const current = state.overview
      if (!current || predatesAcknowledgedSave(overview, state.pendingSave)) return state
      if (overview.revision <= current.revision) {
        if (samePolicyRevision(current, overview)) {
          if (overview.activityAvailable) return { ...state, overview, policyReadFailed: false }
          if (overview.delegation && !deepEqual(current.delegation, overview.delegation)) {
            return { ...state, overview: { ...current, delegation: overview.delegation } }
          }
        }
        if (current.lastLoadedActivity && overview.activityAvailable) {
          return { ...state, overview: withoutActivity(current, 'Activity does not match the current policy revision.') }
        }
        return state
      }
      // A late snapshot can advance the displayed policy, but it cannot verify a save.
      if (state.savedUnverified || state.saving || hasDraftEdits(state)) return { ...state, overview, policyReadFailed: false }
      return fromSaved(state, overview, { message: state.message })
    }
    case 'activity/fail':
      return state.overview && (!state.overview.activityAvailable || state.overview.lastLoadedActivity)
        ? { ...state, overview: withoutActivity(state.overview, action.error) }
        : state
    case 'tab/set':
      return TABS.some(([id]) => id === action.tab) ? { ...state, tab: action.tab } : state
    case 'timeline/open-run':
      return identifier(action.id, RUN_ID) ? { ...state, tab: 'timeline', timelineFilter: 'all',
        timelineCriteria: normalizeTimelineCriteria({ run: action.id }), runActivity: { input: action.id } } : state
    case 'timeline/run-activity':
      return { ...state, runActivity: action.result }
    case 'timeline/filter':
      return typeof action.filter === 'string' && has(AUDIT_FILTERS, action.filter) ? { ...state, timelineFilter: action.filter } : state
    case 'timeline/criteria':
      return { ...state, timelineCriteria: normalizeTimelineCriteria({ ...state.timelineCriteria, [action.field]: action.value }) }
    case 'migration/cancel':
      return { ...state, migration: { text: '' } }
    case 'migration/text': {
      const text = action.text
      return { ...state, migration: typeof text === 'string' && text.length <= 65_536
        && new TextEncoder().encode(text).length <= 65_536
        ? { text } : { text: '', error: 'Migration JSON must be at most 64 KiB.' } }
    }
    case 'migration/review': {
      if (!migrationAllowed(state) || !state.migration.text) return state
      const review = parseMigrationReview(state.migration.text)
      return { ...state, migration: review ? { ...state.migration, ...review, revision: state.overview.revision }
        : { text: state.migration.text, error: 'Paste a complete Orchestra policy with the legacy routing field disabled.' } }
    }
    case 'migration/use': {
      const { policy, revision } = state.migration
      if (!migrationAllowed(state) || !policy || revision !== state.overview.revision) return state
      const updated = reducer(state, { type: 'draft/json', text: dumpPolicy(policy) })
      return { ...updated, migration: { text: '' } }
    }
    case 'draft/provider-guard': {
      if (!routingDraftEditable(state) || state.providerHealth?.supported !== true
          || !PROVIDER_GUARD_KEYS.includes(action.field)) return state
      const toggle = action.field === 'check_availability' || action.field === 'limit_enabled'
      if (typeof action.value !== (toggle ? 'boolean' : 'string')) return state
      const input = { ...providerGuardInput(state), [action.field]: action.value }
      const next = { ...state, providerGuardInput: input, message: null }
      if (providerGuardProblem(input)) return next
      const draft = { ...state.draft }
      if (!input.provider) delete draft.provider_guard
      else draft.provider_guard = { ...input, limit: input.limit_enabled
        ? Number(input.limit) : (state.draft.provider_guard?.limit ?? 1) }
      if (!input.limit_enabled) input.limit = String(draft.provider_guard?.limit ?? 1)
      const edited = policyDraft(next, draft)
      return action.autosave && toggle ? queueControl(edited, 'provider_guard') : edited
    }
    case 'draft/control-commit': {
      if (!routingDraftEditable(state) || !AUTO_CONTROL_KEYS.includes(action.key)) return state
      return queueControl(state, action.key)
    }
    case 'draft/number': {
      if (!state.draft || state.jsonEditing || state.saving || state.savedUnverified) return state
      if (action.key === 'max_parallel' && usesHermesParallel(state.overview)) return state
      const text = String(action.text)
      const next = { ...state, [action.key === 'max_parallel' ? 'parallelText' : 'briefText']: text, message: null }
      const what = action.key === 'max_parallel' ? ['max_parallel', 1, 12] : ['max_brief_bytes', 1024, 64000]
      const value = /^\d+$/.test(text.trim()) ? Number(text.trim()) : NaN
      if (!isInt(value, what[1], what[2])) return next
      const draft = { ...state.draft, [what[0]]: value }
      return { ...next, draft, text: dumpPolicy(draft), dirty: dirtyAgainst(state, draft) }
    }
    case 'alias-editor/open':
    case 'alias-editor/field':
    case 'alias-editor/apply':
    case 'alias-editor/remove':
    case 'alias-editor/details':
    case 'alias-editor/cancel':
      return editAlias(state, action)
    case 'alias/add':
    case 'alias/rename':
    case 'alias/remove':
    case 'alias/move':
    case 'alias/set-model':
    case 'alias/edit':
      return editAliasTable(state, action)
    case 'alias-draft/set': {
      if (!routingDraftEditable(state) || state.aliasEditor || !has(state.draft.aliases, action.name)
          || typeof action.field !== 'string' || !/^[a-z_]+$/.test(action.field)
          || typeof action.value !== 'string' || action.value.length > 1024) return state
      return { ...state, aliasDrafts: { ...state.aliasDrafts, [`${action.name}:${action.field}`]: action.value }, aliasError: '' }
    }
    case 'alias-draft/add': {
      if (!routingDraftEditable(state) || state.aliasEditor || typeof action.field !== 'string'
          || !has(state.aliasAdd, action.field)
          || (typeof action.value !== 'string' && typeof action.value !== 'boolean')
          || (typeof action.value === 'string' && action.value.length > 1024)) return state
      return { ...state, aliasAdd: { ...state.aliasAdd, [action.field]: action.value }, aliasError: '' }
    }
    case 'alias-draft/clear': {
      if (typeof action.name !== 'string' || typeof action.field !== 'string') return { ...state, aliasDrafts: {}, aliasError: '' }
      const aliasDrafts = { ...state.aliasDrafts }
      delete aliasDrafts[`${action.name}:${action.field}`]
      return { ...state, aliasDrafts, aliasError: '' }
    }
    case 'alias-draft/error':
      return { ...state, aliasError: typeof action.error === 'string' ? safeText(action.error, MAX_ERROR) : '' }
    case 'draft/role':
      return editRole(state, action)
    case 'draft/review': {
      if (!routingDraftEditable(state) || !has(REVIEW_DEFAULTS, action.field)) return state
      const review = readReview({ ...state.draft.review, [action.field]: action.value })
      if (!review) return state
      const draft = { ...state.draft, review }
      if (deepEqual(review, REVIEW_DEFAULTS)) delete draft.review
      const edited = policyDraft(state, draft)
      return action.autosave ? queueControl(edited, 'review') : edited
    }
    case 'draft/alias': {
      if (!routingDraftEditable(state) || state.aliasEditor || !action.name || !has(state.draft.aliases, action.name)) return state
      const alias = state.draft.aliases[action.name]
      let updated
      if (['enabled', 'vision'].includes(action.field) && typeof action.value === 'boolean') updated = { ...alias, [action.field]: action.value }
      else if (action.field === 'reasoning_effort' && (action.value === null || EFFORTS.includes(action.value))) updated = { ...alias, reasoning_effort: action.value }
      else if (action.field === 'availability' && ['configured', 'manual'].includes(action.value)) updated = { ...alias, availability: action.value }
      else return state
      const draft = { ...state.draft, aliases: { ...state.draft.aliases, [action.name]: updated } }
      if (policyProblem(draft)) return state
      return { ...state, draft, text: dumpPolicy(draft), dirty: dirtyAgainst(state, draft), jsonError: '', message: null }
    }
    case 'draft/json': {
      if (state.saving || state.savedUnverified || state.aliasEditor || state.aliasSavePending
          || state.controlSavePending?.length) return state
      const text = String(action.text)
      const base = { ...state, text, jsonEditing: true, message: null }
      if (!state.overview) return base
      let parsed
      try {
        parsed = JSON.parse(text)
      } catch (error) {
        return { ...base, jsonError: `JSON syntax: ${safeText(String(error?.message || error), 140)}`, dirty: true }
      }
      const problem = policyProblem(parsed)
      if (problem) return { ...base, jsonError: problem, dirty: true }
      const draft = parsed
      return {
        ...base, draft, jsonError: '', dirty: dirtyAgainst(state, draft), providerGuardInput: null,
        parallelText: String(draft.max_parallel), briefText: String(draft.max_brief_bytes),
      }
    }
    case 'draft/format': {
      if (!state.draft || state.saving || state.savedUnverified || state.jsonError) return state
      return { ...state, text: dumpPolicy(state.draft), jsonError: '', message: null }
    }
    case 'draft/discard': {
      if (!state.overview || state.saving || state.refreshing || (state.savedUnverified && !state.pendingSave?.conflict)) return state
      return fromSaved(state, state.overview, { message: null, policyReadFailed: state.policyReadFailed })
    }
    case 'save/start':
      return { ...state, saving: true, message: null, savedUnverified: false, pendingSave: null }
    case 'save/ok': {
      let overview = action.overview
      if (!overview) {
        const revision = action.revision
        const policy = coercePolicy(action.policy)
        if (!isInt(revision, 0, Number.MAX_SAFE_INTEGER) || !policy) return state
        overview = state.overview?.activityAvailable && samePolicyRevision(state.overview, { revision, policy })
          ? { ...state.overview, ...delegationReadback(action.delegation) }
          : policyOnlyOverview(revision, policy, action.activityError || 'Activity has not been reloaded since the policy was saved.',
            state.overview?.modelCatalogAvailable ? state.overview.modelCatalog : null, action.delegation ?? state.overview?.delegation)
        if (!overview) return state
      }
      return restoreVerifiedSave(state, overview, action.residualDraft, action.controlKeys)
    }
    case 'save/unverified':
    case 'save/ambiguous': {
      const policy = isObj(action.policy) ? action.policy : state.draft
      const pendingSave = policy ? {
        revision: action.revision ?? state.baseRevision + 1, policy: cloneJson(policy),
        acknowledged: action.type === 'save/unverified',
        ...(action.aliasOnly ? { aliasOnly: true } : {}),
        ...(action.controlKeys?.length ? { controlKeys: action.controlKeys } : {}),
      } : null
      let overview = action.overview
      if (!overview && isObj(action.readback)) {
        overview = policyOnlyOverview(action.readback.revision, action.readback.policy,
          action.activityError || 'Activity is unavailable.', null, action.readback.delegation ?? state.overview?.delegation)
      }
      if (!overview && state.overview && predatesAcknowledgedSave(state.overview, pendingSave)) {
        overview = withoutActivity(state.overview, 'Activity is from before the acknowledged save. Refresh to verify the policy and reload activity.')
      }
      return {
        ...state, saving: false, savedUnverified: true, aliasSavePending: false,
        providerHealth: withoutProviderObservation(state.providerHealth),
        pendingSave,
        overview: overview || state.overview,
        message: { kind: 'error', text: action.error },
      }
    }
    case 'save/fail':
      return { ...state, saving: false, savedUnverified: false, aliasSavePending: false, controlSavePending: [], pendingSave: null,
        message: { kind: 'error', text: action.error } }
    default:
      return state
  }
}

export function numberProblem(state) {
  if (!state.draft) return ''
  if (!usesHermesParallel(state.overview)
      && (!/^\d+$/.test(state.parallelText.trim()) || !isInt(Number(state.parallelText), 1, 12))) return `${TASK_CAP_LABEL} must be a whole number from 1 to 12.`
  if (!/^\d+$/.test(state.briefText.trim()) || !isInt(Number(state.briefText), 1024, 64000)) return 'max_brief_bytes must be a whole number from 1024 to 64000.'
  return ''
}

function hasDraftEdits(state) {
  return state.dirty || Boolean(state.aliasEditor) || Boolean(numberProblem(state))
    || Boolean(providerGuardProblem(providerGuardInput(state))) || hasPendingAliasDrafts(state) || aliasAddPending(state)
}

export function isStale(state) {
  return Boolean(state.overview && state.draft && hasDraftEdits(state) && state.baseRevision !== state.overview.revision)
}

export function canSave(state, aliasOnly = false) {
  return Boolean(state.overview && state.draft && state.dirty && !state.saving && !state.refreshing
    && !state.savedUnverified && !state.policyReadFailed && !state.aliasEditor && !state.jsonError && !numberProblem(state)
    && (aliasOnly || !providerGuardProblem(providerGuardInput(state))) && !isStale(state))
}

export function admissionAllowance(row, alias) {
  if (!Number.isSafeInteger(row?.used) || !alias) return 'Admission count unavailable'
  const window = `rolling ${alias.window_seconds.toLocaleString('en-US')}s`
  return alias.request_limit
    ? `${row.used.toLocaleString('en-US')} admitted · ${Math.max(alias.request_limit - row.used, 0).toLocaleString('en-US')} remaining · ${window}`
    : `${row.used.toLocaleString('en-US')} admitted · no admission ceiling · ${window}`
}

export function outcomeAllowance(row, compact = false) {
  if (!row || !row.tracked) return compact ? '—' : 'No tracked outcome'
  const parts = compact ? [] : [`${row.tracked.toLocaleString('en-US')} tracked`]
  for (const [field, label] of [['completed', compact ? 'done' : 'completed'], ['failed', 'failed'], ['interrupted', 'interrupted'],
    ['never_started', compact ? 'not started' : 'never started'], ['pending', 'pending']]) {
    if (row[field]) parts.push(`${row[field].toLocaleString('en-US')} ${label}`)
  }
  return parts.join(' · ')
}

const OVERVIEW_CELL = { ...S.td, padding: '4px 8px', verticalAlign: 'middle', whiteSpace: 'nowrap', overflowWrap: 'normal' }
const OVERVIEW_LINE = { display: 'block', overflow: 'hidden', textOverflow: 'ellipsis' }
const OVERVIEW_COUNT = { textAlign: 'right', fontVariantNumeric: 'tabular-nums' }
const OVERVIEW_COLUMNS = [
  ['Alias', '15%'], ['Provider / model', 'auto'], ['Status', '96px'], ['Accepted', '120px'], ['Outcomes', '210px'],
]

const POLICY_ALIAS_FIELDS = Object.freeze([
  ['provider', 'Provider'], ['model', 'Model'], ['vision', 'Vision'],
  ['context_tokens', 'Context'], ['reasoning_effort', 'Effort'], ['enabled', 'Status'],
  ['parallel', 'Parallel'], ['request_limit', 'Admission limit'], ['window_seconds', 'Window'],
  ['description', 'Description'], ['intelligence', 'IQ'], ['speed', 'Speed'], ['judge_only', 'Judge only'],
])

export function policyChangeSummary(current, draft) {
  if (!current || !draft) return null
  const controls = []
  const display = (value, field) => field === 'availability' && value === 'manual'
    ? 'held' : value === true ? 'on' : value === false ? 'off' : value == null ? 'none' : String(value)
  for (const [field, label] of [['enabled', 'Legacy routing field'], ['max_parallel', TASK_CAP_LABEL], ['max_brief_bytes', 'Max brief bytes']]) {
    if (current[field] !== draft[field]) controls.push(`${label}: ${display(current[field])} → ${display(draft[field])}`)
  }
  for (const [field, label] of [['provider', 'Hermes provider'], ['check_availability', 'Check availability'],
    ['limit_enabled', 'Limit distinct models'], ['limit', 'Provider model limit']]) {
    const before = current.provider_guard?.[field], after = draft.provider_guard?.[field]
    if (before !== after) controls.push(`${label}: ${display(before)} → ${display(after)}`)
  }
  controls.push(...reviewChangeLines(Object.fromEntries(Object.entries(REVIEW_DEFAULTS).map(([field, fallback]) =>
    [field, [current.review?.[field] ?? fallback, draft.review?.[field] ?? fallback]]))))
  const aliases = []
  for (const name of new Set([...Object.keys(current.aliases), ...Object.keys(draft.aliases)])) {
    if (!has(current.aliases, name)) { aliases.push(`Added ${name}`); continue }
    if (!has(draft.aliases, name)) { aliases.push(`Removed ${name}`); continue }
    const changes = POLICY_ALIAS_FIELDS.filter(([field]) => current.aliases[name][field] !== draft.aliases[name][field])
      .map(([field, label]) => `${label}: ${display(current.aliases[name][field], field)} → ${display(draft.aliases[name][field], field)}`)
    if (changes.length) aliases.push(`${name} — ${changes.join('; ')}`)
  }
  const beforeOrder = Object.keys(current.aliases), afterOrder = Object.keys(draft.aliases)
  const orderText = (names) => `${names.slice(0, 8).join(', ')}${names.length > 8 ? ` (+${names.length - 8} more)` : ''}`
  if (beforeOrder.length === afterOrder.length && beforeOrder.length
      && beforeOrder.every((name) => has(draft.aliases, name))
      && beforeOrder.some((name, index) => afterOrder[index] !== name)) {
    aliases.push(`Alias order — ${orderText(beforeOrder)} → ${orderText(afterOrder)}`)
  }
  const roles = []
  for (const role of ROLES) {
    const before = current.roles[role] ?? [], after = draft.roles[role] ?? []
    if (before.join('\0') !== after.join('\0')) roles.push({ role, before, after })
  }
  return { controls, aliases, roles }
}

function RoleChainChanges({ roles }) {
  const chain = (aliases) => aliases.length ? aliases.join(' → ') : 'Not routed'
  return jsx('div', { style: { overflowX: 'auto' }, children: jsxs('table', {
    'aria-label': 'Role chain changes', style: S.table, children: [
      jsx('thead', { children: jsx('tr', { children: ['Role', 'Saved chain', 'Proposed chain']
        .map((label) => jsx('th', { scope: 'col', style: S.th, children: label }, label)) }) }),
      jsx('tbody', { children: roles.map(({ role, before, after }) => jsxs('tr', { children: [
        jsx('th', { scope: 'row', style: { ...S.td, textAlign: 'left', fontWeight: 600 }, children: role }),
        jsx('td', { style: S.td, children: chain(before) }),
        jsx('td', { style: S.td, children: chain(after) }),
      ] }, role)) }),
    ],
  }) })
}

function PolicyChangeSummary({ summary, title = 'Unsaved policy changes' }) {
  if (!summary || !(summary.controls.length || summary.aliases.length || summary.roles.length)) return null
  return jsx(Section, { title, note: 'Review changes before saving. This does not apply them or test a route.',
    children: jsxs('div', { children: [
      summary.controls.length || summary.aliases.length ? jsxs('ul', { style: { margin: 0, paddingInlineStart: '20px' }, children: [
        ...summary.controls.map((text) => jsx('li', { children: text }, `control:${text}`)),
        ...summary.aliases.map((text) => jsx('li', { children: text }, `alias:${text}`)),
      ] }) : null,
      summary.roles.length ? jsx(RoleChainChanges, { roles: summary.roles }) : null,
    ] })
  })
}

function migrationAllowed(state) {
  return Boolean(state.overview && !state.aliasEditor && !state.saving && !state.refreshing
    && !state.savedUnverified && !state.policyReadFailed && !isStale(state))
}

const MIGRATION_DIAGNOSTICS = Object.freeze({
  legacy_fields: 'Legacy settings were omitted or shadowed.',
  limits: 'Policy limits were clamped or replaced with defaults.',
  aliases: 'Aliases were changed or omitted.',
  roles: 'Role mappings or chains were changed or omitted.',
  admission_conflict: 'Review conflicting aliases before saving this draft.',
})

function parseMigrationReview(text) {
  let raw
  try { raw = JSON.parse(text) } catch { return null }
  if (!isObj(raw)) return null
  const report = raw.schema === 'orchestra.migration-report.v1'
  const draft = report ? raw.policy : raw
  const policy = draft?.enabled === false ? coercePolicy(draft) : null
  if (!policy) return null
  if (!report) return { policy, diagnostics: null }
  const { diagnostics } = raw
  if (Object.keys(raw).length !== 3 || !Array.isArray(diagnostics)
      || diagnostics.length > Object.keys(MIGRATION_DIAGNOSTICS).length
      || !diagnostics.every((code) => typeof code === 'string' && has(MIGRATION_DIAGNOSTICS, code))
      || new Set(diagnostics).size !== diagnostics.length) return null
  return { policy, diagnostics }
}

function MigrationReview({ state, dispatch }) {
  const { text, error, policy, revision, diagnostics } = state.migration
  const allowed = migrationAllowed(state)
  const current = allowed && policy && revision === state.overview.revision
  return jsx(Section, { title: 'Review a legacy migration',
    note: 'Paste only the offline converter’s disabled JSON output, not your legacy config. This does not save policy.',
    children: jsxs('details', { children: [
      jsx('summary', { children: 'Open migration review' }),
      jsx('p', { style: S.muted, children: 'A converter report adds diagnostic categories. For details, read the converter warnings separately. Do not paste them here.' }),
      jsx('textarea', { 'aria-label': 'Disabled migration JSON', spellCheck: false, value: text, maxLength: 65_536,
        readOnly: !allowed, style: S.textarea, onChange: (event) => dispatch({ type: 'migration/text', text: event.target.value }) }),
      jsxs('div', { style: S.row, children: [
        jsx('button', { type: 'button', style: S.btn(false), disabled: !allowed || !text,
          onClick: () => dispatch({ type: 'migration/review' }), children: 'Review migration' }),
        jsx('button', { type: 'button', style: S.btn(false), disabled: !text && !error,
          onClick: () => dispatch({ type: 'migration/cancel' }), children: 'Clear migration review' }),
      ] }),
      error ? jsx(Banner, { tone: 'bad', children: error }) : null,
      policy && !current ? jsx('p', { style: S.muted, children: 'Review again against the current policy before loading the draft.' }) : null,
      current ? jsxs('div', { children: [
        jsx('p', { style: S.muted, children: `Compared with saved revision ${revision}. The legacy routing field remains disabled in the proposed policy.` }),
        diagnostics?.length ? jsx('ul', { 'aria-label': 'Migration diagnostics', children:
          diagnostics.map((code) => jsx('li', { children: MIGRATION_DIAGNOSTICS[code] }, code)) }) : null,
        jsx(PolicyChangeSummary, { title: 'Changes from the saved policy', summary: policyChangeSummary(state.overview.policy, policy) }),
        jsx('ul', { children: Object.entries(policy.aliases).map(([name, alias]) => jsx('li', {
          children: `${name}: ${alias.provider} · ${alias.model} · ${aliasStatus(alias)}`,
        }, name)) }),
        jsx('button', { type: 'button', style: S.btn(false), onClick: () => dispatch({ type: 'migration/use' }),
          children: hasDraftEdits(state) ? 'Replace unsaved draft' : 'Use as draft' }),
      ] }) : null,
    ] }),
  })
}

export function settingsStatus(state) {
  if (state.saving) return 'Saving…'
  if (state.pendingSave?.conflict) return 'Saving locked (readback mismatch)'
  if (state.savedUnverified) return 'Verification required — refresh'
  if (state.policyReadFailed) return 'Saving paused (policy unavailable)'
  if (state.jsonError) return 'Fix JSON errors'
  if (numberProblem(state)) return 'Fix invalid numbers'
  if (isStale(state)) return 'Saving locked (stale)'
  if (state.aliasEditor) return 'Apply or cancel the alias edit'
  return state.dirty ? 'Unsaved changes' : 'Matches server'
}

function statusTone(state) {
  if (state === 'ready' || state === 'review') return 'ok'
  if (state === 'blocked') return 'bad'
  if (state === 'verifying') return 'warn'
  return 'neutral'
}

function when(at) {
  if (!Number.isFinite(at)) return ''
  const date = new Date(at * 1000)
  return Number.isNaN(date.getTime()) ? '' : date.toLocaleString()
}

function aliasTone(alias) {
  if (!alias) return 'neutral'
  if (!alias.enabled || alias.availability !== 'configured') return 'warn'
  return 'ok'
}

function aliasStatus(alias) {
  if (!alias) return 'not configured'
  if (!alias.enabled) return 'disabled'
  return alias.availability === 'manual' ? 'held' : alias.availability
}

function Metric({ label, value }) {
  return jsxs('div', { style: S.metric, children: [
    jsx('div', { style: S.metricLabel, children: label }),
    jsx('div', { style: S.metricValue, children: value }),
  ] })
}

function Badge({ tone = 'neutral', children }) {
  return jsx('span', { style: S.pill(tone), children })
}

function Section({ title, children, note }) {
  return jsxs('section', { style: S.card, children: [
    jsx('h2', { style: S.cardTitle, children: title }),
    note ? jsx('p', { style: S.muted, children: note }) : null,
    children,
  ] })
}

function Chain({ role, chain, policy }) {
  return jsxs('div', { style: { ...S.row, ...S.spacer }, children: [
    jsx('span', { style: { minWidth: '84px', fontWeight: 600 }, children: role }),
    jsx('div', { style: S.row, children: chain.length ? chain.map((name) => jsxs('span', { style: { ...S.chip, ...S.row }, children: [
      jsx('span', { children: name }),
      jsx('span', { style: { color: aliasTone(policy.aliases[name]) === 'ok' ? T.ok : T.warn }, children: aliasStatus(policy.aliases[name]) }),
    ] }, name)) : jsx('span', { style: S.muted, children: 'No route configured' }) }),
  ] })
}

function checkLabel(id) {
  return `${id[0].toUpperCase()}${id.slice(1).replaceAll('_', ' ')}`
}

function CheckResults({ checks }) {
  return jsx('ul', { style: { paddingInlineStart: '16px', margin: '4px 0' }, children: checks.map(({ id, outcome, actor }) =>
      jsxs('li', { children: [
        jsx('span', { children: `${checkLabel(id)}: ` }),
        jsx('span', { style: S.muted, children: actor ? `${OUTCOMES[outcome]} · ${CHECK_ACTORS[actor]}` : OUTCOMES[outcome] }),
      ] }, id)) })
}

function WorkflowChecks({ run }) {
  if (!run.checks) return jsx('span', { style: S.muted, children: 'Evidence unavailable' })
  return jsxs('details', { children: [
    jsx('summary', { style: { cursor: 'pointer' }, children: `${run.passed}/${run.total} passed` }),
    jsx('p', { style: S.muted, children: `Workflow evidence: policy r${run.revision}` }),
    jsx(CheckResults, { checks: run.checks }),
  ] })
}

function failedOrBlocked({ outcome }) { return outcome === 'fail' || outcome === 'blocked' }

function reviewStatus({ state, checks, policy_stale, revision, allowed_actions, judge_verdict }) {
  if (state === 'complete') return `Session reported completion under policy r${revision}. This is not approval${policy_stale ? ' and the policy has changed' : ''}.`
  if (policy_stale) return 'Policy changed; this run cannot advance.'
  if (state === 'ready') return `Approved under policy r${revision}.`
  if (state === 'review') return allowed_actions?.includes('run_workflow_judge') && !allowed_actions.includes('approve')
    ? 'A passing Orchestra Workflow Judge verdict is required before approval.' : 'Ready for operator approval.'
  if (state === 'blocked') {
    if (judge_verdict?.decision === 'stop') return `${judge_verdict.judge ? 'The Workflow Judge' : 'The recorded verdict'} stopped this run. It cannot resume.`
    if (judge_verdict?.decision === 'rework') return 'The recorded verdict requires a revised artifact. Continue in the owning Hermes session.'
    return 'Run is blocked. Resolve the blocker in the owning Hermes session.'
  }
  if (state === 'planned' || state === 'building') return 'Submit the artifact for verification before requesting review.'
  if (checks.some(failedOrBlocked)) return 'A failed or blocked check prevents workflow completion.'
  if (checks.every(({ outcome }) => outcome === 'pass')) return 'All required checks passed.'
  return 'Unverified checks stay unverified when the owning session reports completion.'
}

function focusRunDetail(node) {
  node?.focus()
}

function RecordCheckForm({ run, recordCheck, busy, preselectCheck }) {
  const submit = (event) => {
    event.preventDefault()
    const fields = event.currentTarget.elements
    void recordCheck(run, fields.namedItem('check').value, fields.namedItem('outcome').value)
  }
  const select = (name, label, options, initial = '') => jsxs('label', { style: S.row, children: [
    label,
    jsxs('select', { name, 'aria-label': label, style: { ...S.input, width: 'auto' }, defaultValue: initial, required: true, disabled: busy, children: [
      jsx('option', { value: '', disabled: true, style: S.option, children: 'Choose…' }),
      options.map(([value, text]) => jsx('option', { value, style: S.option, children: text }, value)),
    ] }),
  ] })
  return jsxs('form', { 'aria-label': 'Record workflow check', onSubmit: submit, style: { display: 'grid', gap: '8px' }, children: [
    jsx('p', { style: S.muted, children: 'Record your assessment for this exact artifact. Orchestra does not run the check.' }),
    jsxs('div', { style: S.row, children: [
      select('check', 'Required check', run.checks.map(({ id }) => [id, checkLabel(id)]), preselectCheck),
      select('outcome', 'Outcome', Object.entries(OUTCOMES)),
      jsx('button', { type: 'submit', style: S.btn(true), disabled: busy, children: busy ? 'Recording…' : 'Record check' }),
    ] }),
  ] })
}

function JudgeVerdictForm({ run, save, busy }) {
  return jsxs('form', { 'aria-label': 'Record judge verdict', style: { ...S.card, margin: '10px 0' },
    onSubmit: (event) => {
      event.preventDefault()
      const fields = event.currentTarget.elements
      if (!busy && fields.namedItem('confirmed').checked) {
        return save(run, fields.namedItem('decision').value, fields.namedItem('report_digest').value)
      }
    }, children: [
      jsx('h3', { style: S.cardTitle, children: 'Judge verdict (separate from approval)' }),
      jsx('p', { style: S.muted, children: `Record an independent report for the artifact shown at version ${run.version}. Orchestra stores the report digest; it does not run the judge or authenticate the report.` }),
      jsxs('label', { style: S.row, children: ['Judge decision', jsx('select', { name: 'decision', required: true, disabled: busy,
        style: { ...S.input, width: 'auto' }, defaultValue: '', children: [jsx('option', { value: '', disabled: true, children: 'Choose…' }, ''),
          ...Object.entries(JUDGE_LABELS).map(([key, label]) => jsx('option', { value: key, style: S.option, children: label }, key))] })] }),
      jsxs('label', { style: S.row, children: ['Judge report SHA-256', jsx('input', { name: 'report_digest', required: true, disabled: busy,
        style: { ...S.input, width: 'min(380px, 100%)' }, spellCheck: false, autoComplete: 'off', pattern: '[0-9a-f]{64}' })] }),
      jsxs('label', { style: S.row, children: [jsx('input', { name: 'confirmed', type: 'checkbox', required: true, disabled: busy }),
        'I checked that the report refers to this exact artifact, policy, and run version.'] }),
      jsx('p', { style: S.muted, children: 'Rework requires a replacement artifact and fresh checks. Stop closes this run to further work; you can archive it.' }),
      jsx('div', { children: jsx('button', { type: 'submit', style: S.btn(false), disabled: busy, children: 'Record judge verdict' }) }),
    ] })
}

const MAX_JUDGE_ARTIFACT_BYTES = 24_000

async function readJudgeArtifact(field) {
  try {
    const file = field.files[0]
    if (!file || file.size < 1 || file.size > MAX_JUDGE_ARTIFACT_BYTES) throw new Error('Invalid artifact size')
    const bytes = await file.arrayBuffer()
    if (bytes.byteLength < 1 || bytes.byteLength > MAX_JUDGE_ARTIFACT_BYTES) throw new Error('Invalid artifact size')
    const text = new TextDecoder('utf-8', { fatal: true, ignoreBOM: true }).decode(bytes)
    if (text.includes('\0')) throw new Error('Invalid artifact text')
    return text
  } catch {
    field.setCustomValidity('Choose a nonempty UTF-8 artifact of at most 24,000 bytes.')
    field.reportValidity()
    return null
  }
}

function WorkflowJudgeForm({ run, save, busy }) {
  return jsxs('form', { 'aria-label': 'Run Orchestra Workflow Judge', style: { ...S.card, margin: '10px 0' },
    onSubmit: async (event) => {
      event.preventDefault()
      const fields = event.currentTarget.elements
      if (busy || !fields.namedItem('confirmed').checked) return
      const text = await readJudgeArtifact(fields.namedItem('artifact_file'))
      if (text !== null) return save(run, text)
    }, children: [
      jsx('h3', { style: S.cardTitle, children: 'Orchestra Workflow Judge' }),
      jsxs('label', { style: { display: 'grid', gap: '4px' }, children: ['Exact UTF-8 artifact (up to 24,000 bytes)', jsx('input', {
        name: 'artifact_file', type: 'file', required: true, disabled: busy,
        onChange: (event) => event.currentTarget.setCustomValidity(''), style: { ...S.input, width: '100%' },
      })] }),
      jsxs('label', { style: S.row, children: [jsx('input', { name: 'confirmed', type: 'checkbox', required: true, disabled: busy }),
        'I authorize sending this artifact and check outcomes to the configured judge or its fallback.'] }),
      jsx('p', { style: S.muted, children: 'Keep secrets out of the artifact. A passing verdict does not approve the run.' }),
      jsx('button', { type: 'submit', style: S.btn(false), disabled: busy, children: busy ? 'Reviewing…' : 'Run Workflow Judge' }),
    ] })
}

function ReportedReceipts({ records, coverage }) {
  const needsReview = records.filter((row) => row.reported_verdict !== 'pass' || row.checkout_status !== 'matches').length
  const summary = needsReview === 0 ? 'No issues flagged in this preview' : records.length === 1
    ? '1 receipt needs review' : `${needsReview} of ${records.length} receipts need review`
  return jsxs('div', { style: { marginTop: '8px' }, children: [
    jsx('p', { role: 'status', style: needsReview ? S.change : S.muted, children: summary }),
    jsx('div', { style: { overflowX: 'auto' }, children: jsxs('table', { 'aria-label': 'Reported check receipts', style: S.table, children: [
      jsx('thead', { children: jsx('tr', { children: ['Receipt', 'Reported outcome', 'Checkout comparison']
        .map((label) => jsx('th', { scope: 'col', style: S.th, children: label }, label)) }) }),
      jsx('tbody', { children: records.map((row, index) => jsxs('tr', { children: [
        jsx('th', { scope: 'row', style: { ...S.td, textAlign: 'left', fontWeight: 600 }, children: `${index + 1} · ${RECEIPT_KINDS[row.kind]}` }),
        jsx('td', { style: S.td, children: OUTCOMES[row.reported_verdict] }),
        jsx('td', { style: S.td, children: RECEIPT_COMPARISONS[row.checkout_status] }),
      ] }, index)) }),
    ] }) }),
    coverage ? jsxs('div', { style: { marginTop: '10px' }, children: [
      jsx('h3', { style: S.cardTitle, children: 'Behavior coverage' }),
      jsx('p', { style: S.muted, children: 'Declared behavior-to-proof mapping. Not exercised means no check attests to that behavior.' }),
      jsx('div', { style: { overflowX: 'auto' }, children: jsxs('table', { 'aria-label': 'Behavior coverage', style: S.table, children: [
        jsx('thead', { children: jsx('tr', { children: ['Behavior', 'Surface', 'Expected', 'Observed']
          .map((label) => jsx('th', { scope: 'col', style: S.th, children: label }, label)) }) }),
        jsx('tbody', { children: coverage.map((row) => jsxs('tr', { children: [
          jsx('th', { scope: 'row', style: { ...S.td, textAlign: 'left', fontWeight: 600 }, children: row.behavior }),
          jsx('td', { style: S.td, children: COVERAGE_SURFACES[row.surface] }),
          jsx('td', { style: S.td, children: row.expected }),
          jsx('td', { style: S.td, children: row.observed === 'not_exercised'
            ? 'Not exercised' : `${OUTCOMES[row.observed]}${row.check === null ? '' : ` · check ${row.check}`}` }),
        ] }, row.id)) }),
      ] }) }),
    ] }) : null,
  ] })
}

function CheckReceiptPreview({ run, preview, onPreview }) {
  return jsxs('details', { children: [
    jsx('summary', { children: 'Review local check receipts' }),
    jsx('p', { style: S.muted, children: 'Preview a local evidence report beside this run. Orchestra does not verify that the report matches this artifact, record a check, or approve the run.' }),
    jsxs('div', { style: S.row, children: [
      jsx('span', { children: 'Choose a JSON report (up to 16 KiB) or paste it:' }),
      jsx('button', { type: 'button', style: S.btn(false), children: 'Choose JSON report',
        onClick: (event) => event.currentTarget.nextElementSibling?.click() }),
      jsx('input', { type: 'file', hidden: true, accept: '.json,application/json', 'aria-label': 'Evidence preview file',
        onChange: (event) => {
          const input = event.currentTarget
          const file = input.files?.[0]
          input.value = ''
          if (file) return onPreview(run, file)
        } }),
    ] }),
    jsxs('form', { 'aria-label': 'Preview check receipts', style: { display: 'grid', gap: '8px' }, onSubmit: (event) => {
      event.preventDefault()
      const field = event.currentTarget.elements.namedItem('receiptPreview')
      onPreview(run, field.value)
      field.value = ''
    }, children: [
      jsx('textarea', { name: 'receiptPreview', 'aria-label': 'Evidence preview JSON', spellCheck: false, required: true,
        style: { ...S.textarea, minHeight: '76px' } }),
      jsxs('div', { style: S.row, children: [
        jsx('button', { type: 'submit', style: S.btn(false), children: 'Preview receipts' }),
        preview ? jsx('button', { type: 'button', style: S.btn(false), onClick: () => onPreview(run, null), children: 'Clear preview' }) : null,
      ] }),
    ] }),
    preview?.error ? jsx('p', { role: 'alert', style: S.error, children: preview.error }) : null,
    preview?.ok ? jsx(ReportedReceipts, { records: preview.records, coverage: preview.coverage }) : null,
  ] })
}

function RunConfirmation({ run, detail, actions, action }) {
  const archiving = action === 'archive'
  const label = archiving ? 'archive' : 'approval'
  if (detail.writing) return jsx('p', { role: 'status', children: `Confirming ${label}…` })
  if (detail.confirmAction !== action) return jsx('button', { type: 'button', style: S.btn(true),
    onClick: () => actions.setConfirmation(run, action), children: archiving ? 'Archive run…' : 'Approve run…' })
  const question = archiving
    ? `Archive version ${run.version}? This removes the run and its live evidence from Orchestra. A limited audit event remains.`
    : `Approve the artifact shown above at version ${run.version} under policy r${run.revision}? This marks the run ready; it does not run checks or publish the artifact.`
  return jsxs('div', { role: 'group', 'aria-label': `Confirm workflow ${label}`, children: [
    jsx('p', { children: question }),
    jsxs('div', { style: S.row, children: [
      jsx('button', { type: 'button', style: S.btn(false), ref: focusRunDetail,
        onClick: () => actions.setConfirmation(run, null), children: `Cancel ${label}` }),
      jsx('button', { type: 'button', style: S.btn(true), onClick: () => void actions[action](run), children: `Confirm ${label}` }),
    ] }),
  ] })
}

function ArchiveReceipt({ receipt, codeStyle }) {
  const { id, version, artifact, revision, state, policy_stale } = receipt
  const record = { schema: 'orchestra.archive-receipt.v1', id, version, artifact, revision, state, policy_stale }
  return jsxs('div', { role: 'status', children: [
    jsx('h3', { style: S.cardTitle, children: 'Archive receipt' }),
    jsx('p', { children: `Archived version ${version} · Policy r${revision} · Previous state: ${state}${policy_stale ? ' · Stale policy' : ''}` }),
    jsxs('p', { children: ['Artifact: ', jsx('code', { style: codeStyle, children: artifact })] }),
    jsxs('div', { style: S.row, children: [
      jsx('a', { href: `data:application/json;charset=utf-8,${encodeURIComponent(JSON.stringify(record) + '\n')}`,
        download: `orchestra-archive-${id}-v${version}.json`, style: { ...S.btn(false), textDecoration: 'none' },
        children: 'Download archive receipt JSON' }),
      jsx('span', { style: S.muted, children: 'Save this receipt before closing it. Timeline retains only limited audit metadata.' }),
    ] }),
  ] })
}

function WorkflowHistory({ history, codeStyle }) {
  const entries = history?.entries ?? []
  return jsxs('details', { children: [
    jsx('summary', { children: `Run history${entries.length ? ` (${entries.length} recent)` : ''}` }),
    !history ? jsx('p', { style: S.muted, children: 'Run history is unavailable.' }) : null,
    history?.partial ? jsx('p', { style: S.muted, children: 'Earlier history is not available in the recent audit window.' }) : null,
    entries.length ? jsx('ol', { 'aria-label': 'Recorded workflow steps, latest first', children: entries.map((event) => jsxs('li', { children: [
      jsx('strong', { children: WORKFLOW_ACTIONS[event.action] }),
      jsx('span', { style: S.muted, children: ` · ${event.state}${event.version === null ? '' : ` · v${event.version}`} · ${when(event.at) || 'Time unavailable'}` }),
      event.artifact ? jsxs('div', { children: ['Artifact: ', jsx('code', { style: codeStyle, children: event.artifact })] }) : null,
    ] }, event.id)) }) : null,
  ] })
}

function WorkflowComparison({ previous, run, history, codeStyle }) {
  if (!previous || previous.id !== run.id || previous.workflow !== run.workflow
      || previous.revision !== run.revision || previous.version >= run.version) return null
  const artifactChanged = previous.artifact !== run.artifact
  const revised = artifactChanged || history?.entries.some((event) =>
    event.artifact !== null && event.version > previous.version)
  const oldChecks = new Map(previous.checks.map((cell) => [cell.id, cell]))
  const changes = run.checks.flatMap((current) => {
    const before = oldChecks.get(current.id)
    if (!before || (before.outcome === current.outcome && before.actor === current.actor)) return []
    const label = ({ outcome, actor }) => `${OUTCOMES[outcome]}${actor ? ` (${CHECK_ACTORS[actor]})` : ''}`
    const reset = revised && before.outcome !== 'not_verified' && current.outcome === 'not_verified'
    return [jsx('li', { children: `${checkLabel(current.id)}: ${label(before)} → ${label(current)}${reset ? ' · Reset' : ''}` }, current.id)]
  })
  const note = artifactChanged ? ' The artifact changed.' : revised ? ' An artifact replacement was recorded between these reads.' : ''
  return jsxs('section', { 'aria-label': 'Workflow changes since last read', children: [
    jsx('h3', { style: S.cardTitle, children: 'Changes since last read' }),
    jsx('p', { role: 'status', children: `Run version ${previous.version} → ${run.version}.${note}` }),
    artifactChanged ? jsxs('p', { children: ['Previous artifact: ', jsx('code', { style: codeStyle, children: previous.artifact })] }) : null,
    changes.length ? jsx('ul', { children: changes })
      : jsx('p', { style: S.muted, children: 'No check result differences between these reads.' }),
  ] })
}

function workflowHandoffNextAction(run) {
  const ownerActions = { planned: 'start', building: 'submit', blocked: 'resume' }
  const owner = (action) => ({ action, role: 'workflow_owner' })
  const operator = (action) => ({ action, role: 'operator' })
  if (run.state === 'complete') return null
  if (run.policy_stale) return owner('create')
  if (run.state === 'ready') return null
  if (run.version === Number.MAX_SAFE_INTEGER) return owner('create')
  if (run.judge_verdict?.decision === 'rework') return owner('revise')
  if (run.judge_verdict?.decision === 'stop') return operator('archive')
  if (has(ownerActions, run.state)) return owner(ownerActions[run.state])
  if (run.state === 'review' && run.allowed_actions.includes('approve')) return operator('approve')
  if (run.state === 'review' && run.allowed_actions.includes('run_workflow_judge')) return operator('run_workflow_judge')
  if (run.state === 'verifying') {
    const blocked = run.checks.find(failedOrBlocked)
    if (!blocked) return owner('continue_in_session')
    if (run.allowed_actions.includes('record_check')) return { ...operator('record_check'), check: blocked.id }
  }
  return operator('reload')
}

const NEXT_ACTIONS = Object.freeze({
  create: 'Create a new run', start: 'Start the run', submit: 'Submit the artifact for verification',
  resume: 'Resume the blocked run', continue_in_session: 'Continue in the owning Hermes session', record_check: 'Record a required check',
  approve: 'Approve the run', reload: 'Reload the run',
  run_workflow_judge: 'Run the Orchestra Workflow Judge',
  revise: 'Replace the artifact and rerun checks', archive: 'Archive the stopped run',
})

// Phrase the existing handoff next_action for display. It never offers an
// operator write without the owner-granted connection flag.
export function workflowNextActionSummary(run, next, operatorWrites) {
  if (!isObj(run) || !isObj(next) || !has(NEXT_ACTIONS, next.action)) return null
  if (['reload', 'continue_in_session'].includes(next.action)) return `Next action from the handoff: ${NEXT_ACTIONS[next.action]}.`
  const check = next.action === 'record_check' && typeof next.check === 'string' ? ` (${checkLabel(next.check)})` : ''
  const reason = next.action === 'create' && run.policy_stale ? ' because the policy changed' : ''
  if (next.role === 'operator' && operatorWrites !== true) {
    return `Next action from the handoff: ${NEXT_ACTIONS[next.action]}${check}${reason} — operator action; requires a Desktop connection with owner access.`
  }
  return `Next action from the handoff: ${NEXT_ACTIONS[next.action]}${check}${reason} — ${next.role === 'operator' ? 'operator' : 'workflow owner'}.`
}

function WorkflowHandoff({ run }) {
  const record = {
    schema: 'orchestra.workflow-handoff.v1', run_id: run.id, workflow: run.workflow, state: run.state,
    run_version: run.version, policy_revision: run.revision, policy_stale: run.policy_stale, artifact: run.artifact,
    checks: run.checks, operator_approved: run.approval, next_action: workflowHandoffNextAction(run),
    ...(run.judge_verdict ? { judge_verdict: run.judge_verdict } : {}),
  }
  const json = JSON.stringify(record) + '\n'
  return jsx('a', {
    href: `data:application/json;charset=utf-8,${encodeURIComponent(json)}`,
    download: `orchestra-workflow-${run.id}-v${run.version}.json`, style: { ...S.btn(false), textDecoration: 'none' },
    children: 'Download handoff JSON',
  })
}

export function WorkflowRunDetail({ detail, close, reload, policyRevision, knownRunVersion, recordCheck, operatorActions, openRunTimeline }) {
  const { id, receipt, result } = detail
  const run = result?.ok ? result.run : null
  const outdated = run && !run.policy_stale && policyRevision > run.revision
  const newerRun = run && knownRunVersion > run.version
  const canAdvance = run && !outdated && !newerRun && !run.policy_stale && !detail.unconfirmed
  const operatorWrites = result?.operatorWrites === true
  const handoffCurrent = run && !outdated && !newerRun && !detail.writing && !detail.unconfirmed
  const nextAction = handoffCurrent ? workflowHandoffNextAction(run) : null
  const nextActionLine = workflowNextActionSummary(run, nextAction, operatorWrites)
  const preselectCheck = operatorWrites && nextAction?.action === 'record_check' && nextAction.role === 'operator'
    && run.checks.some(({ id }) => id === nextAction.check) ? nextAction.check : ''
  const actions = run?.allowed_actions.map((action) => OPERATOR_ACTION_LABELS[action]).join(', ')
  const codeStyle = { ...S.mono, overflowWrap: 'anywhere', userSelect: 'text' }
  return jsxs('section', { id: 'orchestra-workflow-details', 'aria-labelledby': 'orchestra-workflow-title',
    tabIndex: -1, ref: focusRunDetail, style: S.card, children: [
      jsxs('div', { style: { ...S.row, ...S.spacer }, children: [
        jsx('h2', { id: 'orchestra-workflow-title', style: S.cardTitle, children: 'Workflow run details' }),
        jsxs('div', { style: S.row, children: [
          handoffCurrent ? jsx(WorkflowHandoff, { run }) : null,
          openRunTimeline ? jsx('button', { type: 'button', style: S.btn(false),
            onClick: () => openRunTimeline(id), children: 'View run in Timeline' }) : null,
          jsx('button', { type: 'button', style: S.btn(false), onClick: () => reload(id), disabled: !result || detail.writing, children: 'Reload run' }),
          jsx('button', { type: 'button', style: S.btn(false), onClick: close, disabled: detail.writing, children: 'Close run details' }),
        ] }),
      ] }),
      jsxs('p', { style: S.muted, children: ['Run ID: ', jsx('code', { style: codeStyle, children: id })] }),
      receipt ? jsx(ArchiveReceipt, { receipt, codeStyle }) : null,
      !result && !receipt ? jsx('p', { role: 'status', style: S.muted, children: 'Loading workflow run…' }) : null,
      result && !result.ok ? jsx('p', { role: 'alert', style: S.error, children: result.error }) : null,
      run ? jsxs('div', { children: [
        jsxs('div', { style: S.row, children: [
          jsx('strong', { children: run.workflow }),
          jsx(Badge, { tone: run.policy_stale || outdated ? 'warn' : statusTone(run.state), children: run.state }),
          jsx('span', { style: S.muted, children: `Version ${run.version} · Policy r${run.revision}` }),
        ] }),
        jsxs('p', { children: ['Artifact: ', jsx('code', { style: codeStyle, children: run.artifact })] }),
        jsx('p', { children: outdated ? 'A newer policy was loaded. Reload this run to check available actions.' : reviewStatus(run) }),
        nextActionLine ? jsx('p', { role: 'status', style: S.change, children: nextActionLine }) : null,
        newerRun ? jsx('p', { role: 'status', style: S.muted,
          children: 'A newer run version was found. Reload to see current actions and download a handoff.' }) : null,
        run.approval && (run.policy_stale || outdated) ? jsx('p', { style: S.muted, children: `Previously approved under policy r${run.revision}.` }) : null,
        jsx('h3', { style: S.cardTitle, children: `Required checks · ${run.passed}/${run.total} passed` }),
        jsx(CheckResults, { checks: run.checks }),
        run.judge_verdict ? jsxs('section', { style: S.card, 'aria-label': 'Recorded judge verdict', children: [
          jsx('strong', { children: `Judge verdict: ${JUDGE_LABELS[run.judge_verdict.decision]}` }),
          jsxs('p', { style: S.muted, children: [run.judge_verdict.judge
            ? `Orchestra Workflow Judge · ${run.judge_verdict.judge.alias ?? 'Main model'} (${run.judge_verdict.judge.source}) · ${run.judge_verdict.judge.provider} / ${run.judge_verdict.judge.model}`
              + ` · Run v${run.judge_verdict.reviewed_version}; not an approval. Report SHA-256: `
            : `Operator-recorded for run v${run.judge_verdict.reviewed_version}; not an approval. Report SHA-256: `,
            jsx('code', { style: codeStyle, children: run.judge_verdict.report_digest })] }),
        ] }) : null,
        canAdvance && !detail.writing && run.state === 'verifying' && operatorActions?.previewReceipts
          ? jsx(CheckReceiptPreview, { run, preview: detail.receiptPreview, onPreview: operatorActions.previewReceipts },
            `${run.id}:${run.version}:${run.revision}:${run.artifact}`) : null,
        jsx(WorkflowComparison, { previous: detail.previous, run, history: result.history, codeStyle }),
        jsx(WorkflowHistory, { history: result.history, codeStyle }),
        outdated || newerRun ? null : jsx('p', { style: S.muted, children: actions ? `Available operator actions: ${actions}.` : 'No operator actions are available.' }),
        detail.notice ? jsx('p', { role: detail.unconfirmed ? 'alert' : 'status', style: detail.unconfirmed ? S.error : S.muted,
          children: detail.notice }) : null,
        recordCheck && canAdvance && run.allowed_actions.includes('record_check')
          ? result.operatorWrites
            ? jsx(RecordCheckForm, { run, recordCheck, busy: detail.writing, preselectCheck }, run.version)
            : jsx('p', { style: S.muted, children: 'Recording checks requires a Desktop connection with owner access.' })
          : null,
        operatorActions?.runJudge && canAdvance && !run.judge_verdict && run.allowed_actions.includes('run_workflow_judge')
          ? operatorWrites ? jsx(WorkflowJudgeForm, { run, save: operatorActions.runJudge, busy: detail.writing }, run.version)
            : jsx('p', { style: S.muted, children: 'Use the owning Hermes session to request review. The separate Desktop form requires native owner access.' }) : null,
        operatorActions?.recordJudge && canAdvance && !run.judge_verdict && run.allowed_actions.includes('record_judge_verdict')
          ? operatorWrites ? jsx(JudgeVerdictForm, { run, save: operatorActions.recordJudge, busy: detail.writing }, run.version)
            : jsx('p', { style: S.muted, children: 'Recording a judge verdict requires a Desktop connection with owner access.' }) : null,
        operatorActions && canAdvance && run.state === 'review' && run.passed === run.total && run.allowed_actions.includes('approve')
          ? result.operatorWrites
            ? jsx(RunConfirmation, { run, detail, actions: operatorActions, action: 'approve' })
            : jsx('p', { style: S.muted, children: 'Approving runs requires a Desktop connection with owner access.' })
          : null,
        operatorActions && !outdated && !newerRun && !detail.unconfirmed && run.allowed_actions.includes('archive')
          ? result.operatorWrites
            ? jsx(RunConfirmation, { run, detail, actions: operatorActions, action: 'archive' })
            : jsx('p', { style: S.muted, children: 'Archiving runs requires a Desktop connection with owner access.' })
          : null,
      ] }) : null,
    ] })
}

function WorkflowQueue({ queue, edit, search, openRun, workflowDetail, runDetail }) {
  const { filters, cursor, pending, page, error } = queue
  const flaggedCount = page?.runs.filter((run) => run.needs_operator.length).length || 0
  const invalidId = filters.run_id !== '' && !exactQueueRunId(filters.run_id)
  const select = (field, label, any, options) => jsxs('label', { style: S.row, children: [
    label, jsx('select', { 'aria-label': label, style: { ...S.input, width: 'auto' }, value: filters[field],
      onChange: (event) => edit(field, event.target.value),
      children: [jsx('option', { value: '', children: any }, ''), ...options.map((value) => jsx('option', { value, children: value }, value))],
    }),
  ] })
  return jsx(Section, { title: 'Workflow queue',
    note: 'Search persisted runs, sorted by run ID (descending), not activity time. Open a run for its current details.',
    children: jsxs('div', { style: { display: 'grid', gap: '8px' }, children: [
      jsxs('form', { 'aria-label': 'Search workflow queue', style: S.row, onSubmit: (event) => {
        event.preventDefault()
        return search()
      }, children: [
        select('state', 'Queue state', 'Any state', WORKFLOW_STATES),
        select('workflow', 'Queue workflow', 'Any workflow', Object.keys(WORKFLOW_CHECKS)),
        jsxs('label', { style: S.row, children: ['Queue needs', jsx('select', {
          'aria-label': 'Queue needs', style: { ...S.input, width: 'auto' }, value: filters.needs || '',
          onChange: (event) => edit('needs', event.target.value),
          children: [jsx('option', { value: '', children: 'Any need' }, ''),
            ...Object.entries(QUEUE_NEEDS).map(([value, label]) => jsx('option', { value, children: label }, value))],
        })] }),
        jsxs('label', { style: S.row, children: ['Run ID', jsx('input', {
          'aria-label': 'Queue run ID', 'aria-invalid': invalidId || undefined, 'aria-describedby': invalidId ? 'orchestra-queue-id-error' : undefined,
          value: filters.run_id, maxLength: QUEUE_ID_INPUT_LIMIT, placeholder: 'Full run ID (optional)', spellCheck: false, autoComplete: 'off',
          style: { ...S.input, width: 'min(31ch, 100%)', fontFamily: 'monospace' },
          onChange: (event) => edit('run_id', event.target.value.slice(0, QUEUE_ID_INPUT_LIMIT)),
        })] }),
        jsx('button', { type: 'submit', style: S.btn(false), disabled: pending || invalidId, children: 'Search queue' }),
        jsx('button', { type: 'button', style: S.btn(false), disabled: pending || cursor == null,
          onClick: () => search(), children: 'First page' }),
        jsx('button', { type: 'button', style: S.btn(false), disabled: pending || page?.next_cursor == null,
          onClick: () => search(page.next_cursor), children: 'Next page' }),
      ] }),
      invalidId ? jsx('p', { id: 'orchestra-queue-id-error', style: S.error, children: 'Enter exactly 32 lowercase hexadecimal characters.' }) : null,
      error ? jsx('p', { role: 'alert', style: S.error, children: error }) : null,
      jsx('p', { role: 'status', style: S.muted, children: pending ? 'Loading workflow queue…' : page
        ? page.runs.length ? `${page.runs.length} matching runs on this page${flaggedCount ? ` · ${flaggedCount} flagged` : ''}${page.next_cursor === null ? ' · end of results' : ''}.` : 'No matching workflow runs.'
        : '' }),
      page?.runs.length ? jsx('div', { style: { overflowX: 'auto' }, children: jsxs('table', { style: S.table, children: [
        jsx('thead', { children: jsx('tr', { children: ['Run ID', 'Workflow', 'State', 'Evidence flags', 'Version', 'Policy revision', 'Details']
          .map((label) => jsx('th', { scope: 'col', style: S.th, children: label }, label)) }) }),
        jsx('tbody', { children: page.runs.map((run) => {
          const expanded = workflowDetail?.id === run.id
          return jsxs('tr', { children: [
            jsx('td', { style: S.td, children: jsx('code', { style: { ...S.mono, overflowWrap: 'anywhere', userSelect: 'text' }, children: run.id }) }),
            jsx('td', { style: S.td, children: run.workflow }),
            jsx('td', { style: S.td, children: run.blocked_from ? `blocked ← ${run.blocked_from}` : run.state }),
            jsx('td', { style: S.td, children: run.needs_operator.length
              ? run.needs_operator.map((code) => QUEUE_NEEDS[code]).join(', ') : '—' }),
            jsx('td', { style: S.td, children: `v${run.version}` }),
            jsxs('td', { style: S.td, children: [`r${run.revision}`, run.policy_stale ? ' ' : null,
              run.policy_stale ? jsx(Badge, { tone: 'warn', children: 'stale policy' }) : null] }),
            jsx('td', { style: S.td, children: jsx('button', { type: 'button', style: S.btn(false),
              'aria-label': `View queued run ${run.id}`, 'aria-expanded': expanded,
              'aria-controls': expanded ? 'orchestra-workflow-details' : undefined, disabled: workflowDetail?.writing,
              onClick: (event) => openRun(run.id, event?.currentTarget), children: 'View run',
            }) }),
          ] }, run.id)
        }) }),
      ] }) }) : null,
      runDetail,
    ] }),
  })
}

function workflowJudgeMode(policy, workflow) {
  const review = policy.review ?? REVIEW_DEFAULTS
  return review.mode === 'required' && !review.required_workflows.includes(workflow) ? 'on_demand' : review.mode
}

function OrchestraChecks({ overview, providerHealth, policyReadFailed }) {
  const { policy, revision } = overview
  const guard = policy.provider_guard
  const currentHealth = providerHealth?.revision === revision && providerHealth?.provider === guard?.provider ? providerHealth : null
  const activityRead = !policyReadFailed && overview.activityAvailable !== false
  const route = activityRead ? overview.routingCheck : null
  const catalogComplete = activityRead && Object.keys(WORKFLOW_CHECKS).every(id => overview.workflows.some(workflow => workflow.id === id))
  const lifecycle = activityRead ? overview.workflowEnginePassed : undefined
  const outcomes = activityRead ? (overview.outcomes ?? []) : []
  const rows = [
    ['Policy API', policyReadFailed ? 'bad' : 'ok', policyReadFailed ? 'Read failed · cached policy' : `Read revision r${revision}`],
    ['Route simulation', route?.status === 'simulated' && route.selected === route.sampled ? 'ok' : 'warn',
      route?.status === 'simulated' ? `${route.selected}/${route.sampled} sampled aliases accepted`
        : route?.status === 'no_routes' ? 'No enabled worker aliases' : 'Not verified'],
    ['Hermes worker slots', overview.delegation?.session_slots ? 'ok' : 'neutral',
      overview.delegation?.session_slots ? 'Supported' : 'Not verified'],
    ['Local provider', !guard?.check_availability ? 'neutral' : currentHealth?.status === 'offline' ? 'bad' : currentHealth?.status === 'online' ? 'ok' : 'warn',
      !guard?.check_availability ? 'Availability check off' : currentHealth?.status === 'online' ? 'Online' : currentHealth?.status === 'offline' ? 'Offline' : 'Reachability unverified'],
    ['Workflow API', catalogComplete ? 'ok' : 'warn', catalogComplete ? 'Catalog verified' : 'Catalog incomplete or unavailable'],
    ['Workflow engine', lifecycle === true ? 'ok' : lifecycle === false ? 'bad' : 'neutral',
      lifecycle === true ? 'Local smoke passed' : lifecycle === false ? 'Local smoke failed' : 'Not checked'],
    ['Workflow Judge', 'neutral', `${REVIEW_MODES[policy.review?.mode ?? 'off']} · no live test`],
    ['Worker results', outcomes.some(row => row.failed || row.interrupted || row.never_started) ? 'warn' : 'neutral',
      !activityRead ? 'Activity unavailable' : outcomes.length ? 'Historical outcomes recorded' : 'No recorded outcomes'],
  ]
  return jsx(Section, { title: 'Orchestra checks',
    note: 'Profile checks, not current-chat routing status. No live worker or Judge call is made.',
    children: jsx('div', { style: S.grid, children: rows.map(([label, tone, detail]) => jsxs('div', { style: { display: 'grid', gap: '4px', justifyItems: 'start' }, children: [
      jsx('span', { style: S.muted, children: label }), jsx(Badge, { tone, children: detail }),
    ] }, label)) }),
  })
}

export function OverviewView({ overview, providerHealth, policyReadFailed, openTimeline, openRunTimeline, workflowDetail, openRun, reloadRun, closeRun, recordCheck, operatorActions, workflowQueue }) {
  const policy = overview.policy
  const activityAvailable = overview.activityAvailable !== false
  const admissions = new Map(activityAvailable ? overview.active.map((row) => [row.alias, row]) : [])
  const outcomes = new Map(activityAvailable ? (overview.outcomes || []).map((row) => [row.alias, row]) : [])
  const aliasEntries = Object.entries(policy.aliases)
  const runDetail = workflowDetail ? jsx(WorkflowRunDetail, { detail: workflowDetail, close: closeRun, reload: reloadRun,
    policyRevision: overview.revision, knownRunVersion: knownWorkflowVersion(workflowDetail, overview),
    recordCheck, operatorActions, openRunTimeline }, workflowDetail.id) : null
  const detailInQueue = Boolean(runDetail && workflowQueue?.openedRun)
  const queue = workflowQueue ? jsx(WorkflowQueue, { ...workflowQueue, workflowDetail,
    runDetail: detailInQueue ? runDetail : null }, 'workflow-queue') : null
  const activitySections = activityAvailable ? [
    jsx(Section, {
      title: 'Workflow catalog',
      note: 'Judge badges reflect saved policy, not a chat override or a recorded verdict. Plan review is separate.',
      children: overview.workflows.length ? jsxs('table', { 'aria-label': 'Workflow catalog', style: S.table, children: [
        jsx('thead', { children: jsx('tr', { children: ['Workflow', 'Judge mode', 'Checks'].map(label => jsx('th', { scope: 'col', style: S.th, children: label }, label)) }) }),
        jsx('tbody', { children: overview.workflows.map(workflow => {
          const mode = workflowJudgeMode(policy, workflow.id)
          return jsxs('tr', { children: [
            jsx('th', { scope: 'row', style: { ...S.td, textAlign: 'left' }, children: workflow.title }),
            jsx('td', { style: { ...S.td, whiteSpace: 'nowrap' }, children: jsx(Badge, { tone: { required: 'warn', on_demand: 'ok', off: 'neutral' }[mode], children: REVIEW_MODES[mode] }) }),
            jsx('td', { style: { ...S.td, ...S.muted }, children: workflow.checks.join(' · ') }),
          ] }, workflow.id)
        }) }),
      ] }) : jsx('p', { style: S.muted, children: 'Workflow catalog is not loaded yet.' }),
    }),
    jsx(Section, {
      title: `Workflow runs (${overview.runs.length})`,
      note: overview.runs.length ? 'Open a run for its current artifact, checks, and review status.' : '',
      children: jsxs('div', { style: { display: 'grid', gap: '10px' }, children: [
        overview.runs.length ? jsx('div', { style: { overflowX: 'auto' }, children: jsxs('table', { style: S.table, children: [
          jsx('thead', { children: jsx('tr', { children: ['Workflow', 'State', 'Artifact digest', 'Checks', 'Version'].map((name) => jsx('th', { style: S.th, children: name }, name)) }) }),
          jsx('tbody', { children: overview.runs.map((run) => jsxs('tr', { children: [
            jsx('td', { style: { ...S.td, fontWeight: 600 }, children: jsxs('span', { children: [
              run.workflow,
              run.policy_stale ? ' ' : null,
              run.policy_stale ? jsx(Badge, { tone: 'warn', children: 'stale policy' }) : null,
              run.approval ? jsx('span', { children: ' ' }) : null,
              run.approval ? jsx(Badge, { tone: run.policy_stale ? 'warn' : 'ok', children: run.policy_stale
                ? `Previously approved under policy r${run.revision}` : 'approved' }) : null,
              jsxs('span', { style: { ...S.muted, display: 'block', overflowWrap: 'anywhere', userSelect: 'text' }, children: [
                'Run ID: ', jsx('code', { style: S.mono, children: run.id }),
              ] }),
            ] }) }),
            jsx('td', { style: S.td, children: run.state === 'ready' && (run.policy_stale || !run.approval)
              ? jsx(Badge, { tone: 'warn', children: run.approval ? 'historically ready' : 'readiness unverified' })
              : jsx(Badge, { tone: statusTone(run.state), children: run.blocked_from ? `${run.state} ← ${run.blocked_from}` : run.state }) }),
            jsx('td', { style: { ...S.td, ...S.mono }, title: run.artifact, children: run.artifact ? `${run.artifact.slice(0, 12)}…` : '' }),
            jsx('td', { style: S.td, children: jsx(WorkflowChecks, { run }) }),
            jsxs('td', { style: { ...S.td, fontVariantNumeric: 'tabular-nums' }, children: [
              `v${run.version}`,
              openRun ? jsx('div', { children: jsx('button', {
                type: 'button', style: S.btn(false), 'aria-label': `View run ${run.id}`,
                disabled: workflowDetail?.writing,
                'aria-expanded': workflowDetail?.id === run.id,
                'aria-controls': workflowDetail?.id === run.id ? 'orchestra-workflow-details' : undefined,
                onClick: (event) => openRun(run.id, event?.currentTarget), children: 'View run',
              }) }) : null,
            ] }),
          ] }, run.id)) }),
        ] }) }) : jsx('p', { style: S.muted, children: 'No workflow runs in this profile.' }),
        detailInQueue ? null : runDetail,
      ] }),
    }),
    queue,
    jsx(Section, {
      title: overview.auditAvailable === false ? 'Audit events unavailable' : `Recent activity (${overview.events.length})`,
      note: 'Inspect recorded routing decisions, policy changes, and workflow activity.',
      children: openTimeline ? jsx('div', { children: jsx('button', {
        type: 'button', style: S.btn(false), onClick: openTimeline, children: 'Open Timeline',
      }) }) : null,
    }),
  ] : [
    jsx(Section, {
      title: 'Activity unavailable',
      note: safeText(overview.activityError || 'Orchestra activity could not be read.', MAX_ERROR),
      children: jsx('p', { style: S.muted, children: 'Workflow catalog, workflow runs, recent activity, and admission counts are unavailable rather than shown as empty.' }),
    }),
    queue,
  ]
  return jsxs('div', { style: { display: 'flex', flexDirection: 'column', gap: '12px' }, children: [
    jsxs('div', { style: S.grid, children: [
      jsx(Metric, { label: 'Server revision', value: `r${overview.revision}` }),
      jsx(Metric, { label: TASK_CAP_LABEL, value: usesHermesParallel(overview) ? sessionParallelDisplay(overview) : String(policy.max_parallel) }),
      jsx(Metric, { label: 'Max brief', value: `${policy.max_brief_bytes.toLocaleString()} bytes` }),
    ] }),
    jsx(OrchestraChecks, { overview, providerHealth, policyReadFailed }),
    jsx(Section, {
      title: 'Alias activity',
      note: activityAvailable
        ? 'Accepted counts tasks Orchestra allowed in each rolling window. Outcomes show recorded worker results.'
        : 'Activity unavailable; task counts and outcomes are not shown.',
      children: aliasEntries.length ? jsx('div', { style: { overflowX: 'auto' }, children: jsxs('table', { 'aria-label': 'Alias activity', style: { ...S.table, tableLayout: 'fixed', minWidth: '620px' }, children: [
        jsx('colgroup', { children: OVERVIEW_COLUMNS.map(([label, width]) => jsx('col', { style: { width } }, label)) }),
        jsx('thead', { children: jsx('tr', { children: OVERVIEW_COLUMNS.map(([label]) => jsx('th', { scope: 'col', style: { ...S.th, whiteSpace: 'nowrap', ...(label === 'Accepted' && OVERVIEW_COUNT) }, children: label }, label)) }) }),
        ...aliasEntries.map(([name, alias]) => {
          const admission = admissions.get(name)
          const window = admissionAllowance(admission, alias)
          const hasCount = Number.isSafeInteger(admission?.used)
          const exhausted = hasCount && alias.request_limit > 0 && admission.used >= alias.request_limit
          const reopens = exhausted ? when(admission.reopensAt) : ''
          const snapshot = overview.admissionsAsOf == null ? '' : ` (${when(overview.admissionsAsOf)})`
          const recovery = reopens
            ? ` · Headroom reopens ${reopens}. This snapshot${snapshot} assumes no new tasks and is not a provider availability check.`
            : exhausted ? ' · Headroom recovery time unavailable' : ''
          const accepted = !hasCount ? '—' : [admission.used, ...(alias.request_limit ? [alias.request_limit] : [])]
            .map(count => count.toLocaleString('en-US')).join(' / ') + (exhausted ? ' · Full' : '')
          const binding = `${alias.provider} · ${alias.model}`
          const outcome = outcomes.get(name)
          const metadata = [`IQ ${ratingLabel(alias, 'intelligence')}`, `Speed ${ratingLabel(alias, 'speed')}`, alias.description].filter(Boolean).join(' · ')
          return jsxs('tbody', { children: [jsxs('tr', { children: [
            jsx('td', { style: { ...OVERVIEW_CELL, fontWeight: 600 }, children: jsx('span', { style: OVERVIEW_LINE, title: name, children: name }) }),
            jsx('td', { style: { ...OVERVIEW_CELL, ...S.mono }, children: jsx('span', { style: OVERVIEW_LINE, title: binding, children: binding }) }),
            jsx('td', { style: OVERVIEW_CELL, children: providerOffline(overview, providerHealth, alias)
              ? jsx('span', { style: S.muted, children: 'Offline' }) : jsx(Badge, { tone: aliasTone(alias), children: aliasStatus(alias) }) }),
            jsx('td', { style: { ...OVERVIEW_CELL, ...OVERVIEW_COUNT }, children:
              jsx('span', { style: OVERVIEW_LINE, title: window + recovery, children: accepted }) }),
            jsx('td', { style: { ...OVERVIEW_CELL, fontVariantNumeric: 'tabular-nums' }, children:
              jsx('span', { style: OVERVIEW_LINE, title: activityAvailable ? outcomeAllowance(outcome) : 'Outcome data unavailable', children: outcomeAllowance(outcome, true) }) }),
          ] }), jsx('tr', { children: jsx('td', { colSpan: OVERVIEW_COLUMNS.length,
            style: { ...S.muted, ...OVERVIEW_CELL, fontSize: '11px', paddingTop: '1px' },
            children: jsx('span', { style: OVERVIEW_LINE, title: metadata, children: metadata }) }) }),
          ] }, name)
        }),
      ] }) }) : jsx('p', { style: S.muted, children: 'No aliases configured. Add aliases and descriptions in Settings.' }),
    }),
    ...activitySections,
  ] })
}

function AuditEntry({ event }) {
  const info = AUDIT_EVENTS[event.kind] ?? { label: 'Unrecognized event' }
  const route = event.route
  const summary = route
    ? [route.role && `Role: ${route.role}`, route.alias && `Alias: ${route.alias}`, route.revision !== null && `Policy r${route.revision}`].filter(Boolean).join(' · ')
    : event.summary
  return jsxs('li', { style: S.card, children: [
    jsxs('div', { style: { ...S.row, ...S.spacer }, children: [
      jsx(Badge, { tone: info.tone, children: info.label }),
      jsx('span', { style: { ...S.muted, fontVariantNumeric: 'tabular-nums' }, children: when(event.at) || 'Time not recorded' }),
    ] }),
    summary ? jsx('p', { style: { margin: 0, overflowWrap: 'anywhere' }, children: summary }) : null,
    event.policyChanges?.length ? jsxs('details', { children: [
      jsx('summary', { style: { cursor: 'pointer' }, children: `Policy changes (${event.policyChanges.length})` }),
      jsx('ul', { style: { ...S.muted, paddingInlineStart: '20px', marginTop: '4px', overflowWrap: 'anywhere' }, children:
        event.policyChanges.map((line, index) => jsx('li', { children: line }, index)) }),
    ] }) : null,
    route ? jsx('p', { style: S.muted, children: route.reason || 'No reason recorded' }) : null,
    route?.skipped.length ? jsxs('details', { children: [
      jsx('summary', { style: { cursor: 'pointer' }, children: `Skipped aliases (${route.skipped.length})` }),
      jsx('ul', { style: { ...S.muted, paddingInlineStart: '20px', marginTop: '4px' }, children: route.skipped.map((row, index) =>
        jsx('li', { children: `${row.alias}: ${row.reason}` }, index)) }),
    ] }) : null,
    jsx(AuditDetails, { event }),
  ] })
}

function normalizeTimelineCriteria(fields) {
  return {
    kind: typeof fields.kind === 'string' && (has(AUDIT_EVENTS, fields.kind) || fields.kind === 'unknown') ? fields.kind : '',
    childOutcome: typeof fields.childOutcome === 'string' && has(CHILD_OUTCOMES, fields.childOutcome) ? fields.childOutcome : '',
    run: identifier(fields.run, RUN_ID) ? fields.run : '',
    revision: typeof fields.revision === 'string' && /^(0|[1-9]\d{0,15})$/.test(fields.revision)
      && Number.isSafeInteger(Number(fields.revision)) ? fields.revision : '',
  }
}

function AuditDetails({ event }) {
  return jsxs('details', { style: S.muted, children: [
    jsx('summary', { children: 'Event details' }),
    jsxs('dl', { children: [
      jsx('dt', { children: 'Audit event ID' }), jsx('dd', { children: event.id ?? 'Not recorded' }),
      jsx('dt', { children: 'Recorded policy revision' }), jsx('dd', { children: event.revision ?? 'Not recorded' }),
      event.workflow?.runId ? jsx('dt', { children: 'Workflow run ID' }) : null,
      event.workflow?.runId ? jsx('dd', { style: S.mono, children: event.workflow.runId }) : null,
      event.route?.alias ? jsx('dt', { children: 'Selected alias' }) : null,
      event.route?.alias ? jsx('dd', { children: event.route.alias }) : null,
    ] }),
    event.kind === 'route_admitted' ? jsx('p', {
      children: event.route?.childOutcome
        ? `Worker outcome: ${CHILD_OUTCOMES[event.route.childOutcome]}. This does not establish a provider outcome.`
        : 'This event records an admission, not a child outcome or provider response. No recorded link to a worker outcome.',
    }) : null,
    event.kind === 'route_refused' ? jsx('p', { children: 'This event records a routing refusal, not a child outcome.' }) : null,
  ] })
}

function AuditList({ events }) {
  return jsx('ol', { role: 'list', 'aria-label': 'Audit events, newest first', style: { display: 'grid', gap: '8px', margin: 0, padding: 0, listStyle: 'none' },
    children: events.map((event, index) => jsx(AuditEntry, { event }, `${event.id}:${index}`)) })
}

export function RouteActivitySearch({ ctx, locked = false }) {
  const [state, edit] = useReducer((previous, update) => ({ ...previous, ...update }), {
    open: false, filters: { kind: '', role: '', alias: '' }, result: null,
  })
  const seq = useRef(0)
  const { open, filters, result } = state
  const page = locked ? null : result?.page
  const newer = result?.newer ?? []
  const invalid = !routeFiltersValid(filters)
  const update = (patch) => { seq.current += 1; edit({ ...patch, result: null }) }
  const setFilter = (field, value) => update({ filters: { ...filters, [field]: value } })
  async function search(before = null, nextNewer = []) {
    if (locked || invalid || result?.busy) return
    const request = ++seq.current
    edit({ result: { page, newer, busy: true } })
    const next = await readRouteActivity(ctx, filters, before)
    if (seq.current === request) edit({ result: next.ok ? { page: next.page, newer: nextNewer }
      : { page, newer, error: next.error } })
  }
  const select = (label, name, options) => jsx('select', { 'aria-label': label, value: filters[name],
    style: { ...S.input, width: 'auto' }, onChange: (event) => setFilter(name, event.target.value),
    children: options.map(([value, label]) => jsx('option', { value, style: S.option, children: label }, value)) })
  const button = (label, onClick, disabled = false) => jsx('button', { type: 'button', style: S.btn(false),
    disabled, onClick, children: label })
  return jsx(Section, { title: 'Retained route history', note: 'Search beyond the recent Timeline snapshot.',
    children: jsxs('div', { children: [
      jsx('button', { type: 'button', style: S.btn(false), 'aria-expanded': open,
        onClick: () => update({ open: !open }), children: open ? 'Close route history' : 'Search retained route decisions' }),
      open ? jsxs('div', { style: { marginTop: '8px' }, children: [
        jsx('p', { style: S.muted, children: 'Orchestra keeps a rolling log of up to 1,000 audit events. Alias matches a selected route or a named rejection. A decision is not proof of provider execution or spend.' }),
        jsxs('form', { style: S.row, onSubmit: (event) => { event.preventDefault(); return search() }, children: [
          select('Route history outcome', 'kind', [['', 'All route outcomes'], ['route_admitted', 'Admitted'], ['route_refused', 'Refused']]),
          select('Route history role', 'role', [['', 'All roles'], ...RECORDED_ROLES.map((role) => [role, role])]),
          jsx('input', { 'aria-label': 'Route history alias', value: filters.alias, placeholder: 'Exact alias (optional)',
            // Preserve one overflow character so a pasted alias cannot become a different valid prefix.
            maxLength: 49, style: { ...S.input, width: 'auto' }, onChange: (event) => setFilter('alias', event.target.value) }),
          jsx('button', { type: 'submit', style: S.btn(false), disabled: locked || invalid || result?.busy,
            children: result?.busy ? 'Searching…' : 'Find route decisions' }),
        ] }),
        invalid ? jsx('p', { style: S.error, children: 'Enter an exact Orchestra alias or leave the alias blank.' }) : null,
        !locked && result?.error ? jsx(Banner, { tone: 'bad', children: page
          ? `Could not load the requested route page. Showing the last loaded page. ${result.error}` : result.error }) : null,
        page ? jsxs('div', { children: [
          jsxs('div', { style: { ...S.row, ...S.spacer }, children: [
            jsx('span', { role: 'status', style: S.muted, children: result.busy ? 'Loading route page. Showing the last loaded page.'
              : page.events.length ? `${page.events.length} retained decisions on this page` : 'No matching decisions remain in this part of the log.' }),
            page.before !== null ? button('Newest route page', () => search(), result.busy) : null,
            newer.length ? button('Newer route page', () => search(newer.at(-1), newer.slice(0, -1)), result.busy) : null,
            page.next_before !== null ? button('Older route page', () => search(page.next_before, [...newer, page.before]), result.busy) : null,
            jsx('a', { href: `data:application/json;charset=utf-8,${encodeURIComponent(JSON.stringify(page) + '\n')}`,
              download: 'orchestra-route-activity.json', style: { ...S.btn(false), textDecoration: 'none' },
              children: 'Download loaded route activity JSON' }),
          ] }),
          page.events.length ? jsx(AuditList, { events: page.events }) : null,
        ] }) : null,
      ] }) : null,
    ] }) })
}

function RunActivitySearch({ result, edit, search, older }) {
  const { input, pending, page, error } = result
  return jsx(Section, { title: 'Find workflow activity', note: 'Enter the full 32-character run ID. Exports contain only the loaded page, not the full history.',
    children: jsxs('div', { style: { display: 'grid', gap: '8px' }, children: [
      jsxs('div', { style: S.row, children: [
        jsx('input', { 'aria-label': 'Exact workflow run ID', placeholder: 'Exact workflow run ID', value: input,
          spellCheck: false, style: { ...S.input, fontFamily: 'monospace' },
          onChange: (event) => edit(event.target.value), onKeyDown: (event) => {
            if (event.key === 'Enter' && identifier(input, RUN_ID) && !pending) search()
          } }),
        jsx('button', { type: 'button', style: S.btn(false), disabled: pending || !identifier(input, RUN_ID), onClick: search, children: 'Find run by ID' }),
        page?.next_before != null ? jsx('button', { type: 'button', style: S.btn(false), disabled: pending,
          onClick: () => older(page.next_before), children: 'Older page' }) : null,
      ] }),
      pending ? jsx('span', { role: 'status', children: 'Loading retained run activity…' }) : null,
      error ? jsx('p', { role: 'alert', style: S.error, children: error }) : null,
      page ? jsxs('div', { children: [
        jsx('p', { role: 'status', children: `${page.events.length} retained events on this page${page.next_before === null ? ' · no older matching events' : ''}.` }),
        jsx('a', { download: 'orchestra-run-activity.json', style: S.btn(false), children: 'Download loaded run activity JSON',
          href: `data:application/json;charset=utf-8,${encodeURIComponent(JSON.stringify({ schema: 'orchestra.run-activity.v1', ...page }) + '\n')}` }),
        page.events.length ? jsx(AuditList, { events: page.events }) : null,
      ] }) : null,
    ] }),
  })
}

export function TimelineView({ overview, filter = 'all', onFilter, criteria = {}, onCriteria, refreshing = false }) {
  if (overview.activityAvailable === false || overview.auditAvailable === false) return jsx(Section, {
    title: 'Timeline unavailable',
    note: safeText(overview.activityError || 'Orchestra did not return a readable audit snapshot.', MAX_ERROR),
    children: jsx('p', { style: S.muted, children: 'Refresh to try reading activity again. Settings can still use the policy response.' }),
  })
  const { kind, childOutcome, run, revision } = normalizeTimelineCriteria(criteria)
  const events = overview.events.filter((event) => (filter === 'all' || AUDIT_EVENTS[event.kind]?.category === filter)
    && (!kind || event.kind === kind) && (!run || event.workflow?.runId === run)
    && (!childOutcome || event.route?.childOutcome === childOutcome)
    && (!revision || (event.revision !== null && String(event.revision) === revision)))
  const choices = (values, selected) => [...new Set([...values.filter((value) => value != null), ...(selected ? [selected] : [])])]
  const select = (label, field, value, options) => jsx('select', {
    'aria-label': label, value, style: { ...S.input, width: 'auto', maxWidth: '100%' },
    onChange: (event) => onCriteria?.(field, event.target.value),
    children: options.map(([id, text]) => jsx('option', { value: id, style: S.option, children: text }, id)),
  })
  const record = { schema: 'orchestra.activity.v1',
    snapshot: { policy_revision: overview.revision, loaded: overview.events.length, displayed: events.length, limit: LIMITS.events },
    filters: { category: filter, kind, childOutcome, run, revision }, events }
  return jsxs('div', { style: { display: 'flex', flexDirection: 'column', gap: '8px' }, children: [
    jsx(Section, {
      title: 'Audit timeline',
      note: `Up to ${LIMITS.events} recent events, newest first. Admissions do not prove provider execution or spend.`,
      children: jsxs('div', { style: { ...S.row, ...S.spacer }, children: [
        jsx('select', {
          'aria-label': 'Filter audit events', value: filter, style: { ...S.input, width: 'auto' },
          onChange: (event) => onFilter(event.target.value),
          children: Object.entries(AUDIT_FILTERS).map(([value, label]) => jsx('option', { value, style: S.option, children: label }, value)),
        }),
        select('Filter event kind', 'kind', kind, [['', 'All event kinds'], ...Object.entries(AUDIT_EVENTS).map(([id, meta]) => [id, meta.label]), ['unknown', 'Unrecognized event']]),
        select('Filter child outcome', 'childOutcome', childOutcome, [['', 'All child outcomes'], ...Object.entries(CHILD_OUTCOMES)]),
        select('Filter workflow run', 'run', run, [['', 'All workflow runs'], ...choices(overview.events.map((event) => event.workflow?.runId), run).map((id) => [id, id])]),
        select('Filter recorded policy revision', 'revision', revision, [['', 'All policy revisions'], ...choices(overview.events.map((event) => event.revision === null ? null : String(event.revision)), revision).map((id) => [id, `Revision ${id}`])]),
        jsx('span', { role: 'status', style: S.muted, children: `Showing ${events.length} of ${overview.events.length} events` }),
        refreshing ? jsx('span', { style: S.muted, children: 'Last loaded while refreshing' }) : jsx('a', {
          href: `data:application/json;charset=utf-8,${encodeURIComponent(JSON.stringify(record) + '\n')}`,
          download: 'orchestra-activity.json', style: { ...S.btn(false), textDecoration: 'none' }, children: 'Download activity JSON',
        }),
      ] }),
    }),
    events.length
      ? jsx(AuditList, { events })
      : jsx('p', { style: S.muted, children: overview.events.length ? 'No matching events in this snapshot.' : 'No audit events in this snapshot.' }),
  ] })
}

function Banner({ tone, children, action }) {
  return jsxs('div', { style: S.banner(tone), role: tone === 'bad' ? 'alert' : 'status', children: [
    jsx('span', { style: { overflowWrap: 'anywhere', flex: '1 1 260px' }, children }),
    action || null,
  ] })
}

const CANDIDATE_LABELS = Object.freeze({ selected: 'Selected', eligible: 'Eligible, lower priority',
  ineligible: 'Ineligible', not_requested: 'Outside alias pin', not_evaluated: 'Not evaluated' })

function routeDecisionShape(raw) {
  if (!isObj(raw) || !has(ROUTE_REASONS, raw.reason) || !Array.isArray(raw.candidates) || raw.candidates.length > 4) return false
  const route = raw.selected
  const routed = raw.reason === 'configured' || raw.reason === 'fallback'
  if (routed !== (route !== null)) return false
  if (route !== null && (!isObj(route) || !identifier(route.alias, ALIAS_NAME)
      || !identifier(route.provider, PROVIDER) || !identifier(route.model, MODEL)
      || (route.reasoning_effort !== null && !EFFORTS.includes(route.reasoning_effort)))) return false
  if (!raw.candidates.every((row) => isObj(row) && identifier(row.alias, ALIAS_NAME)
      && has(CANDIDATE_LABELS, row.status) && (row.reason === null || has(ROUTE_REASONS, row.reason)))) return false
  const winners = raw.candidates.filter((row) => row.status === 'selected')
  return route === null ? !winners.length : winners.length === 1 && winners[0].alias === route.alias
}

export async function readRoutePreview(ctx, revision, body) {
  try {
    const preview = await ctx.rest('/route-preview', { method: 'POST', body })
    if (preview?.ok !== true) return { ok: false, error: errorText(preview?.error) }
    if (preview.revision !== revision) return { ok: false, error: 'Policy changed. Refresh before previewing again.' }
    if (!Number.isSafeInteger(preview.as_of) || !isInt(preview.required_context_tokens, 0, 10_000_000)
        || preview.runtime_availability !== 'not_checked' || !routeDecisionShape(preview.current)
        || (body.draft ? !routeDecisionShape(preview.proposed) : has(preview, 'proposed'))) {
      return { ok: false, error: 'The server did not return a matching route preview.' }
    }
    return { ok: true, preview: {
      revision, as_of: preview.as_of, required_context_tokens: preview.required_context_tokens,
      runtime_availability: preview.runtime_availability, current: routeDecisionRecord(preview.current),
      ...(body.draft ? { proposed: routeDecisionRecord(preview.proposed) } : {}),
    } }
  } catch (error) {
    return { ok: false, error: errorText(error) }
  }
}

function RouteDecision({ title, decision }) {
  const route = decision.selected
  return jsxs('div', { style: S.card, children: [
    jsx('strong', { children: title }),
    jsx('p', { style: S.muted, children: decision.reason === 'fallback' ? 'Fallback selected'
      : route ? 'First eligible alias selected' : routeReason(decision.reason) }),
    route ? jsx('p', { style: { ...S.mono, overflowWrap: 'anywhere' }, children: [route.alias,
      route.provider, route.model, route.reasoning_effort].filter(Boolean).join(' · ') }) : null,
    decision.candidates.length ? jsx('ol', { style: { margin: 0, paddingInlineStart: '24px' }, children:
      decision.candidates.map((row) => jsx('li', { children: [row.alias, CANDIDATE_LABELS[row.status],
        row.reason && routeReason(row.reason)].filter(Boolean).join(' — ') }, row.alias)),
    }) : jsx('p', { style: S.muted, children: 'No aliases in this role chain.' }),
  ] })
}

function routeLabel(route) {
  return [route.alias, route.provider, route.model, route.reasoning_effort ?? 'none'].filter(Boolean).join(' · ')
}

// Summarize two decisions already returned by one revision-bound preview. This
// only compares server results; it never re-derives eligibility or selection.
export function routeDecisionChange(current, proposed) {
  if (!isObj(current) || !isObj(proposed)) return null
  const before = current.selected, after = proposed.selected
  const reasons = (decision) => routeReason(decision.reason)
  if (before && !after) return `Decision changed: the draft newly refuses this task (${reasons(proposed)}); the current policy selects ${before.alias}.`
  if (!before && after) return `Decision changed: the draft no longer refuses this task; it would select ${routeLabel(after)} (${reasons(proposed)}).`
  if (before && after) {
    const fields = ['alias', 'provider', 'model', 'reasoning_effort']
    const diffs = fields.filter((field) => (before[field] ?? null) !== (after[field] ?? null))
      .map((field) => `${field} ${before[field] ?? 'none'} → ${after[field] ?? 'none'}`)
    if (diffs.length) return `Decision changed: selected route changed (${diffs.join(', ')}); now ${reasons(proposed)}.`
  }
  const candidates = (decision) => JSON.stringify(decision.candidates.map((row) => [row.alias, row.status, row.reason]))
  if (candidates(current) !== candidates(proposed)) {
    return before ? `Same outcome: ${before.alias} is still selected, but ordered candidate decisions changed.`
      : 'Same outcome: still refused, but ordered candidate decisions changed.'
  }
  if (current.reason !== proposed.reason) return `Same outcome, but the decision reason changed from ${reasons(current)} to ${reasons(proposed)}.`
  return before ? `Decision unchanged: ${before.alias} is still selected.` : 'Decision unchanged: still refused.'
}

function routeDecisionRecord(decision) {
  return {
    selected: decision.selected ? { alias: decision.selected.alias, provider: decision.selected.provider,
      model: decision.selected.model, reasoning_effort: decision.selected.reasoning_effort } : null,
    reason: decision.reason,
    candidates: decision.candidates.map(({ alias, status, reason }) => ({ alias, status, reason })),
  }
}

// Both arguments are projections: the simulator constructs the numeric scenario,
// and readRoutePreview discards every response field outside the decision record.
function routePreviewRecord(preview, scenario) {
  return {
    schema: 'orchestra.route-preview.v1', revision: preview.revision, as_of: preview.as_of,
    required_context_tokens: preview.required_context_tokens, runtime_availability: preview.runtime_availability,
    scenario, current: preview.current, ...(preview.proposed ? { proposed: preview.proposed } : {}),
  }
}

export function RoutePreviewResult({ preview, scenario, whatIf = false }) {
  const change = whatIf ? null : routeDecisionChange(preview.current, preview.proposed)
  const record = scenario && !whatIf ? routePreviewRecord(preview, scenario) : null
  return jsxs('div', { role: 'status', children: [
    jsx('p', { style: S.muted, children: `Policy revision ${preview.revision} · ${when(preview.as_of)} · Availability not checked` }),
    jsx('p', { style: S.muted, children: `Context floor: ${scenario?.min_context_tokens?.toLocaleString() ?? '—'} · Required context: ${preview.required_context_tokens.toLocaleString()} tokens` }),
    change ? jsx('p', { style: S.change, children: change }) : null,
    record ? jsx('p', { style: S.muted, children: jsx('a', {
      href: `data:application/json;charset=utf-8,${encodeURIComponent(JSON.stringify(record) + '\n')}`,
      download: `orchestra-route-preview-r${preview.revision}.json`, style: { ...S.btn(false), textDecoration: 'none' },
      children: 'Download route preview JSON',
    }) }) : null,
    jsxs('div', { style: { display: 'grid', gap: '8px', gridTemplateColumns: 'repeat(auto-fit, minmax(min(100%, 245px), 1fr))' }, children: [
      jsx(RouteDecision, { title: 'Current policy', decision: preview.current }),
      preview.proposed ? jsx(RouteDecision, { title: whatIf ? 'What-if: routing enabled (preview only)' : 'Unsaved draft', decision: preview.proposed }) : null,
    ] }),
  ] })
}

const ROUTE_SCENARIOS = Object.freeze({
  'Short text brief': { bytes: '512', context: '0', task: '1', vision: false },
  'Vision review': { bytes: '1024', context: '0', task: '1', vision: true },
  'Large context': { bytes: '2048', context: '128000', task: '1', vision: false },
  'Twelfth task in a call': { bytes: '512', context: '0', task: '12', vision: false },
})

function routePinOptions(aliases, pin) {
  const unavailable = Boolean(pin && !aliases.includes(pin))
  return { unavailable, options: [['', 'Try role chain'], ...aliases.map((name) => [name, name]),
    ...(unavailable ? [[pin, `${pin} (unavailable)`, true]] : [])] }
}

const CONTEXT_FLOOR_HELP = 'The context floor is optional (0 adds no minimum). Required context is the larger of the floor and Orchestra’s estimate for the brief, prompt overhead, and vision if requested.'

export function RouteSimulator({ ctx, revision, currentPolicy, draft, locked, generation }) {
  const [form, setForm] = useReducer((old, edit) => ({ ...old, ...edit }), {
    role: 'scout', alias: '', whatIf: false, preset: 'Short text brief', ...ROUTE_SCENARIOS['Short text brief'],
  })
  const [result, setResult] = useReducer((_, next) => next, null)
  const sequence = useRef(0)
  const aliases = [...new Set([...(currentPolicy?.roles[form.role] ?? []), ...(draft?.roles[form.role] ?? [])])]
  const { unavailable, options: pinOptions } = routePinOptions(aliases, form.alias)
  const size = Number(form.bytes), context = Number(form.context), task = Number(form.task)
  const numeric = [form.bytes, form.context, form.task].every((value) => /^\d+$/.test(value))
    && isInt(size, 1, 256_000) && isInt(context, 0, 10_000_000) && isInt(task, 1, 100_001)
  const scenario = { agent_role: form.role, brief_bytes: size, min_context_tokens: context,
    index: task - 1, vision_required: form.vision, ...(form.alias ? { alias: form.alias } : {}) }
  const base = draft ?? currentPolicy
  const whatIf = base?.enabled === false && form.whatIf
  const proposal = whatIf ? { ...base, enabled: true } : draft
  const body = { scenario, ...(proposal ? { draft: { policy: proposal, revision } } : {}) }
  const key = JSON.stringify([generation, revision, whatIf, body])
  const ready = !locked && !unavailable && numeric && Boolean(currentPolicy)
  const current = ready && result?.key === key ? result : null
  const change = (edit) => { sequence.current += 1; setResult(null); setForm(edit) }
  const previewNow = async (event) => {
    event.preventDefault()
    if (!ready || current?.busy) return
    const id = ++sequence.current
    setResult({ key, busy: true })
    const next = await readRoutePreview(ctx, revision, body)
    if (id === sequence.current) setResult({ key, ...next })
  }
  const select = (label, value, options, onChange) => jsxs('label', { style: S.row, children: [
    label, jsx('select', { 'aria-label': label, value, onChange: (event) => onChange(event.target.value), style: { ...S.input, width: 'auto' }, children:
      options.map(([id, text, disabled]) => jsx('option', { value: id, disabled, style: S.option, children: text }, id)),
    }),
  ] })
  const number = (label, field, min, max) => jsxs('label', { style: S.row, children: [label,
    jsx('input', { type: 'number', min, max, step: 1, required: true, style: S.input, value: form[field],
      onChange: (event) => change({ [field]: event.target.value, preset: '' }) }),
  ] })
  return jsx(Section, { title: 'Route simulator', note: 'Preview without dispatching a task, using an admission, or saving policy.',
    children: jsxs('form', { onSubmit: previewNow, children: [
      jsxs('div', { style: { ...S.row, marginBottom: '8px' }, children: [
        select('Scenario', form.preset, [['', 'Custom inputs'], ...Object.keys(ROUTE_SCENARIOS).map((name) => [name, name])],
          (preset) => change({ ...ROUTE_SCENARIOS[preset], preset })),
        select('Role', form.role, ROLES.map((role) => [role, role]), (role) => change({ role })),
        select('Alias pin', form.alias, pinOptions, (value) => change({ alias: value })),
      ] }),
      unavailable ? jsx('p', { role: 'status', style: S.error, children: `The pin ${form.alias} is not in this role chain. Pick another alias or Try role chain.` }) : null,
      jsxs('div', { style: S.row, children: [
        number('Brief bytes', 'bytes', 1, 256_000), number('Context floor (tokens)', 'context', 0, 10_000_000),
        number('Task position', 'task', 1, 100_001),
        jsxs('label', { style: S.row, children: [jsx('input', { type: 'checkbox', checked: form.vision,
          onChange: (event) => change({ vision: event.target.checked, preset: '' }) }), 'Requires vision'] }),
        base?.enabled === false ? jsxs('label', { style: S.row, children: [jsx('input', { type: 'checkbox', 'aria-label': 'Simulate routing enabled',
          checked: form.whatIf, disabled: locked, onChange: (event) => change({ whatIf: event.target.checked }) }), 'Simulate routing enabled (preview only)'] }) : null,
      ] }),
      jsx('p', { style: S.muted, children: CONTEXT_FLOOR_HELP }),
      jsxs('div', { style: { ...S.row, marginTop: '8px' }, children: [
        jsx('button', { type: 'submit', style: S.btn(false), disabled: !ready || current?.busy,
          children: current?.busy ? 'Previewing…' : 'Preview route' }),
        jsx('span', { style: S.muted, children: whatIf ? 'This preview does not turn on routing or run tasks.'
          : draft ? 'Compare against the valid unsaved draft.' : 'Current policy only.' }),
      ] }),
      current?.error ? jsx(Banner, { tone: 'bad', children: current.error }) : null,
      current?.preview ? jsx(RoutePreviewResult, { preview: current.preview, scenario: body.scenario, whatIf }) : null,
    ] }),
  })
}

async function readRouteIntake(ctx, body, policy) {
  try {
    const reply = await ctx.rest('/route-intake', { method: 'POST', body })
    if (reply?.ok !== true) return { error: errorText(reply?.error) }
    const decision = reply.decision
    const expectedFloor = body.minimum_intelligence ?? INTAKE_SCOPES[body.scope]
    const route = decision?.selected
    const chain = policy.roles[body.scenario.agent_role] ?? []
    const entry = route && policy.aliases[route.alias]
    if (reply.revision !== body.revision || reply.minimum_intelligence !== expectedFloor
        || !isInt(reply.as_of, 0, Number.MAX_SAFE_INTEGER) || !isInt(reply.required_context_tokens, 0, 10000000)
        || reply.runtime_availability !== 'not_checked' || !isObj(decision)
        || !routeDecisionShape({ ...decision, reason: decision.reason === 'intake_recommended' ? 'configured' : decision.reason })
        || (route !== null && (decision.reason !== 'intake_recommended' || !policy.enabled || !chain.includes(route.alias)
          || body.exclude_alias === route.alias || (body.scenario.alias && body.scenario.alias !== route.alias)
          || !entry || !['provider', 'model', 'reasoning_effort'].every((key) => route[key] === entry[key])))
        || decision.candidates.some((row) => !chain.includes(row.alias)
          || !Object.entries(INTAKE_RATINGS).every(([key, values]) => row[key] === null || values.includes(row[key])))) {
      return { error: 'The server did not return a route matching the saved policy. Refresh before retrying.' }
    }
    return { preview: { ...reply, decision: { ...routeDecisionRecord(decision), candidates: decision.candidates } } }
  } catch (error) {
    return { error: errorText(error) }
  }
}

const INTAKE_FORM = Object.freeze({ role: 'scout', alias: '', scope: 'bounded', floor: '', bytes: '2000',
  context: '0', vision: false, speed: false, excluded: '' })

export function RouteIntake({ ctx, revision, currentPolicy, locked, generation }) {
  const [form, update] = useReducer((old, edit) => ({ ...old, ...edit }), INTAKE_FORM)
  const [result, setResult] = useReducer((_, value) => value, null)
  const attempt = useRef(0)
  const chain = currentPolicy.roles[form.role] ?? []
  const scopeFloor = INTAKE_SCOPES[form.scope]
  const tiers = INTAKE_RATINGS.intelligence.slice(INTAKE_RATINGS.intelligence.indexOf(scopeFloor))
  const bytes = /^\d+$/.test(form.bytes) ? Number(form.bytes) : NaN
  const context = /^\d+$/.test(form.context) ? Number(form.context) : NaN
  const valid = isInt(bytes, 1, 256000) && isInt(context, 0, 10000000)
    && (!form.alias || chain.includes(form.alias)) && (!form.excluded || chain.includes(form.excluded))
  const scenario = { agent_role: form.role, brief_bytes: bytes, min_context_tokens: context, vision_required: form.vision,
    ...(form.alias ? { alias: form.alias } : {}) }
  const body = { revision, scenario, scope: form.scope, prefer_speed: form.speed,
    ...(form.floor ? { minimum_intelligence: form.floor } : {}), ...(form.excluded ? { exclude_alias: form.excluded } : {}) }
  const key = JSON.stringify([generation, body])
  const current = !locked && result?.key === key ? result : null
  const route = current?.preview?.decision.selected

  function change(edit) {
    attempt.current += 1
    setResult(null)
    update(edit)
  }

  async function request(confirm = false) {
    if (locked || !valid || current?.busy || (confirm && (!route || current.confirmed))) return
    const id = ++attempt.current
    setResult({ key, busy: true })
    const reply = await readRouteIntake(ctx, body, currentPolicy)
    if (attempt.current !== id) return
    const next = reply.preview?.decision.selected
    const confirmed = confirm && next && ['alias', 'provider', 'model', 'reasoning_effort'].every((field) => route[field] === next[field])
    setResult({ key, ...reply, confirmed,
      notice: confirm && !confirmed && reply.preview ? 'The recommendation changed. Review the new result before confirming.' : '' })
  }

  const select = (label, value, options, onChange, disabled = false) => jsxs('label', { style: S.row, children: [label, jsx('select', {
    'aria-label': label, style: { ...S.input, width: 'auto' }, value, disabled, onChange: (event) => onChange(event.target.value),
    children: options.map(([id, text]) => jsx('option', { value: id, style: S.option, children: text }, id)),
  })] })
  const num = (label, field, min, max) => jsxs('label', { style: S.row, children: [label, jsx('input', {
    'aria-label': label, type: 'number', min, max, step: 1, value: form[field], style: S.input,
    onChange: (event) => change({ [field]: event.target.value }),
  })] })
  const check = (label, name, field) => jsxs('label', { style: S.row, children: [jsx('input', { type: 'checkbox', 'aria-label': name,
    checked: form[field], onChange: (event) => change({ [field]: event.target.checked }) }), label] })
  const handoff = current?.confirmed && route ? { task_route: {
    agent_role: form.role, alias: route.alias, min_context_tokens: current.preview.required_context_tokens,
    vision_required: form.vision, route_pin: { revision, provider: route.provider, model: route.model,
      reasoning_effort: route.reasoning_effort },
  } } : null

  return jsx(Section, { title: 'Tiered model intake',
    note: 'Uses the saved policy and declared IQ and speed values. Confirming gives you a pinned handoff, not an admission or a provider call.',
    children: jsxs('form', { onSubmit: (event) => { event.preventDefault(); return request() }, children: [
      jsxs('fieldset', { disabled: locked || Boolean(current?.busy), style: { border: 0, padding: 0, margin: '0 0 8px', display: 'grid', gap: '8px' }, children: [
        jsx('legend', { children: form.excluded ? `Redo: excluding ${form.excluded}` : 'Task requirements' }),
        select('Intake role', form.role, ROLES.map((role) => [role, role]), (role) => change({ role, alias: '' }), Boolean(form.excluded)),
        select('Project scope', form.scope, [['bounded', 'Bounded task'], ['scoped', 'Scoped project change'], ['cross_system', 'Cross-system or high-risk change']],
          (scope) => change({ scope, floor: '' })),
        select('Intelligence floor', form.floor, [['', `Scope default (${scopeFloor})`], ...tiers.map((tier) => [tier, tier])], (floor) => change({ floor })),
        select('Specific alias', form.alias, [['', 'Recommend from role chain'], ...chain.filter((name) => name !== form.excluded).map((name) => [name, name])], (alias) => change({ alias })),
        num('Estimated brief bytes', 'bytes', 1, 256000), num('Context floor (tokens)', 'context', 0, 10000000),
        check('Requires vision', 'Intake requires vision', 'vision'),
        check('Prefer faster declared class among eligible aliases', 'Prefer faster aliases', 'speed'),
      ] }),
      jsx('p', { style: S.muted, children: CONTEXT_FLOOR_HELP }),
      jsxs('div', { style: S.row, children: [jsx('button', { type: 'submit', style: S.btn(true), disabled: locked || !valid || Boolean(current?.busy),
        children: current?.busy ? 'Checking route…' : 'Preview recommendation' }), form.excluded ? jsx('button', { type: 'button', style: S.btn(false),
          disabled: locked, onClick: () => change(INTAKE_FORM), children: 'Start new intake' }) : null] }),
      locked ? jsx('p', { style: S.muted, children: 'Save or discard policy edits and refresh before using intake.' }) : null,
      current?.error ? jsx('p', { style: S.error, role: 'alert', children: current.error }) : null,
      current?.notice ? jsx('p', { style: S.muted, role: 'status', children: current.notice }) : null,
      current?.preview ? jsxs('div', { style: { ...S.card, marginTop: '8px' }, children: [
        jsx('strong', { children: `Policy r${revision} · ${current.preview.minimum_intelligence} floor · ${current.preview.required_context_tokens} tokens required` }),
        jsx('p', { children: route ? `${route.alias} · ${route.provider} / ${route.model} · ${route.reasoning_effort ?? 'provider default effort'}`
          : routeReason(current.preview.decision.reason) }),
        jsx('ul', { children: current.preview.decision.candidates.map((row) => jsx('li', { children:
          `${row.alias} · ${row.intelligence ?? 'unrated intelligence'} · ${row.speed ?? 'unrated speed'} — ${row.reason ? routeReason(row.reason) : CANDIDATE_LABELS[row.status]}` }, row.alias)) }),
        route && !handoff ? jsx('button', { type: 'button', style: S.btn(true), onClick: () => request(true), children: 'Confirm exact route' }) : null,
        handoff ? jsxs('div', { children: [
          jsx('p', { children: 'Copy the task_route fields unchanged into one delegate_task task and add the actual brief separately. Orchestra refuses a stale or mismatched pin without falling back.' }),
          jsx('textarea', { 'aria-label': 'Confirmed route handoff', style: { ...S.textarea, minHeight: '210px' }, readOnly: true, value: JSON.stringify(handoff, null, 2) }),
          !form.excluded ? jsx('button', { type: 'button', style: S.btn(false), onClick: () => change({ excluded: route.alias, alias: '' }),
            children: 'Redo with another alias' }) : null,
        ] }) : null,
      ] }) : null,
    ] }),
  })
}

const BATCH_LIMIT = 12

async function readBatchRoutePreview(ctx, body) {
  try {
    const preview = await ctx.rest('/route-batch-preview', { method: 'POST', body })
    if (preview?.ok !== true) return { ok: false, error: errorText(preview?.error) }
    if (preview.revision !== body.revision) return { ok: false, error: 'Policy changed. Refresh before previewing again.' }
    if (!Number.isSafeInteger(preview.as_of) || !['literal', 'classified', 'bound_start'].includes(preview.admission_mode)
        || preview.runtime_availability !== 'not_checked' || preview.simulation !== 'ordered_admissions'
        || !Array.isArray(preview.rows) || preview.rows.length !== body.scenarios.length
        || !preview.rows.every((row) => isObj(row) && isInt(row.required_context_tokens, 0, 10_000_000)
          && routeDecisionShape(row.current) && (body.draft ? routeDecisionShape(row.proposed) : !has(row, 'proposed')))) {
      return { ok: false, error: 'The server did not return a matching batch route preview.' }
    }
    // The wire contract identifies assignments only by array position. Keep its
    // order and retain only the fields used to explain the server's decisions.
    return { ok: true, preview: { revision: preview.revision, as_of: preview.as_of,
      rows: preview.rows.map((row) => ({ required_context_tokens: row.required_context_tokens,
        current: routeDecisionRecord(row.current), ...(body.draft ? { proposed: routeDecisionRecord(row.proposed) } : {}),
      })),
    } }
  } catch (error) {
    return { ok: false, error: errorText(error) }
  }
}

export function BatchRouteResult({ preview, scenarios }) {
  const outcome = (decision) => decision.selected ? `Selected ${decision.selected.alias}` : `Refused — ${routeReason(decision.reason)}`
  return jsxs('div', { role: 'status', children: [
    jsx('p', { style: S.muted, children: `Policy revision ${preview.revision} · ${when(preview.as_of)}` }),
    jsx('ol', { style: { margin: 0, paddingInlineStart: '24px' }, children: preview.rows.map((row, i) =>
      jsxs('li', { style: { marginBottom: '8px' }, children: [
        jsx('strong', { children: scenarios[i].agent_role }),
        jsx('p', { style: S.muted, children: `Context floor: ${scenarios[i].min_context_tokens.toLocaleString()} · Required context: ${row.required_context_tokens.toLocaleString()} tokens` }),
        jsx('p', { style: S.muted, children: `Current: ${outcome(row.current)}${row.proposed ? ` · Draft: ${outcome(row.proposed)}` : ''}` }),
        jsxs('details', { children: [
          jsx('summary', { children: 'Show full chain explanations' }),
          jsx(RouteDecision, { title: 'Current policy', decision: row.current }),
          row.proposed ? jsx(RouteDecision, { title: 'Unsaved draft', decision: row.proposed }) : null,
        ] }),
      ] }, i)),
    }),
  ] })
}

function batchAssignment(id) {
  return { id, role: 'scout', alias: '', bytes: '512', context: '0', vision: false }
}

function BatchAssignmentFields({ row, position, total, pin, change, remove, move }) {
  const label = (name) => `Assignment ${position} ${name.toLowerCase()}`
  const select = (name, value, options, onChange) => jsxs('label', { style: S.row, children: [
    name, jsx('select', { 'aria-label': label(name), value, style: { ...S.input, width: 'auto' },
      onChange: (event) => onChange(event.target.value), children:
        options.map(([id, text, disabled]) => jsx('option', { value: id, disabled, style: S.option, children: text }, id)),
    }),
  ] })
  const number = (name, field, min, max) => jsxs('label', { style: S.row, children: [name,
    jsx('input', { 'aria-label': label(name), type: 'number', min, max, step: 1, required: true, style: S.input,
      value: row[field], onChange: (event) => change({ [field]: event.target.value }) }),
  ] })
  const orderButton = (ariaName, disabled, onClick, children) => jsx('button', {
    type: 'button', 'aria-label': ariaName, disabled, style: { ...S.btn(false), whiteSpace: 'nowrap' }, onClick, children,
  })
  return jsxs('fieldset', { style: { ...S.card, minWidth: 0 }, children: [
    jsx('legend', { children: `Assignment ${position}` }),
    jsxs('div', { style: S.row, children: [
      select('Role', row.role, ROLES.map((role) => [role, role]), (role) => change({ role })),
      select('Alias pin', row.alias, pin.options, (alias) => change({ alias })),
      number('Brief bytes', 'bytes', 1, 256_000), number('Context floor (tokens)', 'context', 0, 10_000_000),
      jsxs('label', { style: S.row, children: [jsx('input', { 'aria-label': label('Requires vision'), type: 'checkbox',
        checked: row.vision, onChange: (event) => change({ vision: event.target.checked }) }), 'Requires vision'] }),
    ] }),
    pin.unavailable ? jsx('p', { role: 'status', style: S.error, children: `The pin ${row.alias} is not in this role chain. Pick another alias or Try role chain.` }) : null,
    jsxs('div', { role: 'group', 'aria-label': `Assignment ${position} order controls`, style: S.actionRow, children: [
      orderButton(`Move assignment ${position} up`, position === 1, () => move(-1), 'Move up'),
      orderButton(`Move assignment ${position} down`, position === total, () => move(1), 'Move down'),
      orderButton(`Remove assignment ${position}`, total === 1, remove, 'Remove'),
    ] }),
  ] })
}

export function BatchRouteRehearsal({ ctx, revision, currentPolicy, draft, locked, generation }) {
  const [rows, updateRows] = useReducer((old, update) => update(old), [batchAssignment(1)])
  const [result, setResult] = useReducer((_, next) => next, null)
  const nextRow = useRef(1), sequence = useRef(0)
  const pins = rows.map(({ role, alias }) => routePinOptions(
    [...new Set([...(currentPolicy.roles[role] ?? []), ...(draft?.roles[role] ?? [])])], alias))
  const scenarios = rows.map(({ role, bytes, context, vision, alias }) => ({
    agent_role: role, brief_bytes: Number(bytes), min_context_tokens: Number(context), vision_required: vision,
    ...(alias ? { alias } : {}),
  }))
  const numeric = rows.every(({ bytes, context }, i) => /^\d+$/.test(bytes) && /^\d+$/.test(context)
    && isInt(scenarios[i].brief_bytes, 1, 256_000) && isInt(scenarios[i].min_context_tokens, 0, 10_000_000))
  const body = { revision, scenarios, ...(draft ? { draft: { policy: draft, revision } } : {}) }
  const key = JSON.stringify([generation, body])
  const ready = !locked && numeric && !pins.some(({ unavailable }) => unavailable)
  const current = ready && result?.key === key ? result : null
  const edit = (update) => { sequence.current += 1; setResult(null); updateRows(update) }
  const move = (id, offset) => edit((old) => {
    const from = old.findIndex((row) => row.id === id)
    const to = from + offset
    if (from < 0 || to < 0 || to >= old.length) return old
    const ordered = [...old]
    ordered[from] = old[to]
    ordered[to] = old[from]
    return ordered
  })
  const previewNow = async (event) => {
    event.preventDefault()
    if (!ready || current?.busy) return
    const id = ++sequence.current
    setResult({ key, busy: true })
    const next = await readBatchRoutePreview(ctx, body)
    if (id === sequence.current) setResult({ key, ...next })
  }
  return jsxs('details', { style: S.card, children: [
    jsx('summary', { style: S.cardTitle, children: 'Batch route rehearsal' }),
    jsx('p', { style: S.muted, children: 'Projection only: admission charges are simulated in listed order. Real concurrency and provider availability are not checked; nothing is reserved or dispatched.' }),
    jsx('p', { style: S.muted, children: CONTEXT_FLOOR_HELP }),
    !currentPolicy.enabled && !draft?.enabled ? jsx('p', { style: S.muted,
      children: 'The legacy policy routing field is off, so this batch preview will show refusals. To try one assignment with that field simulated on, use Route simulator → Simulate routing enabled (preview only).' }) : null,
    jsxs('form', { 'aria-label': 'Batch route rehearsal', onSubmit: previewNow, children: [
      jsx('div', { style: { display: 'grid', gap: '8px' }, children: rows.map((row, i) => jsx(BatchAssignmentFields, {
        row, position: i + 1, pin: pins[i], total: rows.length, move: (offset) => move(row.id, offset),
        change: (patch) => edit((old) => old.map((item) => item.id === row.id ? { ...item, ...patch } : item)),
        remove: () => edit((old) => old.length > 1 ? old.filter((item) => item.id !== row.id) : old),
      }, row.id)) }),
      jsxs('div', { style: { ...S.row, marginTop: '8px' }, children: [
        jsx('button', { type: 'button', style: S.btn(false), disabled: rows.length >= BATCH_LIMIT, onClick: () => {
          const row = batchAssignment(++nextRow.current)
          edit((old) => old.length < BATCH_LIMIT ? [...old, row] : old)
        }, children: 'Add assignment' }),
        jsx('button', { type: 'submit', style: S.btn(false), disabled: !ready || current?.busy,
          children: current?.busy ? 'Previewing…' : 'Preview batch' }),
        jsx('span', { style: S.muted, children: draft ? 'Compare against the valid unsaved draft.' : 'Current policy only.' }),
      ] }),
      current?.error ? jsx(Banner, { tone: 'bad', children: current.error }) : null,
      current?.preview ? jsx(BatchRouteResult, { preview: current.preview, scenarios }) : null,
    ] }),
  ] })
}

function PolicyRecoveryGuidance() {
  return jsxs('p', { style: S.sub, children: [
    'Refresh first. If the committed policy remains unreadable, run ',
    jsx('code', { children: 'hermes orchestra policy-preflight' }),
    ' from a trusted local terminal for the same in-process profile. This check does not change policy. A read error alone does not mean the policy needs a reset.',
  ] })
}

function AgentSetupGuidance() {
  return jsx(Section, { title: 'Orchestra Agent backend not found', children: jsxs('p', { style: S.sub, children: [
    'In Hermes Market → Plugins → Installed, check the Orchestra Agent contribution for this profile. ',
    jsx('strong', { children: 'Desktop: Orchestra' }),
    ' only opens this panel. If the Agent switch timed out, verify whether it finished before toggling again. ',
    'After the Agent contribution is enabled and loaded, select Retry. Leave the current delegation backend unchanged.',
  ] }) })
}

// The Hermes plugin host returns this specific 404 when the backend is not mounted.
// A generic 404 is not enough to distinguish setup from a broken endpoint.
function agentBackendNotFound(error) {
  return /^(?:Error invoking remote method 'hermes:api': Error: )?404:\s*\{\s*"detail"\s*:\s*"Plugin not found"\s*\}$/.test(error)
}

const SETTINGS_LINE = { ...S.muted, minWidth: 0, overflow: 'hidden', textOverflow: 'ellipsis', whiteSpace: 'nowrap', lineHeight: '18px' }

function DisabledPolicyDownload({ state }) {
  if (!state.overview) return null
  const { revision, policy } = state.overview
  const copy = coercePolicy(policy)
  if (!copy) return null
  const json = JSON.stringify({ ...copy, enabled: false }) + '\n'
  const oversized = new TextEncoder().encode(json).length > 65_536
  const available = !state.refreshing && !state.saving && !state.savedUnverified && !state.policyReadFailed && !oversized
  const label = 'Download disabled policy JSON'
  const caption = available
    ? `Saved revision ${revision}: download copy clears the legacy routing field (saved field is ${copy.enabled ? 'on' : 'off'}). For review or migration import, not a database backup.`
    : oversized ? 'The saved policy exceeds the 64 KiB download limit.' : 'Download paused until the saved policy is verified.'
  const controlStyle = { ...S.btn(false), textDecoration: 'none', justifySelf: 'start' }
  return jsxs('div', { 'data-policy-download': '', style: { display: 'grid', gap: '4px', minWidth: 0 }, children: [
    available ? jsx('a', { href: `data:application/json;charset=utf-8,${encodeURIComponent(json)}`,
      download: `orchestra-disabled-policy-r${revision}.json`, style: controlStyle, children: label })
      : jsx('span', { 'aria-disabled': true, style: { ...controlStyle, opacity: 0.65, cursor: 'default' }, children: label }),
    jsx('span', { style: { ...SETTINGS_LINE, display: 'block', whiteSpace: 'normal', height: '54px', overflowY: 'auto' }, title: caption, children: caption }),
  ] })
}

export const ALIAS_COLUMNS = Object.freeze(['Alias', 'Provider', 'Model', 'Context', 'IQ', 'Speed', 'Parallel', 'Effort', 'Vision', 'Judge Only', 'Status', 'Actions'])
export const ALIAS_WIDTHS = Object.freeze(['9.1%', '12.24%', '20.02%', '5.75%', '4.83%', '4.83%', '4.83%', '8.25%', '5.1%', '6.55%', '8%', '10.5%'])
export const ALIAS_ALIGN = Object.freeze({
  Alias: 'left', Provider: 'left', Model: 'left', Context: 'center', IQ: 'center', Speed: 'center',
  Parallel: 'center', Effort: 'center', Vision: 'center', 'Judge Only': 'center', Status: 'center', Actions: 'right',
})
const ALIAS_COMPACT_HEADER_SIZE = Object.freeze({ Context: '1.53cqw', Speed: '1.56cqw', Parallel: '1.38cqw', 'Judge Only': '1.24cqw' })
const ALIAS_CONTEXT_INSET = { paddingInlineStart: 'clamp(0px, 1.2cqw - 7px, 4px)' }
// Bias Status toward the right-aligned Actions on wide tables, without taking room from its label on narrow tables.
const ALIAS_STATUS_INSET = { paddingInlineStart: 'max(0px, 8cqw - 51px)' }
const ALIAS_CELL = { ...S.td, padding: '3px 0', verticalAlign: 'middle', overflowWrap: 'normal', wordBreak: 'normal', whiteSpace: 'nowrap', minWidth: 0 }
const ALIAS_MODEL_CELL = { ...ALIAS_CELL, padding: '3px 1.3px' }
const ALIAS_STATUS_CELL = { ...ALIAS_CELL, ...ALIAS_STATUS_INSET, textAlign: 'center' }
const ALIAS_FIELD = { ...S.input, width: '100%', minWidth: 0, flexShrink: 0, boxSizing: 'border-box', padding: '3px 1px', fontSize: 'clamp(8.5px, 1.8vw, 11.5px)', height: '25px' }
const ALIAS_MONO_FIELD = { ...ALIAS_FIELD, ...S.mono, fontSize: 'clamp(8.5px, 1.8vw, 11.5px)' }
const ALIAS_TEXT_FIELD = { ...ALIAS_MONO_FIELD, paddingInline: 'clamp(4px, 0.65vw, 8px)' }
// A full-value preview sits above its own field, never over that row's click targets.
const ALIAS_PREVIEW_CSS = `
  .orchestra-alias-preview { display: none }
  @container (max-width: 560px) {
    .orchestra-alias-text > input:focus + .orchestra-alias-preview { display: block }
  }
`
const ALIAS_PREVIEW_WIDTHS = ALIAS_WIDTHS.slice(0, 3).map((_, column) =>
  `calc(100cqw - ${ALIAS_WIDTHS.slice(0, column).map((width) => width.replace('%', 'cqw')).join(' - ') || '0px'} - 8px)`)
const ALIAS_VALUE_FIELD = { ...ALIAS_MONO_FIELD, width: 'calc(100% - 2px)', maxWidth: '34px', minWidth: 0, display: 'block', margin: '0 auto', padding: '3px 0', textAlign: 'center', fontSize: 'clamp(7.5px, 1.55vw, 11.5px)', boxSizing: 'border-box' }
const ALIAS_BUTTON = { ...S.btn(false), padding: '3px 2px', fontSize: 'clamp(7.5px, 1.5vw, 10.5px)', lineHeight: '1.3', whiteSpace: 'nowrap', maxWidth: '100%' }
const ALIAS_SQUARE = { ...S.btn(false), width: 'min(20px, (100% - 4px) / 3)', aspectRatio: '1', minWidth: 0, minHeight: 0, padding: 0, display: 'inline-flex', alignItems: 'center', justifyContent: 'center', lineHeight: 1, fontSize: '10px', borderRadius: '5px', boxSizing: 'border-box' }
const ALIAS_PILL = (tone) => ({ ...S.pill(tone), appearance: 'none', backgroundColor: 'transparent', cursor: 'pointer',
  justifyContent: 'center', width: 'auto', boxSizing: 'border-box', padding: '3px clamp(2px, 0.38vw, 5px)',
  fontSize: 'clamp(6.8px, min(1.55vw, 1.78cqw), 11px)', fontWeight: 550, whiteSpace: 'nowrap', maxWidth: '100%', lineHeight: 1.3 })
const ALIAS_EFFORT = { ...ALIAS_PILL(), backgroundColor: 'rgba(148, 163, 184, 0.08)' }
const ALIAS_STATUS = (enabled) => ({
  ...ALIAS_PILL(enabled ? 'ok' : undefined),
  borderColor: enabled ? T.ok : T.border,
  ...(enabled ? { backgroundColor: 'rgba(34, 197, 94, 0.16)' } : {}),
})
const RATING_RULES = Object.freeze({
  intelligence: ['IQ', 0, 999], speed: ['Speed', 0, 999],
  parallel: ['Parallel', 0, 999], request_limit: ['Admission limit', 0, 1000000],
  context_tokens: ['Context tokens', 1024, 10000000], window_seconds: ['Window in seconds', 60, 2678400],
})

function ratingDisplay(alias, field) {
  const value = alias[field]
  if (isInt(value, 0, 999)) return String(value)
  const legacy = field === 'intelligence' ? LEGACY_INTELLIGENCE : LEGACY_SPEED
  return has(legacy, value) ? String(legacy[value]) : ''
}

function ratingLabel(alias, field) {
  const value = alias[field]
  if (isInt(value, 0, 999)) return String(value)
  return has(INTAKE_RATINGS[field], value) ? String(value) : 'unrated'
}

function contextCell(label, tokens) {
  return jsx('td', {
    'aria-label': label, style: { ...ALIAS_CELL, ...S.mono, ...ALIAS_CONTEXT_INSET, textAlign: 'center', fontSize: 'clamp(6.8px, min(1.65vw, 1.8cqw), 11px)' },
    title: tokens ? `${tokens.toLocaleString('en-US')} tokens reported by Hermes` : 'Hermes has no confirmed context window for this provider and model',
    children: contextDisplay(tokens),
  }, 'context')
}

export function ProjectsDirectoryField({ state, dispatch, onSave }) {
  const projects = state.projects ?? EMPTY_PROJECTS
  const busy = projects.loading || projects.saving
  const canSave = Boolean(onSave) && !busy && projects.text.trim().length > 0 && projects.text !== projects.directory
  const errorId = 'orchestra-projects-error'
  return jsx(Section, {
    title: 'Projects directory',
    note: 'Host path that only applies to new projects created by Orchestra; existing projects and chat workspaces keep their own paths. Saved per Hermes profile and independent of routing.',
    children: jsxs('div', { style: { display: 'grid', gap: '8px', minWidth: 0 }, children: [
      jsxs('label', { style: { display: 'grid', gap: '4px', minWidth: 0 }, children: [
        jsx('span', { style: S.muted, children: 'Projects directory' }),
        jsx('input', {
          type: 'text', 'aria-label': 'Projects directory', value: projects.text, disabled: busy,
          spellCheck: false, autoComplete: 'off', maxLength: PROJECTS_PATH_LIMIT, title: projects.text || undefined,
          placeholder: 'Absolute path on the Hermes host',
          'aria-describedby': projects.error ? errorId : 'orchestra-projects-note',
          style: { ...S.input, ...S.mono, width: 'min(100%, 34rem)', boxSizing: 'border-box' },
          onChange: (event) => dispatch({ type: 'projects/edit', value: event.target.value }),
        }),
      ] }),
      projects.directory ? jsxs('p', { style: { ...S.muted, margin: 0, overflowWrap: 'anywhere' }, children: [
        'Effective directory: ', jsx('code', { style: S.mono, children: projects.directory }),
      ] }) : null,
      projects.loading ? jsx('p', { style: S.muted, role: 'status', children: 'Loading projects directory…' }) : null,
      projects.error ? jsx('p', { id: errorId, role: 'alert', style: S.error, children: projects.error }) : null,
      projects.saved && !projects.error ? jsx('p', { style: S.muted, role: 'status', children: 'Saved and verified.' }) : null,
      jsx('div', { style: S.row, children: jsx('button', { type: 'button', style: S.btn(true), disabled: !canSave,
        onClick: onSave, children: projects.saving ? 'Saving…' : 'Save projects directory' }) }),
      jsx('p', { id: 'orchestra-projects-note', style: S.muted,
        children: 'Use an absolute path on the Hermes host. Saving does not create the folder.' }),
    ] }),
  })
}

function AliasSetup({ state, dispatch, ctx, saveProjectsNow }) {
  const { draft } = state
  const entries = Object.entries(draft?.aliases ?? {})
  const locked = !routingDraftEditable(state)
  const slotMode = usesHermesParallel(state.overview)
  const canSetSlots = state.overview?.delegation?.session_slots === true
  const slotField = slotMode ? 'parallel' : 'request_limit'
  const catalog = state.overview?.modelCatalogAvailable ? state.overview.modelCatalog : {}
  const catalogReady = Boolean(state.overview?.modelCatalogAvailable)
  const error = (message = '') => dispatch({ type: 'alias-draft/error', error: message })
  const draftOf = (name, field) => state.aliasDrafts[`${name}:${field}`]
  const setDraft = (name, field, value) => dispatch({ type: 'alias-draft/set', name, field, value })
  const clearDraft = (name, field) => dispatch({ type: 'alias-draft/clear', name, field })
  const setAdd = (field, value) => dispatch({ type: 'alias-draft/add', field, value })
  const edit = (name, field, value) => dispatch({ type: 'alias/edit', name, field, value })
  const ruleError = (field, label, min, max) => `${label} must be a whole number from ${min} to ${max}.`

  function requestModelMetadata(provider, model) {
    if (!catalogReady || !ctx) return
    const p = String(provider ?? '').trim(), m = String(model ?? '').trim()
    if (!pinnedIdentifier(p, PROVIDER) || !pinnedIdentifier(m, MODEL) || has(catalog, catalogKey(p, m))) return
    void readModelCatalog(ctx, p, m).then((result) => {
      if (result.ok) dispatch({ type: 'alias-catalog/merge', key: result.key, entry: result.entry })
    })
  }

  function commitRename(key) {
    const raw = draftOf(key, 'name')
    if (raw === undefined) return
    const to = raw.trim()
    if (!identifier(to, ALIAS_NAME)) return error('Use a lowercase alias ID of up to 48 characters.')
    if (to !== key && has(draft.aliases, to)) return error('This alias already exists.')
    if (to === key) { clearDraft(key, 'name'); return error('') }
    dispatch({ type: 'alias/rename', name: key, to })
  }

  function commitSetModel(key, alias) {
    const provider = String(draftOf(key, 'provider') ?? alias.provider ?? '').trim()
    const model = String(draftOf(key, 'model') ?? alias.model ?? '').trim()
    if (!pinnedIdentifier(provider, PROVIDER)) return error('Use a provider ID, not a URL or credential.')
    if (!pinnedIdentifier(model, MODEL)) return error('Use a model ID, not a URL or credential.')
    if (provider === alias.provider && model === alias.model) { clearDraft(key, 'provider'); clearDraft(key, 'model'); return error('') }
    dispatch({ type: 'alias/set-model', name: key, provider, model })
    requestModelMetadata(provider, model)
  }

  function commitNumber(key, field) {
    const raw = draftOf(key, field)
    if (raw === undefined) return
    const [label, min, max] = RATING_RULES[field]
    const text = String(raw).trim()
    if (text === '' && RATING_FIELDS.includes(field)) {
      dispatch({ type: 'alias/edit', name: key, field, value: null })
      return error('')
    }
    if (!/^\d+$/.test(text)) return error(ruleError(field, label, min, max))
    const value = Number(text)
    if (!isInt(value, min, max)) return error(ruleError(field, label, min, max))
    edit(key, field, value)
  }

  function commitDescription(key, alias) {
    const raw = draftOf(key, 'description')
    if (raw === undefined) return
    const value = raw.trim()
    if (value.length > 400 || value.includes('\u0000')) return error('Descriptions are trimmed text of at most 400 characters.')
    if (value === (alias.description ?? '')) { clearDraft(key, 'description'); return error('') }
    edit(key, 'description', value)
  }

  function cycle(key, alias, field, options) {
    const index = options.indexOf(alias[field] ?? null)
    edit(key, field, options[(index + 1 + options.length) % options.length])
  }

  function addAlias() {
    const add = state.aliasAdd
    const name = add.name.trim()
    if (!identifier(name, ALIAS_NAME)) return error('Use a lowercase alias ID of up to 48 characters.')
    if (has(draft.aliases, name)) return error('This alias already exists.')
    if (entries.length >= 48) return error('Configure at most 48 aliases.')
    const provider = add.provider.trim(), model = add.model.trim()
    if (!pinnedIdentifier(provider, PROVIDER)) return error('Use a provider ID, not a URL or credential.')
    if (!pinnedIdentifier(model, MODEL)) return error('Use a model ID, not a URL or credential.')
    const ratings = {}
    for (const field of RATING_FIELDS) {
      const raw = String(add[field]).trim()
      const [, min, max] = RATING_RULES[field]
      if (!/^\d+$/.test(raw) || !isInt(Number(raw), min, max)) return error(ruleError(field, RATING_RULES[field][0], min, max))
      ratings[field] = Number(raw)
    }
    const metadata = metadataFor(catalog, provider, model)
    dispatch({ type: 'alias/add', name, alias: {
      provider, model, vision: typeof metadata?.vision === 'boolean' ? metadata.vision : add.vision, ...ratings, description: '',
      ...(add.judge_only ? { judge_only: true } : {}),
      context_tokens: isInt(metadata?.context_tokens, 1024, 10000000) ? metadata.context_tokens : NEW_ALIAS.context_tokens,
      reasoning_effort: initialEffort(thinkingOptions(metadata)), enabled: false, availability: 'configured', request_limit: 0,
      window_seconds: NEW_ALIAS.window_seconds,
    } })
    requestModelMetadata(provider, model)
  }

  const input = (column, label, value, change, attributes = {}, key = undefined) => jsxs('div', {
    className: 'orchestra-alias-text', style: { position: 'relative', minWidth: 0 }, children: [
      jsx('input', {
        type: 'text', 'aria-label': label, value, title: value || undefined, disabled: locked, spellCheck: false, autoComplete: 'off',
        style: ALIAS_TEXT_FIELD, ...attributes, onChange: (event) => change(event.target.value),
      }),
      value ? jsx('span', {
        className: 'orchestra-alias-preview', 'aria-hidden': true, 'aria-label': `${label} full value`,
        style: {
          ...S.mono, position: 'absolute', insetInlineStart: 0, bottom: '100%', zIndex: 2, pointerEvents: 'none',
          boxSizing: 'border-box', width: 'max-content', maxWidth: ALIAS_PREVIEW_WIDTHS[column],
          backgroundColor: S.input.backgroundColor, color: T.text, border: `1px solid ${T.border}`, borderRadius: '5px', padding: '3px 6px',
          whiteSpace: 'normal', overflowWrap: 'anywhere', fontSize: '11px',
        },
        children: value,
      }) : null,
    ],
  }, key)
  const numInput = (label, value, field, change, commit, attributes = {}) => jsx('input', {
    type: 'text', inputMode: 'numeric', pattern: '[0-9]{0,3}', maxLength: 3,
    'aria-label': label, value, disabled: locked, spellCheck: false, autoComplete: 'off',
    style: ALIAS_VALUE_FIELD, ...attributes,
    onChange: (event) => change(event.target.value),
    onBlur: () => commit(),
    onKeyDown: (event) => {
      if (event.nativeEvent?.isComposing) return
      if (event.key === 'Enter') { event.preventDefault(); commit() }
    },
  })
  const keyDown = (commit) => (event) => {
    if (event.nativeEvent?.isComposing) return
    if (event.key === 'Enter') { event.preventDefault(); commit() }
    if (event.key === 'Escape') { event.preventDefault(); error('') }
  }

  function renderRow(key, alias, index) {
    const nameDraft = draftOf(key, 'name')
    const aliasName = nameDraft ?? key
    const providerDraft = draftOf(key, 'provider') ?? alias.provider ?? ''
    const modelDraft = draftOf(key, 'model') ?? alias.model ?? ''
    const metadata = metadataFor(catalog, alias.provider, alias.model)
    const contextTokens = isInt(metadata?.context_tokens, 1024, 10000000) ? metadata.context_tokens : null
    const visionKnown = metadata !== null && typeof metadata.vision === 'boolean'
    const visionChecked = visionKnown ? metadata.vision : Boolean(alias.vision)
    const visionTitle = visionKnown
      ? `Vision ${metadata.vision ? 'is available' : 'is unavailable'} upstream; this checkbox is fixed.`
      : 'Vision is unknown upstream; tick only when vision support is confirmed.'
    const options = thinkingOptions(metadata)
    const thinking = alias.reasoning_effort ?? null
    const enabled = Boolean(alias.enabled) && alias.availability === 'configured'
    const committedAlias = state.overview?.policy.aliases[key]
    const offline = !state.savedUnverified && !state.policyReadFailed && committedAlias?.provider === alias.provider
      && providerOffline(state.overview, state.providerHealth, alias)
    const statusLabel = offline ? 'Offline' : enabled ? 'enabled' : 'disabled'
    const thinkingLabel = thinking ?? (options.length ? 'Set' : '—')
    const unavailable = thinking !== null && (metadata?.reasoning === false
      || (Array.isArray(metadata?.reasoning_efforts) && !options.includes(thinking)))
    const effortNotice = unavailable ? 'Saved effort is not advertised for this model. '
      : thinking === null && options.length ? 'No effort saved. ' : ''
    const thinkingTitle = effortNotice + (options.length ? `Click to cycle: ${options.join(', ')}`
      : 'No effort levels are reported for this provider and model.')
    return [jsxs('tr', { 'data-orchestra-alias': key, children: [
      jsx('td', { style: ALIAS_CELL, children: input(0, `${key} alias ID`, aliasName, (value) => setDraft(key, 'name', value), {
        maxLength: 48, onKeyDown: keyDown(() => commitRename(key)), onBlur: () => commitRename(key),
      }, 'input') }, 'name'),
      jsx('td', { style: ALIAS_CELL, children: input(1, `${key} provider`, providerDraft, (value) => setDraft(key, 'provider', value), {
        maxLength: 192, onKeyDown: keyDown(() => commitSetModel(key, alias)), onBlur: () => commitSetModel(key, alias),
      }) }, 'provider'),
      jsx('td', { style: ALIAS_MODEL_CELL, children: input(2, `${key} model`, modelDraft, (value) => setDraft(key, 'model', value), {
        maxLength: 192, onKeyDown: keyDown(() => commitSetModel(key, alias)), onBlur: () => commitSetModel(key, alias),
      }, 'input') }, 'model'),
      contextCell(`${key} context`, contextTokens),
      jsx('td', { style: { ...ALIAS_CELL, textAlign: 'center' }, children: numInput(`${key} IQ`, draftOf(key, 'intelligence') ?? ratingDisplay(alias, 'intelligence'),
        'intelligence', (value) => setDraft(key, 'intelligence', value), () => commitNumber(key, 'intelligence'),
        { placeholder: '—', title: 'IQ value; higher is more capable. The main model weighs this with the description.' }) }, 'intelligence'),
      jsx('td', { style: { ...ALIAS_CELL, textAlign: 'center' }, children: numInput(`${key} speed`, draftOf(key, 'speed') ?? ratingDisplay(alias, 'speed'),
        'speed', (value) => setDraft(key, 'speed', value), () => commitNumber(key, 'speed'),
        { placeholder: '—', title: 'Speed value; higher is faster. The main model weighs this with the description.' }) }, 'speed'),
      jsx('td', { style: { ...ALIAS_CELL, textAlign: 'center' }, children: numInput(`${key} parallel`, draftOf(key, slotField) ?? String(alias[slotField] ?? (slotMode ? '—' : 0)),
        slotField, (value) => setDraft(key, slotField, value), () => commitNumber(key, slotField), {
          disabled: locked || (slotMode && !canSetSlots),
          title: !slotMode ? 'Legacy rolling admission limit (0 = unlimited).'
            : canSetSlots ? 'Simultaneous worker limit for this alias in one Hermes session (0 = session total only).'
              : 'Alias worker limits require a Hermes host with session slots.',
        }) }, 'parallel'),
      jsx('td', { style: { ...ALIAS_CELL, textAlign: 'center' }, children: jsx('button', {
        type: 'button', 'aria-label': `${key} effort: ${thinkingLabel}`, disabled: locked || !options.length, title: thinkingTitle,
        style: ALIAS_EFFORT, onClick: () => options.length && cycle(key, alias, 'reasoning_effort', options),
        children: thinkingLabel,
      }) }, 'thinking'),
      jsx('td', { style: { ...ALIAS_CELL, textAlign: 'center' }, children: jsx('input', {
        type: 'checkbox', 'aria-label': `${key} vision`, checked: visionChecked, disabled: locked || visionKnown,
        title: visionTitle, style: { margin: 0, verticalAlign: 'middle' },
        onChange: (event) => edit(key, 'vision', event.target.checked),
      }) }, 'vision'),
      jsx('td', { style: { ...ALIAS_CELL, textAlign: 'center' }, children: jsx('input', {
        type: 'checkbox', 'aria-label': `${key} judge only`, checked: alias.judge_only === true, disabled: locked,
        title: 'Reserve this alias for judging; it cannot run subagents.', style: { margin: 0, verticalAlign: 'middle' },
        onChange: (event) => edit(key, 'judge_only', event.target.checked),
      }) }, 'judge-only'),
      jsx('td', { style: ALIAS_STATUS_CELL, children: jsx('button', {
        type: 'button', 'aria-label': `${key} status: ${statusLabel}`, disabled: locked || offline,
        title: offline ? 'Hermes confirmed that this provider is offline' : enabled ? 'Enabled; click to disable this route' : 'Disabled; click to enable this route',
        style: { ...ALIAS_STATUS(enabled && !offline), opacity: locked && !offline ? 0.55 : 1 },
        onClick: offline ? undefined : () => edit(key, 'enabled', !enabled), children: statusLabel,
      }) }, 'status'),
      jsx('td', { style: { ...ALIAS_CELL, textAlign: 'right' }, children: jsx('div', { style: { display: 'flex', gap: '2px', alignItems: 'center', justifyContent: 'flex-end', flexWrap: 'nowrap', width: '100%', minWidth: 0 }, children: [
        jsx('button', { type: 'button', 'aria-label': `Move ${key} up`, title: index === 0 ? 'Already first' : 'Move this alias up one row', disabled: locked || index === 0, onClick: () => dispatch({ type: 'alias/move', name: key, delta: -1 }), style: { ...ALIAS_SQUARE, opacity: index === 0 ? 0.35 : 1 }, children: '↑' }, 'up'),
        jsx('button', { type: 'button', 'aria-label': `Move ${key} down`, title: index === entries.length - 1 ? 'Already last' : 'Move this alias down one row', disabled: locked || index === entries.length - 1, onClick: () => dispatch({ type: 'alias/move', name: key, delta: 1 }), style: { ...ALIAS_SQUARE, opacity: index === entries.length - 1 ? 0.35 : 1 }, children: '↓' }, 'down'),
        jsx('button', { type: 'button', 'aria-label': `Remove ${key}`, title: 'Remove this alias', disabled: locked, style: { ...ALIAS_SQUARE, borderColor: T.bad, color: T.bad }, onClick: () => dispatch({ type: 'alias/remove', name: key }), children: '×' }, 'remove'),
      ] }) }, 'actions'),
    ] }, key)]
  }

  const add = state.aliasAdd
  const addProvider = add.provider.trim(), addModel = add.model.trim()
  const addMetadata = metadataFor(catalog, addProvider, addModel)
  const addEffort = initialEffort(thinkingOptions(addMetadata))
  const addContextTokens = isInt(addMetadata?.context_tokens, 1024, 10000000) ? addMetadata.context_tokens : null
  const addVisionKnown = addMetadata !== null && typeof addMetadata.vision === 'boolean'
  const addVision = addVisionKnown ? addMetadata.vision : Boolean(add.vision)
  const addVisionTitle = addVisionKnown
    ? `Vision ${addMetadata.vision ? 'is available' : 'is unavailable'} upstream; this checkbox is fixed.`
    : 'Vision is unknown upstream; tick only when vision support is confirmed.'
  const addRow = jsxs('tr', { children: [
    jsx('td', { style: ALIAS_CELL, children: input(0, 'New alias ID', add.name, (value) => setAdd('name', value), {
      placeholder: 'alias ID', maxLength: 48, onKeyDown: keyDown(addAlias),
    }) }, 'name'),
    jsx('td', { style: ALIAS_CELL, children: input(1, 'New alias provider', add.provider, (value) => setAdd('provider', value), {
      placeholder: 'provider ID', maxLength: 192, onKeyDown: keyDown(addAlias),
      onBlur: () => requestModelMetadata(addProvider, addModel),
    }) }, 'provider'),
    jsx('td', { style: ALIAS_MODEL_CELL, children: input(2, 'New alias model', add.model, (value) => setAdd('model', value), {
      placeholder: 'model ID', maxLength: 192, onKeyDown: keyDown(addAlias),
      onBlur: () => requestModelMetadata(addProvider, addModel),
    }) }, 'model'),
    contextCell('New alias context', addContextTokens),
    jsx('td', { style: { ...ALIAS_CELL, textAlign: 'center' }, children: jsx('input', {
      type: 'text', inputMode: 'numeric', pattern: '[0-9]{0,3}', maxLength: 3, 'aria-label': 'New alias IQ',
      value: add.intelligence, disabled: locked, spellCheck: false, autoComplete: 'off', style: ALIAS_VALUE_FIELD,
      onChange: (event) => setAdd('intelligence', event.target.value),
      onKeyDown: keyDown(addAlias),
    }) }, 'intelligence'),
    jsx('td', { style: { ...ALIAS_CELL, textAlign: 'center' }, children: jsx('input', {
      type: 'text', inputMode: 'numeric', pattern: '[0-9]{0,3}', maxLength: 3, 'aria-label': 'New alias speed',
      value: add.speed, disabled: locked, spellCheck: false, autoComplete: 'off', style: ALIAS_VALUE_FIELD,
      onChange: (event) => setAdd('speed', event.target.value),
      onKeyDown: keyDown(addAlias),
    }) }, 'speed'),
    jsx('td', { style: { ...ALIAS_CELL, ...S.muted, textAlign: 'center', ...S.mono }, children: '0' }, 'parallel'),
    jsx('td', { style: { ...ALIAS_CELL, textAlign: 'center' }, children: jsx('button', {
      type: 'button', 'aria-label': `New alias effort: ${addEffort ?? '—'}`,
      title: addEffort === null ? 'No effort levels are reported for this provider and model.' : 'Initial advertised effort. Change it after adding the alias.',
      disabled: true, style: { ...ALIAS_EFFORT, opacity: 0.55, cursor: 'default' },
      children: addEffort ?? '—',
    }) }, 'thinking'),
    jsx('td', { style: { ...ALIAS_CELL, textAlign: 'center' }, children: jsx('input', {
      type: 'checkbox', 'aria-label': 'New alias vision', checked: addVision, disabled: locked || addVisionKnown,
      title: addVisionTitle, style: { margin: 0, verticalAlign: 'middle' }, onChange: (event) => setAdd('vision', event.target.checked),
    }) }, 'vision'),
    jsx('td', { style: { ...ALIAS_CELL, textAlign: 'center' }, children: jsx('input', {
      type: 'checkbox', 'aria-label': 'New alias judge only', checked: add.judge_only, disabled: locked,
      title: 'Reserve this alias for judging; it cannot run subagents.', style: { margin: 0, verticalAlign: 'middle' },
      onChange: (event) => setAdd('judge_only', event.target.checked),
    }) }, 'judge-only'),
    jsx('td', { style: ALIAS_STATUS_CELL, children: jsx('button', {
      type: 'button', 'aria-label': 'New alias status: disabled', disabled: true, style: { ...ALIAS_STATUS(false), opacity: 0.7 },
      children: 'disabled',
    }) }, 'status'),
    jsx('td', { style: { ...ALIAS_CELL, textAlign: 'right' }, children: jsx('div', { style: { display: 'flex', justifyContent: 'flex-end', alignItems: 'center', width: '100%', minWidth: 0 }, children: jsx('button', {
      type: 'button', 'aria-label': 'Add alias', disabled: locked, style: ALIAS_BUTTON, onClick: addAlias, children: 'Add alias',
    }) }) }, 'actions'),
  ] })

  const descriptions = entries.map(([key, alias]) => {
    const value = draftOf(key, 'description') ?? alias.description ?? ''
    return jsxs('label', { style: { display: 'grid', gridTemplateColumns: 'clamp(78px, 18%, 140px) minmax(0, 1fr)', alignItems: 'center', gap: '10px' }, children: [
      jsx('code', { title: key, style: { ...S.mono, minWidth: 0, overflow: 'hidden', textOverflow: 'ellipsis', whiteSpace: 'nowrap' }, children: key }),
      jsx('textarea', {
        'aria-label': `${key} description`, value, rows: 2, maxLength: 400, disabled: locked,
        placeholder: 'Describe when the main model should pick this alias…',
        style: { backgroundColor: 'var(--background, #111)', color: T.text, border: `1px solid ${T.border}`, borderRadius: '7px',
          padding: '8px 10px', fontSize: '12px', width: '100%', boxSizing: 'border-box', resize: 'vertical', minHeight: '56px' },
        onChange: (event) => setDraft(key, 'description', event.target.value),
        onBlur: () => commitDescription(key, alias),
      }),
    ] }, key)
  })

  return jsxs('div', { style: { display: 'grid', gap: '12px', minWidth: 0 }, children: [
    jsx(ProjectsDirectoryField, { state, dispatch, onSave: saveProjectsNow }),
    jsx(Section, {
      title: 'Model aliases',
      children: jsxs('div', { style: { display: 'flex', flexDirection: 'column', gap: '10px', minWidth: 0 }, children: [
      jsx('style', { children: ALIAS_PREVIEW_CSS }),
      jsx('div', { role: 'region', 'aria-label': 'Model aliases', style: { overflow: 'visible', minWidth: 0, containerType: 'inline-size' },
        children: jsxs('table', { 'aria-label': 'Editable model aliases', style: { ...S.table, tableLayout: 'fixed', width: '100%', maxWidth: '100%' }, children: [
          jsx('colgroup', { children: ALIAS_WIDTHS.map((width, index) => jsx('col', { style: { width } }, ALIAS_COLUMNS[index])) }),
          jsx('thead', { children: jsx('tr', { children: ALIAS_COLUMNS.map((name) => jsx('th', {
            scope: 'col', style: { ...S.th, padding: name === 'Model' ? '4px 1.3px' : '4px 0', whiteSpace: 'nowrap', overflowWrap: 'normal',
              ...(name === 'Context' ? ALIAS_CONTEXT_INSET : name === 'Status' ? ALIAS_STATUS_INSET : {}),
              ...(has(ALIAS_COMPACT_HEADER_SIZE, name) ? { fontSize: `min(11px, ${ALIAS_COMPACT_HEADER_SIZE[name]})`, letterSpacing: '-0.1px' } : { fontSize: 'clamp(6.5px, 1.38vw, 11px)' }),
              lineHeight: 1.25, textAlign: ALIAS_ALIGN[name] },
            children: name,
          }, name)) }) }),
          jsx('tbody', { children: entries.flatMap(([key, alias], index) => renderRow(key, alias, index)) }),
          jsx('tfoot', { children: addRow }),
        ] }),
      }),
      state.aliasError ? jsx('p', { role: 'alert', style: S.error, children: state.aliasError }) : null,
      jsxs('div', { 'aria-label': 'Alias descriptions', style: { display: 'grid', gap: '8px', minWidth: 0, marginTop: '4px' }, children: [
        jsxs('div', { style: { ...S.row, ...S.spacer, flexWrap: 'nowrap' }, children: [
          jsx('h3', { style: { margin: 0, fontSize: '13px', flexShrink: 0 }, children: 'Alias descriptions' }),
          jsx('p', { style: { ...S.muted, margin: 0, textAlign: 'right' }, children: 'Tell the main model when to use each alias.' }),
        ] }),
        descriptions.length ? descriptions : jsx('p', { style: S.muted, children: 'Add an alias to describe when the main model should pick it.' }),
        ] }),
      ] }),
    }),
  ] })
}

function WorkflowJudgeSettings({ policy, dispatch, locked }) {
  if (!policy) return null
  const review = { ...REVIEW_DEFAULTS, ...policy.review }
  const set = (field, value) => dispatch({ type: 'draft/review', field, value, autosave: true })
  const option = (value, label, disabled = false) => jsx('option', { value, disabled, style: S.option, children: label }, value)
  const select = (label, field, choices) => jsxs('label', { style: { display: 'grid', gap: '4px', minWidth: 0 }, children: [
    jsx('span', { style: S.muted, children: label }),
    jsx('select', { 'aria-label': label, style: { ...S.input, width: '100%' }, disabled: locked,
      value: review[field] ?? '', onChange: (event) => set(field, event.target.value || null), children: choices }),
  ] }, field)
  const aliases = (field, other) => [option('', 'Not set'),
    ...(review[field] && !has(policy.aliases, review[field]) ? [option(review[field], `${review[field]} (unavailable)`)] : []),
    ...Object.entries(policy.aliases).map(([name, entry]) => option(name,
      `${name}${!entry.enabled || entry.availability !== 'configured' ? ' (unavailable)' : entry.judge_only ? ' (judge only)' : ''}`,
      name === review[other])),
  ]
  return jsx(Section, { title: 'Orchestra Workflow Judge', note: 'Reviews workflow artifacts. Separate from Hermes /goal and subagent routing.',
    children: jsxs('div', { style: { display: 'grid', gap: '8px' }, children: [
      jsx('div', { style: { display: 'grid', gap: '8px', gridTemplateColumns: 'repeat(auto-fit, minmax(min(140px, 100%), 1fr))' }, children: [
        select('Workflow Judge mode', 'mode', Object.entries(REVIEW_MODES).map(([value, label]) => option(value, label))),
        select('Workflow Judge model', 'primary_alias', aliases('primary_alias', 'fallback_alias')),
        select('Fallback judge model', 'fallback_alias', aliases('fallback_alias', 'primary_alias')),
      ] }),
      review.mode === 'required' ? jsxs('div', { style: S.row, role: 'group', 'aria-label': 'Workflows requiring a judge', children: [
        jsx('span', { style: S.muted, children: 'Required for:' }),
        ...Object.keys(WORKFLOW_CHECKS).map((workflow) => jsxs('label', { style: S.row, children: [
          jsx('input', { type: 'checkbox', checked: review.required_workflows.includes(workflow), disabled: locked,
            onChange: (event) => set('required_workflows', Object.keys(WORKFLOW_CHECKS).filter((name) =>
              name === workflow ? event.target.checked : review.required_workflows.includes(name))) }),
          workflow === 'artifact' ? 'Artifact review' : workflow[0].toUpperCase() + workflow.slice(1),
        ] }, workflow)),
      ] }) : null,
      jsx('p', { style: { ...S.muted, margin: 0 }, children: 'On demand: review runs only when requested. Required: selected workflows need a Judge pass before approval or completion; other workflows stay on demand. A pass does not replace your approval.' }),
      review.mode === 'required' && !review.required_workflows.length
        ? jsx('p', { style: S.error, role: 'alert', children: 'Select at least one workflow to save Required mode.' }) : null,
      jsx('p', { style: { ...S.muted, margin: 0 }, children: 'If neither Judge alias is available, Orchestra tries the owning chat’s main model if it can verify that route.' }),
    ] }),
  })
}

function SettingsDisclosure({ label, children }) {
  return jsxs('details', { children: [
    jsx('summary', { children: label }),
    jsx('div', { style: { height: '12rem', overflowY: 'auto', marginTop: '8px' }, children }),
  ] })
}

function commitControlProps(dispatch, key) {
  return {
    onBlur: () => dispatch({ type: 'draft/control-commit', key }),
    onKeyDown: (event) => { if (event.key === 'Enter') { event.preventDefault(); event.currentTarget.blur() } },
  }
}

function ProviderGuardSettings({ state, dispatch }) {
  const supported = state.providerHealth?.supported
  const input = providerGuardInput(state)
  const error = providerGuardProblem(input)
  if (supported !== true) return jsx(Section, { title: 'Local Provider Guard', children: jsxs('div', { style: { display: 'grid', gap: '8px' }, children: [
    jsx('p', { style: S.muted, children: supported === false
      ? 'Provider guard is not supported by this Hermes configuration.' : 'Provider guard support could not be verified.' }),
    error ? jsx('p', { id: 'orchestra-provider-guard-error', role: 'alert', style: S.error, children: error }) : null,
  ] }) })
  const disabled = !routingDraftEditable(state)
  const edit = (field, value) => dispatch({ type: 'draft/provider-guard', field, value, autosave: true })
  const control = { ...S.row, gap: '6px' }
  const checkbox = (label, key) => jsxs('label', { style: control, children: [
    jsx('input', { type: 'checkbox', 'aria-label': label, checked: input[key], disabled,
      style: { margin: 0 }, onChange: (event) => edit(key, event.target.checked) }), label,
  ] })
  return jsx(Section, { title: 'Local Provider Guard',
    note: 'Use the configured Hermes provider ID. The provider limit is separate from alias limits and the Hermes session total.',
    children: jsxs('div', { style: { display: 'grid', gap: '8px', minWidth: 0 }, children: [
      jsxs('div', { style: { ...S.row, columnGap: '12px', minWidth: 0, fontSize: '12px' }, children: [
        jsxs('label', { style: control, children: ['Hermes provider', jsx('input', { type: 'text', 'aria-label': 'Hermes provider',
          style: { ...S.input, width: 'min(100%, 8rem)', boxSizing: 'border-box' }, placeholder: 'custom:local',
          value: input.provider, disabled, maxLength: 129, spellCheck: false, autoComplete: 'off',
          'aria-describedby': error ? 'orchestra-provider-guard-error' : undefined,
          ...commitControlProps(dispatch, 'provider_guard'),
          onChange: (event) => edit('provider', event.target.value) })] }),
        jsxs('div', { style: { ...S.row, columnGap: '12px', minWidth: 0 }, role: 'group', 'aria-label': 'Provider limits', children: [
          checkbox('Check availability', 'check_availability'), checkbox('Limit distinct models', 'limit_enabled'),
          jsxs('label', { style: control, children: ['Provider model limit', jsx('input', { type: 'text', inputMode: 'numeric',
            'aria-label': 'Provider model limit', style: { ...S.input, width: '7ch', boxSizing: 'content-box' },
            value: input.limit, disabled: disabled || !input.limit_enabled,
            'aria-describedby': error ? 'orchestra-provider-guard-error' : undefined,
            ...commitControlProps(dispatch, 'provider_guard'),
            onChange: (event) => edit('limit', event.target.value) })] }),
        ] }),
      ] }),
      error ? jsx('p', { id: 'orchestra-provider-guard-error', role: 'alert', style: S.error, children: error }) : null,
    ] }) })
}

export function SettingsView({ state, dispatch, saveNow, refreshNow, ctx, saveProjectsNow }) {
  const policy = state.draft
  const stale = isStale(state)
  const nums = numberProblem(state)
  const jsonFresh = !state.jsonError
  const guardProblem = providerGuardProblem(providerGuardInput(state))
  const saveDisabled = !state.jsonEditing || !canSave(state)
  const locked = state.saving || state.savedUnverified
  const structuredLocked = !routingDraftEditable(state)
  const canDiscard = (hasDraftEdits(state) || state.jsonEditing) && !state.saving && !state.refreshing
    && (!state.savedUnverified || state.pendingSave?.conflict)
  const draftStatus = !stale && !locked && hasDraftEdits(state)
  const savedStatus = settingsStatus(state)
  const status = savedStatus !== 'Matches server' ? savedStatus
    : draftStatus ? 'Unsaved draft' : state.message?.kind === 'ok' ? state.message.text : savedStatus
  const statusTitle = draftStatus ? 'Unsaved draft. Switching Orchestra tabs keeps your edits without changing the saved policy.' : status
  const reviewDraft = state.aliasSavePending ? aliasResidualDraft(policy, state.overview?.policy) : policy
  const changes = !state.jsonError && state.overview ? policyChangeSummary(state.overview.policy, reviewDraft) : null
  const savedPolicyEvents = (state.overview?.events || []).filter((event) => event.kind === 'policy_saved').slice(0, 5)
  const committed = state.overview
  const hermesParallel = usesHermesParallel(committed)
  const savedParallel = !hermesParallel && committed && !state.savedUnverified && state.parallelText.trim() !== String(committed.policy.max_parallel)
  const savedBrief = committed && !state.savedUnverified && state.briefText.trim() !== String(committed.policy.max_brief_bytes)
  const previewProps = ctx && state.overview ? { ctx, revision: state.overview.revision,
    generation: state.previewGeneration,
    currentPolicy: state.overview.policy, draft: state.dirty && jsonFresh ? policy : null,
    locked: locked || state.refreshing || state.policyReadFailed || Boolean(state.aliasEditor) || !jsonFresh || Boolean(nums) || stale } : null
  return jsxs('div', { style: { display: 'flex', flexDirection: 'column', gap: '12px' }, children: [
    jsx(Section, {
      title: 'Everyday controls',
      children: jsxs('div', { style: { display: 'flex', flexDirection: 'column', gap: '10px' }, children: [
        jsx('p', { style: { ...S.muted, margin: 0 }, children: 'Chat routing is on by default; the structured workflow is off. Use /orchestra routing on or /orchestra routing off in chat; off pauses new Orchestra delegations without switching backends or stopping running workers. /orchestra routing status reports this chat and /orchestra routing reset returns it to on.' }),
        jsxs('div', { style: S.row, children: [
          jsxs('div', { children: [
            hermesParallel ? jsxs('div', { style: S.row, children: [
              jsx('span', { style: { color: T.muted }, children: TASK_CAP_LABEL }),
              jsx('output', { 'aria-label': TASK_CAP_LABEL, 'aria-describedby': 'orchestra-task-cap-help', style: S.mono, children: sessionParallelDisplay(committed) }),
            ] }) : jsxs('label', { style: S.row, children: [
              jsx('span', { style: { color: T.muted }, children: TASK_CAP_LABEL }),
              jsx('input', { type: 'number', min: 1, max: 12, step: 1, style: S.input, disabled: structuredLocked, value: state.parallelText, 'aria-describedby': savedParallel ? 'orchestra-task-cap-help orchestra-committed-max-parallel' : 'orchestra-task-cap-help', ...commitControlProps(dispatch, 'max_parallel'), onChange: (event) => dispatch({ type: 'draft/number', key: 'max_parallel', text: event.target.value }) }),
            ] }),
            jsx('div', { style: { ...SETTINGS_LINE, height: '18px' }, children: savedParallel
              ? jsx('span', { id: 'orchestra-committed-max-parallel', children: `Saved: ${committed.policy.max_parallel} (revision ${committed.revision})` }) : null }),
          ] }),
          jsxs('div', { children: [
            jsxs('label', { style: S.row, children: [
              jsx('span', { style: { color: T.muted }, children: 'Max brief bytes' }),
              jsx('input', { type: 'number', min: 1024, max: 64000, step: 1, style: S.input, disabled: structuredLocked, value: state.briefText, 'aria-describedby': savedBrief ? 'orchestra-committed-max-brief' : undefined, ...commitControlProps(dispatch, 'max_brief_bytes'), onChange: (event) => dispatch({ type: 'draft/number', key: 'max_brief_bytes', text: event.target.value }) }),
            ] }),
            jsx('div', { style: { ...SETTINGS_LINE, height: '18px' }, children: savedBrief
              ? jsx('span', { id: 'orchestra-committed-max-brief', children: `Saved: ${committed.policy.max_brief_bytes} (revision ${committed.revision})` }) : null }),
          ] }),
        ] }),
        jsx('p', { id: 'orchestra-task-cap-help', style: { ...S.muted, margin: 0 }, children: hermesParallel
          ? 'Total simultaneous workers in this session. Change this in Hermes delegation settings.'
          : 'Caps how many assignments Orchestra can route per call. Hermes controls how many subagents run at once.' }),
        nums && jsonFresh ? jsx('p', { style: S.error, children: nums }) : null,
      ] }),
    }),
    jsx(AliasSetup, { state, dispatch, ctx, saveProjectsNow }),
    jsx(WorkflowJudgeSettings, { policy, dispatch, locked: !routingDraftEditable(state) }),
    jsx(ProviderGuardSettings, { state, dispatch }),
    // Keep save feedback and changelists out of the space above the table.
    policy && !Object.values(policy.aliases).some((alias) => alias.enabled && alias.availability === 'configured' && !alias.judge_only)
      ? jsx(Banner, { tone: 'warn', children: 'No alias is enabled. In Model aliases, click Status to enable at least one alias before delegating.' }) : null,
    stale && !state.savedUnverified ? jsx(Banner, {
      tone: 'warn',
      action: jsx('button', { type: 'button', style: S.btn(false), disabled: !canDiscard, onClick: () => dispatch({ type: 'draft/discard' }), children: 'Discard draft & load latest' }),
      children: `Server policy is at revision ${state.overview?.revision}, but this draft started from revision ${state.baseRevision}. Saving is locked until you discard the draft and load the latest.`,
    }) : null,
    state.savedUnverified ? jsx(Banner, {
      tone: 'bad',
      action: jsx('button', { type: 'button', style: S.btn(false), disabled: state.refreshing, onClick: refreshNow, children: 'Refresh to verify' }),
      children: state.pendingSave?.conflict
        ? `${state.message?.text || 'Save unverified.'} Copy the draft before discarding it, or refresh again.`
        : `${state.message?.text || 'Save unverified.'} Refresh to confirm the stored revision.`,
    }) : null,
    state.message && !state.savedUnverified && state.message.kind !== 'ok' ? jsx(Banner, { tone: 'bad', children: state.message.text }) : null,
    state.policyReadFailed ? jsx(Section, { title: 'Committed policy unavailable',
      note: 'Showing the last confirmed policy. Your draft is preserved; saving is paused until a policy read succeeds.',
      children: jsx(PolicyRecoveryGuidance, {}),
    }) : null,
    // Routine saves change text and availability, not the vertical structure.
    jsx(Section, {
      title: 'Review and save',
      note: 'Structured settings save automatically. Save or discard a JSON edit before returning to those controls.',
      children: jsxs('div', { style: { display: 'flex', flexDirection: 'column', gap: '8px' }, children: [
        jsxs('details', { children: [jsx('summary', { children: 'Full policy JSON' }), jsx('textarea', {
          'aria-label': 'Full policy JSON', spellCheck: false, style: S.textarea, value: state.text, readOnly: locked || Boolean(state.aliasEditor || state.aliasSavePending || state.controlSavePending?.length),
          onChange: (event) => dispatch({ type: 'draft/json', text: event.target.value }),
        }), jsx('button', { type: 'button', style: S.btn(true), disabled: saveDisabled, onClick: saveNow,
          children: state.saving && state.jsonEditing ? 'Saving…' : 'Save policy' })] }),
        state.jsonError ? jsx('p', { style: S.error, children: state.jsonError }) : null,
        jsx(SettingsDisclosure, { label: 'Review draft changes', children: changes && (changes.controls.length || changes.aliases.length || changes.roles.length)
          ? jsx(PolicyChangeSummary, { summary: changes })
          : jsx('p', { style: S.muted, children: 'No policy changes to review.' }) }),
        jsx('span', { style: SETTINGS_LINE, role: 'status', title: statusTitle, children: status }),
        guardProblem ? jsx('p', { id: 'orchestra-provider-guard-save-error', role: 'alert', style: S.error,
          children: `${guardProblem} Saving is blocked until this is fixed.` }) : null,
        jsxs('div', { style: { ...S.row, ...S.spacer }, children: [
          jsxs('div', { style: S.row, children: [
            jsx('button', { type: 'button', style: S.btn(false), disabled: !policy || Boolean(state.jsonError) || locked, onClick: () => dispatch({ type: 'draft/format' }), children: 'Format' }),
            jsx('button', { type: 'button', style: S.btn(false), disabled: !canDiscard, onClick: () => dispatch({ type: 'draft/discard' }), children: 'Discard draft' }),
          ] }),
        ] }),
        jsx(DisabledPolicyDownload, { state }),
      ] }),
    }),
    jsx(Section, {
      title: `Saved policy changes${state.overview?.activityAvailable ? ` (${savedPolicyEvents.length})` : ''}`,
      children: jsx(SettingsDisclosure, { label: 'Open saved revisions', children: [
        jsx('p', { style: { ...S.muted, margin: '0 0 8px' }, children: 'Latest saved revisions from the retained audit log, newest first. Older saves may no longer be retained, and events saved before change summaries existed show no detail. Alias descriptions are never included.' }, 'help'),
        savedPolicyEvents.length ? jsx('div', { style: { display: 'grid', gap: '8px' }, children: savedPolicyEvents.map((event) => jsxs('div', {
          style: { ...S.card, display: 'grid', gap: '4px' },
          children: [
            jsx('p', { style: { margin: 0, fontWeight: 600 }, children: `Policy r${event.revision}${event.at === null ? '' : ` · ${when(event.at)}`}` }),
            event.policyChanges?.length
              ? jsx('ul', { style: { ...S.muted, paddingInlineStart: '20px', margin: 0, overflowWrap: 'anywhere' }, children: event.policyChanges.map((line, index) => jsx('li', { children: line }, index)) })
              : jsx('p', { style: { ...S.muted, margin: 0 }, children: 'No change details retained.' }),
          ],
        }, event.id ?? event.revision)) }, 'history')
          : jsx('p', { style: S.muted, children: state.overview?.activityAvailable
            ? 'No saved changes in this snapshot.' : 'Saved history is unavailable until activity is loaded.' }, 'empty'),
      ] }),
    }),
    state.overview ? jsx(MigrationReview, { state, dispatch }) : null,
  ] })
}

export function OrchestraPanel({ ctx }) {
  const [state, dispatch] = useReducer(reducer, undefined, initialState)
  const alive = useRef(true)
  const seq = useRef(0)
  const runActivitySeq = useRef(0)
  const runSeq = useRef(0)
  const receiptSeq = useRef(0)
  const queueSeq = useRef(0)
  const runOpenedFromQueue = useRef(false)
  const runTrigger = useRef(null)
  const runWriting = useRef(null)
  const savingGuard = useRef(false)
  const stateRef = useRef(state)
  const tabRefs = useRef({})
  stateRef.current = state

  async function openRun(id, trigger, previous = null) {
    if (runWriting.current !== null) return
    if (trigger) runTrigger.current = trigger
    const request = ++runSeq.current
    dispatch({ type: 'workflow/detail', detail: { id, result: null } })
    const result = await readWorkflowRun(ctx, id)
    if (alive.current && request === runSeq.current) dispatch({ type: 'workflow/detail', detail: { id, result, previous } })
  }

  function openRunFromList(id, trigger, fromQueue = false) {
    if (runWriting.current !== null) return
    runOpenedFromQueue.current = fromQueue
    return openRun(id, trigger)
  }

  function editWorkflowQueue(field, value) {
    queueSeq.current += 1
    dispatch({ type: 'workflow/queue', queue: { filters: { ...stateRef.current.workflowQueue.filters, [field]: value } } })
  }

  async function searchWorkflowQueue(cursor = null) {
    const { filters, pending, page } = stateRef.current.workflowQueue
    if (pending || (filters.run_id !== '' && !exactQueueRunId(filters.run_id))
        || (cursor !== null && cursor !== page?.next_cursor)) return
    const request = ++queueSeq.current
    dispatch({ type: 'workflow/queue', queue: { filters, cursor, pending: true } })
    const result = await readWorkflowQueue(ctx, filters, cursor)
    if (alive.current && queueSeq.current === request) {
      dispatch({ type: 'workflow/queue', queue: { filters, cursor, page: result.page, error: result.error } })
    }
  }

  async function refreshWorkflowQueue() {
    const current = stateRef.current.workflowQueue
    if (!current?.page && !current?.pending && !current?.error) return
    const { filters, cursor = null } = current
    const request = ++queueSeq.current
    dispatch({ type: 'workflow/queue', queue: { filters, cursor, pending: true } })
    const result = await readWorkflowQueue(ctx, filters, cursor)
    if (alive.current && queueSeq.current === request) {
      dispatch({ type: 'workflow/queue', queue: { filters, cursor, page: result.page, error: result.error } })
    }
  }

  function reloadRun(id) {
    const detail = stateRef.current.workflowDetail
    if (detail?.id !== id || !detail.result) return
    return openRun(id, null, detail.result.ok ? detail.result.run : detail.previous)
  }

  function closeRun() {
    if (runWriting.current !== null) return
    runSeq.current += 1
    dispatch({ type: 'workflow/detail', detail: null })
    runTrigger.current?.focus()
    runTrigger.current = null
  }

  function canWriteRun(run, action) {
    const { workflowDetail, overview, tab } = stateRef.current
    return tab === 'overview' && runWriting.current === null && workflowDetail?.result?.run === run
      && workflowDetail.result.operatorWrites && !workflowDetail.unconfirmed
      && knownWorkflowVersion(workflowDetail, overview) <= run.version
      && (run.policy_stale ? action === 'archive' : overview.revision <= run.revision)
      && run.allowed_actions.includes(action)
  }

  function currentReceiptDetail(run) {
    const { tab, workflowDetail, overview } = stateRef.current
    if (!alive.current || tab !== 'overview' || workflowDetail?.result?.run !== run || runWriting.current !== null
        || workflowDetail.unconfirmed || run.state !== 'verifying' || run.policy_stale || overview.revision > run.revision
        || knownWorkflowVersion(workflowDetail, overview) > run.version) return null
    return workflowDetail
  }

  function previewReceipts(run, input) {
    if (!currentReceiptDetail(run)) return
    const request = ++receiptSeq.current
    const runRequest = runSeq.current
    const show = (receiptPreview) => {
      const current = currentReceiptDetail(run)
      if (current && request === receiptSeq.current && runRequest === runSeq.current) {
        dispatch({ type: 'workflow/detail', detail: { ...current, receiptPreview } })
      }
    }
    if (input === null || typeof input === 'string') {
      show(input === null ? null : readCheckReceiptPreview(input))
      return
    }
    return readCheckReceiptFile(input).then(show)
  }

  async function writeRun(run, label, write) {
    const { workflowDetail } = stateRef.current
    const request = ++runSeq.current
    runWriting.current = request
    const writing = { ...workflowDetail, confirmAction: null, writing: true, notice: '' }
    dispatch({ type: 'workflow/detail', detail: writing })
    const result = await write()
    if (runWriting.current === request) runWriting.current = null
    if (!alive.current || request !== runSeq.current) return
    if (result.receipt) {
      dispatch({ type: 'workflow/archived', receipt: result.receipt })
      void refreshWorkflowQueue()
      // The receipt confirms removal, but only a fresh Overview can supply the audit event.
      void refresh({ afterArchive: true })
      return
    }
    const detail = result.ok
      ? { id: run.id, result, notice: `${label} confirmed at version ${result.run.version}.` }
      : { ...writing, writing: false, unconfirmed: true, notice: result.notice ?? `${label} not confirmed. Reload the run before trying again. ${result.error}` }
    dispatch({ type: 'workflow/detail', detail })
    if (result.ok) void refreshWorkflowQueue()
  }

  function recordCheck(run, check, outcome) {
    if (!canWriteRun(run, 'record_check') || !run.checks.some((cell) => cell.id === check) || !has(OUTCOMES, outcome)) return
    return writeRun(run, 'Check recording', () => recordWorkflowCheck(ctx, run, check, outcome))
  }

  function runJudge(run, artifactText) {
    if (!canWriteRun(run, 'run_workflow_judge') || run.state !== 'review' || run.judge_verdict
        || typeof artifactText !== 'string' || !artifactText || artifactText.length > 24_000
        || new TextEncoder().encode(artifactText).length > 24_000) return
    return writeRun(run, 'Workflow Judge', () => runWorkflowJudge(ctx, run, artifactText))
  }

  function recordJudge(run, decision, digest) {
    if (!canWriteRun(run, 'record_judge_verdict') || run.state !== 'review' || run.judge_verdict
        || !has(JUDGE_LABELS, decision) || !identifier(digest, /^[0-9a-f]{64}$/)) return
    return writeRun(run, 'Judge verdict', () => recordJudgeVerdict(ctx, run, decision, digest))
  }

  function setRunConfirmation(run, action) {
    const detail = stateRef.current.workflowDetail
    const selected = action ?? detail?.confirmAction
    if (!selected || !canWriteRun(run, selected)) return
    dispatch({ type: 'workflow/detail', detail: { ...detail, confirmAction: action } })
  }

  function approveRun(run) {
    if (!canWriteRun(run, 'approve') || run.state !== 'review' || run.passed !== run.total
        || stateRef.current.workflowDetail.confirmAction !== 'approve') return
    return writeRun(run, 'Approval', () => approveWorkflowRun(ctx, run))
  }

  function archiveRun(run) {
    if (!canWriteRun(run, 'archive') || stateRef.current.workflowDetail.confirmAction !== 'archive') return
    return writeRun(run, 'Archive', async () => {
      const receipt = await archiveWorkflowRun(ctx, run)
      return receipt ? { receipt } : { ok: false, notice: 'Archive not confirmed. Check Timeline or reload the run before trying again.' }
    })
  }

  async function refreshActivity(id = ++seq.current, request = readOverview(ctx)) {
    const result = await request
    if (!alive.current || id !== seq.current) return
    dispatch(result.ok ? { type: 'snapshot/ok', overview: result.overview }
      : { type: 'activity/fail', error: result.error })
  }

  async function reconcilePolicy() {
    const id = ++seq.current
    const result = await readPolicy(ctx)
    if (!alive.current || id !== seq.current) return
    if (result.ok) {
      const overview = policyOnlyOverview(result.revision, result.policy, 'Activity has not been reloaded for this policy revision.', null, result.delegation)
      dispatch({ type: 'load/ok', overview, activityPending: true })
    } else {
      dispatch({ type: 'load/fail', error: result.error })
    }
    void refreshActivity(id)
  }

  async function sync({ failSilently = false } = {}) {
    const id = ++seq.current
    // Either read can hydrate Settings; a pending activity request must not lock editing.
    const activity = readOverview(ctx)
    const overview = activity.then((result) => ({ source: 'overview', result }))
    const policy = readPolicy(ctx).then((result) => ({ source: 'policy', result }))
    const first = await Promise.race([overview, policy])
    const { source, result } = first.result.ok ? first : await (first.source === 'overview' ? policy : overview)
    if (!alive.current || id !== seq.current) return
    if (result.ok) {
      if (source === 'overview') {
        dispatch({ type: 'load/ok', overview: result.overview })
        // The other endpoint may have read a newer revision after Overview took its snapshot.
        const { result: readback } = await policy
        if (!alive.current || id !== seq.current || !readback.ok) return
        dispatch({ type: 'snapshot/ok', overview: policyOnlyOverview(readback.revision, readback.policy,
          'Activity is from an earlier policy revision. Refresh to reload it.', null, readback.delegation) })
      } else {
        dispatch({ type: 'load/ok', overview: policyOnlyOverview(result.revision, result.policy, 'Activity has not loaded yet.', null, result.delegation),
          activityPending: true })
        void refreshActivity(id, activity)
      }
    } else if (!failSilently) {
      const error = source === 'policy' ? result.error : first.result.error || result.error
      dispatch({ type: 'load/fail', error })
    }
  }

  async function refresh({ afterArchive = false, rereadQueue = false } = {}) {
    if (savingGuard.current || stateRef.current.saving) return
    if (stateRef.current.refreshing && !afterArchive) return
    const pending = Boolean(stateRef.current.savedUnverified)
    dispatch({ type: 'load/start' })
    if (rereadQueue) void refreshWorkflowQueue()
    if (pending) await reconcilePolicy()
    else await sync()
  }

  async function save({ aliasOnly = false, controlKeys = [] } = {}) {
    const current = stateRef.current
    const auto = aliasOnly || controlKeys.length > 0
    if (savingGuard.current || !canSave(current, auto) || (auto ? current.jsonEditing : !current.jsonEditing)) return
    if (auto && policyProblem(current.draft)) return
    const requested = aliasOnly ? aliasAutoPolicy(current.overview.policy, current.draft, current.aliasReview)
      : auto ? controlAutoPolicy(current.overview.policy, current.draft, controlKeys) : current.draft
    if (!requested) return
    savingGuard.current = true
    seq.current += 1 // Invalidate any outstanding refresh before saving.
    dispatch({ type: 'save/start' })
    let draft = requested
    if ((!auto || aliasOnly) && ctx && current.overview?.modelCatalogAvailable) {
      const known = current.overview.modelCatalog || {}
      const enriched = await enrichPolicyMetadata(ctx, draft, known, current.overview.policy)
      if (!alive.current) { savingGuard.current = false; return }
      draft = enriched.policy
      for (const [key, entry] of Object.entries(enriched.catalog)) {
        if (!has(known, key)) dispatch({ type: 'alias-catalog/merge', key, entry })
      }
    }
    const result = await savePolicy(ctx, current.baseRevision, draft)
    savingGuard.current = false
    if (!alive.current) return
    if (result.ok) {
      dispatch({
        type: 'save/ok', revision: result.revision, policy: result.policy, delegation: result.delegation,
        residualDraft: aliasOnly ? aliasResidualDraft(current.draft, result.policy)
          : auto ? controlAutoPolicy(current.draft, result.policy, controlKeys) : null,
        controlKeys,
        activityError: 'Activity has not been reloaded since the policy was saved.',
      })
      void refreshActivity()
      void refreshWorkflowQueue()
    } else if (result.saved) {
      const overview = result.readback
        ? policyOnlyOverview(result.readback.revision, result.readback.policy, 'Activity is unavailable.', null, result.readback.delegation ?? current.overview.delegation)
        : null
      dispatch({ type: 'save/unverified', revision: result.revision, policy: result.policy, overview, error: result.error, aliasOnly, controlKeys })
      // Replace any activity read invalidated by Save, including an archive refresh.
      // A snapshot can update Timeline but cannot verify the policy write.
      void refreshActivity()
    } else if (result.ambiguous) {
      dispatch({ type: 'save/ambiguous', policy: result.policy, error: result.error, aliasOnly, controlKeys })
      await reconcilePolicy()
    } else {
      dispatch({ type: 'save/fail', error: result.error })
      // Read-only: the draft and its base revision stay untouched.
      await sync({ failSilently: true })
    }
  }

  async function loadProjects() {
    const current = stateRef.current?.projects ?? EMPTY_PROJECTS
    if (!ctx || current.loading || current.saving) return
    dispatch({ type: 'projects/load-start' })
    const result = await readProjects(ctx)
    if (!alive.current) return
    if (result.ok) dispatch({ type: 'projects/load-ok', directory: result.projects_directory })
    else dispatch({ type: 'projects/load-fail', error: result.error })
  }

  async function saveProjectsNow() {
    const current = stateRef.current?.projects ?? EMPTY_PROJECTS
    if (!ctx || current.loading || current.saving) return
    dispatch({ type: 'projects/save-start' })
    const result = await saveProjects(ctx, current.text)
    if (!alive.current) return
    if (result.ok) dispatch({ type: 'projects/save-ok', directory: result.directory })
    else dispatch({ type: 'projects/save-fail', error: result.error })
  }

  useEffect(() => {
    alive.current = true
    runTrigger.current = null
    runWriting.current = null
    runOpenedFromQueue.current = false
    if (stateRef.current.providerHealth) dispatch({ type: 'provider-health/reset' })
    dispatch({ type: 'workflow/detail', detail: null })
    dispatch({ type: 'timeline/run-activity', result: { input: '' } })
    dispatch({ type: 'workflow/queue', queue: EMPTY_QUEUE })
    refresh()
    return () => { alive.current = false; seq.current += 1; runSeq.current += 1; runActivitySeq.current += 1; queueSeq.current += 1 }
  }, [ctx])

  useEffect(() => {
    const current = stateRef.current
    if (!canSave(current, true) || current.jsonEditing) return
    if (current.aliasSavePending) {
      void save({ aliasOnly: true })
      return
    }
    const controlKeys = (current.controlSavePending ?? []).filter(key =>
      key !== 'provider_guard' || !providerGuardProblem(providerGuardInput(current)))
    if (controlKeys.length) void save({ controlKeys })
  }, [state])

  const policyRevision = state.overview?.revision
  const checkedProvider = state.overview?.policy.provider_guard?.check_availability
    ? state.overview.policy.provider_guard.provider : null
  useEffect(() => {
    if (policyRevision === undefined) return
    let stopped = false, timer
    async function read() {
      let observation = null
      try { observation = await ctx.rest('/provider-health', { timeoutMs: 6000 }) } catch { /* No observation. */ }
      if (stopped) return
      dispatch({ type: 'provider-health/result', observation })
      if (checkedProvider || !readProviderHealth(observation)) timer = setTimeout(read, 15000)
    }
    void read()
    return () => { stopped = true; clearTimeout(timer) }
  }, [ctx, policyRevision, checkedProvider])

  useEffect(() => {
    if (state.tab !== 'settings' || !ctx) return
    void loadProjects()
  }, [ctx, state.tab])

  const saveNow = () => void save()
  const refreshNow = () => void refresh({ rereadQueue: true })

  const headerDetail = state.tab === 'settings' ? '' : [
    hasDraftEdits(state) ? ' · unsaved draft' : '',
    state.overview?.activityAvailable === false ? ' · activity unavailable' : state.overview?.lastLoadedActivity ? ' · showing last loaded activity' : '',
  ].join('')
  const header = jsxs('header', { style: S.header, children: [
    jsxs('div', { children: [
      jsx('h1', { style: S.h1, children: 'Orchestra' }),
      jsx('p', { style: S.sub, children: state.overview
        ? `Routing policy and workflow evidence · revision ${state.overview.revision}${headerDetail}`
        : 'Routing policy and workflow evidence' }),
    ] }),
    jsxs('div', { style: S.row, children: [
      state.policyReadFailed ? jsx(Badge, { tone: 'warn', children: 'policy read unavailable' }) : null,
      jsx('button', { type: 'button', style: S.btn(false), disabled: state.refreshing || state.saving || (!state.overview && state.status === 'loading'), onClick: refreshNow, children: state.refreshing ? 'Refreshing…' : 'Refresh' }),
    ] }),
  ] })

  function focusTab(tab) {
    const node = tabRefs.current[tab]
    if (node && typeof node.focus === 'function') node.focus()
  }

  function activateTab(next) {
    dispatch({ type: 'tab/set', tab: next })
    focusTab(next)
  }

  function openRunTimeline(id) {
    runActivitySeq.current += 1
    dispatch({ type: 'timeline/open-run', id })
    focusTab('timeline')
  }

  function editRunActivity(input) {
    runActivitySeq.current += 1
    dispatch({ type: 'timeline/run-activity', result: { input } })
  }

  async function findRunActivity(before = null) {
    const { input } = stateRef.current.runActivity
    if (!identifier(input, RUN_ID)) return
    const request = ++runActivitySeq.current
    dispatch({ type: 'timeline/run-activity', result: { input, pending: true } })
    const result = await readRunActivity(ctx, input, before)
    if (!alive.current || runActivitySeq.current !== request) return
    dispatch({ type: 'timeline/run-activity', result: { input, page: result.page, error: result.error } })
  }

  function handleTabKey(event, current) {
    const next = nextTab(current, event.key)
    if (!next) return
    event.preventDefault()
    activateTab(next)
  }

  const tabs = jsx('div', { role: 'tablist', 'aria-label': 'Orchestra views', 'aria-orientation': 'horizontal', style: S.tabs, children: TABS.map(([id, label]) => jsx('button', {
    type: 'button', role: 'tab', id: `orchestra-tab-${id}`, 'aria-selected': state.tab === id,
    'aria-controls': `orchestra-panel-${id}`, tabIndex: state.tab === id ? 0 : -1,
    ref: (node) => { tabRefs.current[id] = node },
    onKeyDown: (event) => handleTabKey(event, id), onClick: () => dispatch({ type: 'tab/set', tab: id }),
    style: S.tab(state.tab === id), children: label,
  }, id)) })

  let body
  if (state.overview) {
    if (state.tab === 'settings') body = jsx(SettingsView, { state, dispatch, saveNow, refreshNow, ctx, saveProjectsNow })
    else if (state.tab === 'timeline') body = jsxs('div', { style: { display: 'grid', gap: '8px' }, children: [
      jsx(RunActivitySearch, { result: state.runActivity, edit: editRunActivity, search: () => findRunActivity(), older: findRunActivity }),
      jsx(RouteActivitySearch, { ctx, locked: state.refreshing }, state.previewGeneration),
      jsx(TimelineView, {
        overview: state.overview, filter: state.timelineFilter, onFilter: (filter) => dispatch({ type: 'timeline/filter', filter }),
        criteria: state.timelineCriteria, onCriteria: (field, value) => dispatch({ type: 'timeline/criteria', field, value }),
        refreshing: state.refreshing || state.overview.lastLoadedActivity,
      }),
    ] })
    else body = jsx(OverviewView, { overview: state.overview,
      policyReadFailed: state.policyReadFailed,
      providerHealth: state.savedUnverified || state.policyReadFailed ? null : state.providerHealth,
      openTimeline: () => activateTab('timeline'),
      workflowDetail: state.workflowDetail, openRun: openRunFromList, reloadRun, closeRun, recordCheck, openRunTimeline,
      workflowQueue: { queue: state.workflowQueue, edit: editWorkflowQueue, search: searchWorkflowQueue,
        openRun: (id, trigger) => openRunFromList(id, trigger, true), openedRun: runOpenedFromQueue.current },
      operatorActions: { setConfirmation: setRunConfirmation, approve: approveRun, archive: archiveRun, previewReceipts, recordJudge, runJudge } })
  } else if (state.status === 'error') {
    const setupNeeded = agentBackendNotFound(state.error)
    body = jsxs('div', { role: 'alert', style: S.card, children: [
      setupNeeded ? jsx(AgentSetupGuidance, {}) : jsxs('div', { children: [
        jsx('p', { style: S.error, children: state.error || 'The Orchestra backend did not respond.' }),
        jsx(PolicyRecoveryGuidance, {}),
      ] }),
      jsx('div', { children: jsx('button', { type: 'button', style: S.btn(true), onClick: () => void refresh(), children: 'Retry' }) }),
    ] })
  } else {
    body = jsx('p', { style: { ...S.muted, padding: '18px' }, role: 'status', children: 'Loading Orchestra policy and activity…' })
  }

  const panels = TABS.map(([id]) => jsx('div', {
    id: `orchestra-panel-${id}`, role: 'tabpanel', 'aria-labelledby': `orchestra-tab-${id}`,
    hidden: state.tab !== id, tabIndex: 0, children: state.tab === id ? body : null,
  }, id))

  return jsxs('div', { style: S.page, 'aria-busy': !state.overview && state.status !== 'error' ? true : undefined, children: [
    header,
    state.message && state.tab !== 'settings' ? jsx(Banner, { tone: state.message.kind === 'ok' ? 'neutral' : 'bad', children: state.message.text }) : null,
    tabs,
    panels,
  ] })
}

const plugin = {
  id: 'orchestra',
  name: 'Orchestra',
  description: 'Orchestra routing policy and workflow evidence for Hermes.',
  defaultEnabled: false,
  register(ctx) {
    ctx.register({
      id: 'page', area: ROUTES_AREA, data: { path: ROUTE_PATH },
      render: () => jsx(OrchestraPanel, { ctx }),
    })
    ctx.register({
      id: 'nav', area: SIDEBAR_NAV_AREA, order: 57,
      data: { path: ROUTE_PATH, label: 'Orchestra', codicon: 'circuit-board' },
    })
  },
}

export default plugin