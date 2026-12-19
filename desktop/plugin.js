import { ROUTES_AREA, SIDEBAR_NAV_AREA } from '@hermes/plugin-sdk'
import { useEffect, useReducer, useRef } from 'react'
import { jsx, jsxs } from 'react/jsx-runtime'

export const ROUTE_PATH = '/plugins/orchestra'

export const ROLES = Object.freeze(['scout', 'coder', 'thinker', 'specialist', 'reviewer'])
export const EFFORTS = Object.freeze(['none', 'minimal', 'low', 'medium', 'high', 'xhigh', 'max', 'ultra'])
const ALIAS_KEYS = Object.freeze([
  'provider', 'model', 'vision', 'context_tokens', 'reasoning_effort',
  'enabled', 'availability', 'request_limit', 'window_seconds',
])
const TOP_KEYS = Object.freeze(['enabled', 'max_parallel', 'max_brief_bytes', 'aliases', 'roles'])
const ALIAS_NAME = /^[a-z][a-z0-9_-]{0,47}$/
const PROVIDER = /^[A-Za-z0-9][A-Za-z0-9_.-]{0,63}(?::[A-Za-z0-9][A-Za-z0-9_.-]{0,63})?$/
const MODEL = /^[A-Za-z0-9][A-Za-z0-9_.:+@-]*(?:\/[A-Za-z0-9][A-Za-z0-9_.:+@-]*)*$/
const WORKFLOW_STATES = Object.freeze(['planned', 'building', 'verifying', 'review', 'ready', 'blocked'])
const OUTCOMES = Object.freeze(['pass', 'fail', 'not_verified', 'blocked'])

export const LIMITS = Object.freeze({ events: 30, runs: 20, checks: 12, workflows: 20, text: 160 })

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
  tabs: { display: 'flex', gap: '4px', borderBottom: `1px solid ${T.border}`, paddingBottom: '0' },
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
  input: { background: 'transparent', color: T.text, border: `1px solid ${T.border}`, borderRadius: '6px', padding: '5px 8px', fontSize: '12px', width: '112px', fontVariantNumeric: 'tabular-nums' },
  textarea: { background: 'transparent', color: T.text, border: `1px solid ${T.border}`, borderRadius: '8px', padding: '10px', fontSize: '12px', fontFamily: T.mono, width: '100%', boxSizing: 'border-box', resize: 'vertical', minHeight: '280px' },
  error: { color: T.bad, fontSize: '12px', margin: 0, overflowWrap: 'anywhere' },
  muted: { color: T.muted, fontSize: '12px', margin: 0 },
  chip: { display: 'inline-flex', padding: '2px 8px', borderRadius: '6px', border: `1px solid ${T.border}`, fontFamily: T.mono, fontSize: '11px' },
}

export function initialState() {
  return {
    status: 'loading', refreshing: false, overview: null, error: '', message: null, savedUnverified: false,
    baseRevision: null, draft: null, text: '', parallelText: '', briefText: '', dirty: false, jsonError: '',
    tab: 'overview', saving: false,
  }
}

const isObj = (value) => value !== null && typeof value === 'object' && !Array.isArray(value)
const isInt = (value, min, max) => Number.isSafeInteger(value) && value >= min && value <= max
const has = (object, key) => Object.prototype.hasOwnProperty.call(object, key)

export function safeText(value, max = LIMITS.text) {
  if (typeof value !== 'string') return ''
  const text = value.replace(/\s+/g, ' ').trim()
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

export function dumpPolicy(policy) {
  return JSON.stringify(policy, null, 2)
}

function identifier(value, pattern) {
  if (typeof value !== 'string' || value.length > 192 || !pattern.test(value)) return false
  return !['auto', 'inherit', 'default'].includes(value.toLowerCase())
}

/**
 * Validates the panel's complete policy form against engine/policy.py's
 * constraints. The form requires every field whereas the server also accepts
 * omitted optional fields and applies defaults; this client check is stricter
 * and the server remains authoritative.
 */
export function policyProblem(raw) {
  if (!isObj(raw)) return 'Policy must be a JSON object.'
  for (const key of Object.keys(raw)) if (!TOP_KEYS.includes(key)) return `Unknown policy field: ${key}.`
  if (typeof raw.enabled !== 'boolean') return 'enabled must be true or false.'
  if (!isInt(raw.max_parallel, 1, 12)) return 'max_parallel must be a whole number from 1 to 12.'
  if (!isInt(raw.max_brief_bytes, 1024, 64000)) return 'max_brief_bytes must be a whole number from 1024 to 64000.'
  if (!isObj(raw.aliases) || !isObj(raw.roles)) return 'aliases and roles must be JSON objects.'
  if (Object.keys(raw.aliases).length > 48) return 'Configure at most 48 aliases.'
  const identities = new Set()
  for (const [name, alias] of Object.entries(raw.aliases)) {
    if (!ALIAS_NAME.test(name)) return `Alias name ${name} must use lowercase letters, digits, _ or - (max 48).`
    if (!isObj(alias)) return `Alias ${name} must be an object.`
    for (const key of Object.keys(alias)) if (!ALIAS_KEYS.includes(key)) return `Alias ${name} has an unknown field: ${key}.`
    for (const key of ALIAS_KEYS) if (!has(alias, key)) return `Alias ${name} is missing ${key}.`
    if (!identifier(alias.provider, PROVIDER)) return `Alias ${name} needs a provider ID, not a URL or credential.`
    if (!identifier(alias.model, MODEL)) return `Alias ${name} needs a model ID, not a URL or credential.`
    if (typeof alias.vision !== 'boolean') return `Alias ${name} vision must be true or false.`
    if (!isInt(alias.context_tokens, 1024, 10000000)) return `Alias ${name} context_tokens is out of range.`
    if (alias.reasoning_effort !== null && !EFFORTS.includes(alias.reasoning_effort)) return `Alias ${name} reasoning_effort is unsupported.`
    if (typeof alias.enabled !== 'boolean') return `Alias ${name} enabled must be true or false.`
    if (!['configured', 'manual'].includes(alias.availability)) return `Alias ${name} availability must be configured or manual.`
    if (!isInt(alias.request_limit, 0, 1000000)) return `Alias ${name} request_limit is out of range.`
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
  }
}

export function coercePolicy(raw) {
  if (policyProblem(raw)) return null
  const aliases = {}
  for (const [name, alias] of Object.entries(raw.aliases)) aliases[name] = coerceAlias(alias)
  const roles = {}
  for (const [role, chain] of Object.entries(raw.roles)) roles[role] = [...chain]
  return { enabled: raw.enabled, max_parallel: raw.max_parallel, max_brief_bytes: raw.max_brief_bytes, aliases, roles }
}

function normalizeDetail(detail) {
  if (typeof detail === 'string') return safeText(detail, 220)
  if (!isObj(detail)) return ''
  return safeText(Object.entries(detail).map(([key, value]) => {
    if (key === 'skipped' && Array.isArray(value)) return `skipped: ${value.map((item) => isObj(item) ? `${safeText(String(item.alias || ''))}=${safeText(String(item.reason || ''))}` : '').join(', ')}`
    return `${safeText(key)}: ${typeof value === 'object' && value !== null ? JSON.stringify(value) : String(value)}`
  }).join(' · '), 260)
}

export function normalizeOverview(raw) {
  if (!isObj(raw)) return { ok: false, error: 'Overview response was not a JSON object.' }
  if (raw.ok !== true) return { ok: false, error: safeText(typeof raw.error === 'string' ? raw.error : 'Overview request failed.', 240) }
  if (!isInt(raw.revision, 0, Number.MAX_SAFE_INTEGER)) return { ok: false, error: 'Overview revision must be a non-negative integer.' }
  const policy = coercePolicy(raw.policy)
  if (!policy) return { ok: false, error: 'Server returned an unrecognized policy shape.' }
  const active = (Array.isArray(raw.active) ? raw.active : []).slice(0, 64).map((item) => ({
    alias: isObj(item) ? safeText(item.alias, 48) : '',
    used: isObj(item) && Number.isSafeInteger(item.used) ? item.used : null,
    limit: isObj(item) && Number.isSafeInteger(item.limit) ? item.limit : null,
  }))
  const events = (Array.isArray(raw.events) ? raw.events : []).slice(0, LIMITS.events).map((item) => ({
    id: isObj(item) && Number.isSafeInteger(item.id) ? item.id : null,
    at: isObj(item) && Number.isFinite(item.at) ? item.at : null,
    kind: isObj(item) ? safeText(String(item.kind || ''), 40) : '',
    detail: normalizeDetail(isObj(item) ? item.detail : null),
  }))
  const workflows = (Array.isArray(raw.workflows) ? raw.workflows : []).slice(0, LIMITS.workflows).map((item) => ({
    id: isObj(item) ? safeText(String(item.id || ''), 40) : '',
    title: isObj(item) ? safeText(String(item.title || item.id || ''), 80) : '',
    checks: isObj(item) && Array.isArray(item.checks) ? item.checks.slice(0, LIMITS.checks).map((name) => safeText(String(name), 60)) : [],
  })).filter((item) => item.id)
  const runs = (Array.isArray(raw.runs) ? raw.runs : []).slice(0, LIMITS.runs).map((item) => {
    if (!isObj(item)) return null
    const evidence = isObj(item.evidence) ? item.evidence : {}
    const cells = isObj(evidence.checks) ? Object.entries(evidence.checks) : []
    const passed = cells.filter(([, cell]) => isObj(cell) && cell.outcome === 'pass').length
    const state = WORKFLOW_STATES.includes(item.state) ? item.state : ''
    if (!state || !/^[0-9a-f]{32}$/.test(String(item.id || '')) || !isInt(item.version, 1, Number.MAX_SAFE_INTEGER)) return null
    return {
      id: item.id, version: item.version, workflow: safeText(String(item.workflow || ''), 40), state,
      artifact: /^[0-9a-f]{64}$/.test(String(item.artifact || '')) ? item.artifact : '',
      passed, total: cells.length, approval: isObj(evidence.approval),
      policy_stale: item.policy_stale === true, blocked_from: WORKFLOW_STATES.includes(item.blocked_from) ? item.blocked_from : '',
    }
  }).filter(Boolean)
  return { ok: true, overview: { revision: raw.revision, policy, active, events, runs, workflows } }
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

/**
 * PUT the exact base revision + policy, then read the overview back. Only equal
 * revision and equal policy counts as verified. No retry or conflict rebase.
 */
export async function savePolicy(ctx, revision, policy) {
  let saved
  try {
    saved = await ctx.rest('/policy', { method: 'PUT', body: { revision, policy } })
  } catch (error) {
    return { ok: false, saved: false, verified: false, error: errorText(error) }
  }
  if (!isObj(saved) || saved.ok !== true || !isInt(saved.revision, 0, Number.MAX_SAFE_INTEGER)) {
    return { ok: false, saved: false, verified: false, error: safeText(typeof saved?.error === 'string' ? saved.error : 'Policy save was refused.', 240) }
  }
  const written = coercePolicy(saved.policy)
  if (!written) return { ok: false, saved: false, verified: false, error: 'Policy save response was not recognizable.' }
  let readback
  try {
    readback = await ctx.rest('/overview')
  } catch (error) {
    return { ok: false, saved: true, verified: false, revision: saved.revision, policy: written, overview: null, error: errorText(error) }
  }
  const normalized = normalizeOverview(readback)
  if (!normalized.ok) {
    return { ok: false, saved: true, verified: false, revision: saved.revision, policy: written, overview: null, error: `Saved, but readback failed: ${normalized.error}` }
  }
  const view = normalized.overview
  if (view.revision !== saved.revision || !deepEqual(view.policy, written)) {
    return { ok: false, saved: true, verified: false, revision: saved.revision, policy: written, overview: view, error: `Saved at revision ${saved.revision}, but readback shows a different state (revision ${view.revision}). Not verified.` }
  }
  return { ok: true, saved: true, verified: true, revision: saved.revision, policy: written, overview: view }
}

function dirtyAgainst(state, draft) {
  return !state.overview || state.baseRevision !== state.overview.revision || !deepEqual(draft, state.overview.policy)
}

function fromSaved(state, overview, extra = {}) {
  return {
    ...state, status: 'ready', refreshing: false, overview, baseRevision: overview.revision,
    draft: cloneJson(overview.policy), text: dumpPolicy(overview.policy),
    parallelText: String(overview.policy.max_parallel), briefText: String(overview.policy.max_brief_bytes),
    dirty: false, jsonError: '', error: '', ...extra,
  }
}

export function reducer(state, action) {
  switch (action.type) {
    case 'load/start':
      return { ...state, status: state.overview ? 'ready' : 'loading', refreshing: Boolean(state.overview), message: null }
    case 'load/fail':
      if (!state.overview) return { ...state, status: 'error', refreshing: false, error: action.error }
      return { ...state, status: 'ready', refreshing: false, message: { kind: 'error', text: `Refresh failed: ${action.error}` } }
    case 'load/ok': {
      const overview = action.overview
      if (!state.overview || !state.dirty) return fromSaved(state, overview, { savedUnverified: false, message: null, error: '' })
      // Keep the user's draft; a newer server revision will show the stale banner and lock saving.
      return { ...state, status: 'ready', refreshing: false, overview, error: '' }
    }
    case 'tab/set':
      return { ...state, tab: action.tab }
    case 'draft/enabled': {
      if (!state.draft) return state
      const draft = { ...state.draft, enabled: action.value }
      return { ...state, draft, text: dumpPolicy(draft), dirty: dirtyAgainst(state, draft), jsonError: '', message: null }
    }
    case 'draft/number': {
      if (!state.draft) return state
      const text = String(action.text)
      const next = { ...state, [action.key === 'max_parallel' ? 'parallelText' : 'briefText']: text, message: null }
      const what = action.key === 'max_parallel' ? ['max_parallel', 1, 12] : ['max_brief_bytes', 1024, 64000]
      const value = /^\d+$/.test(text.trim()) ? Number(text.trim()) : NaN
      if (!isInt(value, what[1], what[2])) return next
      const draft = { ...state.draft, [what[0]]: value }
      return { ...next, draft, text: dumpPolicy(draft), dirty: dirtyAgainst(state, draft) }
    }
    case 'draft/alias': {
      if (!state.draft || !action.name || !has(state.draft.aliases, action.name)) return state
      const alias = state.draft.aliases[action.name]
      let updated
      if (action.field === 'enabled' && typeof action.value === 'boolean') updated = { ...alias, enabled: action.value }
      else if (action.field === 'availability' && ['configured', 'manual'].includes(action.value)) updated = { ...alias, availability: action.value }
      else return state
      const draft = { ...state.draft, aliases: { ...state.draft.aliases, [action.name]: updated } }
      if (policyProblem(draft)) return state
      return { ...state, draft, text: dumpPolicy(draft), dirty: dirtyAgainst(state, draft), jsonError: '', message: null }
    }
    case 'draft/json': {
      const text = String(action.text)
      const base = { ...state, text, message: null }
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
        ...base, draft, jsonError: '', dirty: dirtyAgainst(state, draft),
        parallelText: String(draft.max_parallel), briefText: String(draft.max_brief_bytes),
      }
    }
    case 'draft/format': {
      if (!state.draft || state.jsonError) return state
      return { ...state, text: dumpPolicy(state.draft), jsonError: '', message: null }
    }
    case 'draft/discard': {
      if (!state.overview || state.saving) return state
      return fromSaved(state, state.overview, { message: null, savedUnverified: false })
    }
    case 'save/start':
      return { ...state, saving: true, message: null, savedUnverified: false }
    case 'save/ok':
      return fromSaved(state, action.overview, {
        saving: false, savedUnverified: false, message: { kind: 'ok', text: `Saved and verified at revision ${action.overview.revision}.` },
      })
    case 'save/unverified': {
      let overview = action.overview || state.overview
      if (!action.overview && state.overview) overview = { ...state.overview, revision: action.revision, policy: action.policy }
      if (!overview) return { ...state, saving: false, message: { kind: 'error', text: action.error } }
      return {
        ...state, saving: false, savedUnverified: true, overview, baseRevision: action.revision,
        draft: cloneJson(action.policy), text: dumpPolicy(action.policy),
        parallelText: String(action.policy.max_parallel), briefText: String(action.policy.max_brief_bytes),
        dirty: action.overview ? dirtyAgainst({ ...state, overview: action.overview, baseRevision: action.revision }, action.policy) : false,
        jsonError: '', message: { kind: 'error', text: action.error },
      }
    }
    case 'save/fail':
      return { ...state, saving: false, message: { kind: 'error', text: action.error } }
    default:
      return state
  }
}

export function numberProblem(state) {
  if (!state.draft) return ''
  if (!/^\d+$/.test(state.parallelText.trim()) || !isInt(Number(state.parallelText), 1, 12)) return 'max_parallel must be a whole number from 1 to 12.'
  if (!/^\d+$/.test(state.briefText.trim()) || !isInt(Number(state.briefText), 1024, 64000)) return 'max_brief_bytes must be a whole number from 1024 to 64000.'
  return ''
}

export function isStale(state) {
  return Boolean(state.overview && state.draft && state.dirty && state.baseRevision !== state.overview.revision)
}

export function canSave(state) {
  return Boolean(state.overview && state.draft && state.dirty && !state.saving && !state.refreshing && !state.jsonError && !numberProblem(state) && !isStale(state))
}

function statusTone(state) {
  if (state === 'pass') return 'ok'
  if (state === 'ready' || state === 'review') return 'ok'
  if (state === 'blocked' || state === 'fail') return 'bad'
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
  return alias.availability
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

export function OverviewView({ overview }) {
  const policy = overview.policy
  const admissions = new Map(overview.active.map((row) => [row.alias, row]))
  const roleEntries = Object.entries(policy.roles)
  const aliasEntries = Object.entries(policy.aliases)
  const statesCount = overview.runs.reduce((counts, run) => ({ ...counts, [run.state]: (counts[run.state] || 0) + 1 }), {})
  return jsxs('div', { style: { display: 'flex', flexDirection: 'column', gap: '12px' }, children: [
    jsxs('div', { style: S.grid, children: [
      jsx(Metric, { label: 'Policy', value: policy.enabled ? 'enabled' : 'disabled' }),
      jsx(Metric, { label: 'Server revision', value: `r${overview.revision}` }),
      jsx(Metric, { label: 'Max tasks / call', value: String(policy.max_parallel) }),
      jsx(Metric, { label: 'Max brief', value: `${policy.max_brief_bytes.toLocaleString()} bytes` }),
    ] }),
    jsx(Section, {
      title: 'Role chains',
      note: 'Each role tries its aliases in order and refuses when none is eligible. Admissions, not provider usage, are counted.',
      children: roleEntries.length ? roleEntries.map(([role, chain]) => jsx(Chain, { role, chain, policy }, role))
        : jsx('p', { style: S.muted, children: 'No roles configured. Add aliases and role chains in Settings.' }),
    }),
    jsx(Section, {
      title: 'Aliases and rolling admissions',
      children: aliasEntries.length ? jsx('div', { style: { overflowX: 'auto' }, children: jsxs('table', { style: S.table, children: [
        jsx('thead', { children: jsx('tr', { children: ['Alias', 'Provider / model', 'Status', 'Capabilities', 'Admissions'].map((name) => jsx('th', { style: S.th, children: name }, name)) }) }),
        jsx('tbody', { children: aliasEntries.map(([name, alias]) => {
          const admission = admissions.get(name)
          const window = `${alias.request_limit ? `${admission?.used ?? 0}/${alias.request_limit}` : `${admission?.used ?? 0}/∞`} · ${alias.window_seconds}s`
          return jsxs('tr', { children: [
            jsx('td', { style: { ...S.td, fontWeight: 600 }, children: name }),
            jsx('td', { style: { ...S.td, ...S.mono }, children: `${alias.provider} · ${alias.model}` }),
            jsx('td', { style: S.td, children: jsx(Badge, { tone: aliasTone(alias), children: aliasStatus(alias) }) }),
            jsx('td', { style: S.td, children: [alias.vision ? 'vision' : 'text', `${alias.context_tokens.toLocaleString()} ctx`, alias.reasoning_effort || 'inherited effort'].join(' · ') }),
            jsx('td', { style: { ...S.td, fontVariantNumeric: 'tabular-nums' }, children: window }),
          ] }, name)
        }) }),
      ] }) }) : jsx('p', { style: S.muted, children: 'No aliases configured. Routing is off until a policy is saved.' }),
    }),
    jsx(Section, {
      title: 'Workflow catalog',
      note: 'Checks are recorded by the operator; model reports are not verification. Release readiness never commits, pushes, or deploys.',
      children: overview.workflows.length ? jsx('div', { style: { display: 'flex', flexDirection: 'column', gap: '6px' }, children: overview.workflows.map((workflow) => jsxs('div', { style: { ...S.row, alignItems: 'flex-start' }, children: [
        jsx('span', { style: { ...S.mono, fontWeight: 600, minWidth: '90px' }, children: workflow.id }),
        jsx('span', { style: { ...S.muted, overflowWrap: 'anywhere' }, children: workflow.checks.join(' · ') }),
      ] }, workflow.id)) }) : jsx('p', { style: S.muted, children: 'Workflow catalog is not loaded yet.' }),
    }),
    jsx(Section, {
      title: `Workflow runs (${overview.runs.length})`,
      note: Object.keys(statesCount).length ? Object.entries(statesCount).map(([state, count]) => `${count} ${state}`).join(' · ') : '',
      children: overview.runs.length ? jsx('div', { style: { overflowX: 'auto' }, children: jsxs('table', { style: S.table, children: [
        jsx('thead', { children: jsx('tr', { children: ['Workflow', 'State', 'Artifact digest', 'Checks', 'Version'].map((name) => jsx('th', { style: S.th, children: name }, name)) }) }),
        jsx('tbody', { children: overview.runs.map((run) => jsxs('tr', { children: [
          jsx('td', { style: { ...S.td, fontWeight: 600 }, children: jsxs('span', { children: [
            run.workflow,
            run.policy_stale ? ' ' : null,
            run.policy_stale ? jsx(Badge, { tone: 'warn', children: 'stale policy' }) : null,
            run.approval ? jsx('span', { children: ' ' }) : null,
            run.approval ? jsx(Badge, { tone: 'ok', children: 'approved' }) : null,
          ] }) }),
          jsx('td', { style: S.td, children: jsx(Badge, { tone: statusTone(run.state), children: run.blocked_from ? `${run.state} ← ${run.blocked_from}` : run.state }) }),
          jsx('td', { style: { ...S.td, ...S.mono }, title: run.artifact, children: run.artifact ? `${run.artifact.slice(0, 12)}…` : '' }),
          jsx('td', { style: S.td, children: `${run.passed}/${run.total} passed` }),
          jsx('td', { style: { ...S.td, fontVariantNumeric: 'tabular-nums' }, children: `v${run.version}` }),
        ] }, run.id)) }),
      ] }) }) : jsx('p', { style: S.muted, children: 'No workflow runs in this profile.' }),
    }),
    jsx(Section, {
      title: `Recent activity (${overview.events.length})`,
      children: overview.events.length ? jsx('div', { style: { display: 'flex', flexDirection: 'column', gap: '4px' }, children: overview.events.map((event, index) => jsxs('div', { style: { display: 'flex', gap: '10px', flexWrap: 'wrap', fontSize: '12px', padding: '4px 0', borderBottom: index === overview.events.length - 1 ? 'none' : `1px solid ${T.border}` }, children: [
        jsx('span', { style: { ...S.muted, minWidth: '150px' }, children: when(event.at) }),
        jsx('span', { style: { ...S.mono, minWidth: '100px' }, children: event.kind }),
        jsx('span', { style: { flex: '1 1 240px', overflowWrap: 'anywhere' }, children: event.detail }),
      ] }, event.id ?? index)) }) : jsx('p', { style: S.muted, children: 'No policy or routing activity recorded yet.' }),
    }),
  ] })
}

function Banner({ tone, children, action }) {
  return jsxs('div', { style: S.banner(tone), role: tone === 'bad' ? 'alert' : 'status', children: [
    jsx('span', { style: { overflowWrap: 'anywhere', flex: '1 1 260px' }, children }),
    action || null,
  ] })
}

export function SettingsView({ state, dispatch, saveNow, refreshNow }) {
  const policy = state.draft
  const stale = isStale(state)
  const nums = numberProblem(state)
  const jsonFresh = !state.jsonError
  const saveDisabled = !canSave(state)
  const dirty = state.dirty
  return jsxs('div', { style: { display: 'flex', flexDirection: 'column', gap: '12px' }, children: [
    stale ? jsx(Banner, {
      tone: 'warn',
      action: jsx('button', { type: 'button', style: S.btn(false), disabled: state.saving, onClick: () => dispatch({ type: 'draft/discard' }), children: 'Discard draft & load latest' }),
      children: `Server policy is at revision ${state.overview?.revision}, but this draft started from revision ${state.baseRevision}. Saving is locked until you discard the draft and load the latest.`,
    }) : null,
    state.savedUnverified ? jsx(Banner, {
      tone: 'bad',
      action: jsx('button', { type: 'button', style: S.btn(false), disabled: state.refreshing, onClick: refreshNow, children: 'Refresh to verify' }),
      children: `${state.message?.text || 'Save unverified.'} Refresh to confirm the stored revision.`,
    }) : null,
    state.message && !state.savedUnverified && state.message.kind !== 'ok' ? jsx(Banner, { tone: 'bad', children: state.message.text }) : null,
    state.message?.kind === 'ok' ? jsx(Banner, { tone: 'neutral', children: state.message.text }) : null,
    jsx(Section, {
      title: 'Everyday controls',
      children: jsxs('div', { style: { display: 'flex', flexDirection: 'column', gap: '10px' }, children: [
        jsxs('label', { style: { ...S.row, cursor: 'pointer' }, children: [
          jsx('input', { type: 'checkbox', checked: Boolean(policy?.enabled), disabled: !policy || !jsonFresh, onChange: (event) => dispatch({ type: 'draft/enabled', value: event.target.checked }) }),
          jsx('span', { children: 'Routing enabled — admit new delegation tasks through these role chains' }),
        ] }),
        jsxs('div', { style: S.row, children: [
          jsxs('label', { style: S.row, children: [
            jsx('span', { style: { color: T.muted }, children: 'Max tasks / call' }),
            jsx('input', { type: 'number', min: 1, max: 12, step: 1, style: S.input, disabled: !policy || !jsonFresh, value: state.parallelText, onChange: (event) => dispatch({ type: 'draft/number', key: 'max_parallel', text: event.target.value }) }),
          ] }),
          jsxs('label', { style: S.row, children: [
            jsx('span', { style: { color: T.muted }, children: 'Max brief bytes' }),
            jsx('input', { type: 'number', min: 1024, max: 64000, step: 1, style: S.input, disabled: !policy || !jsonFresh, value: state.briefText, onChange: (event) => dispatch({ type: 'draft/number', key: 'max_brief_bytes', text: event.target.value }) }),
          ] }),
        ] }),
        nums && jsonFresh ? jsx('p', { style: S.error, children: nums }) : null,
      ] }),
    }),
    jsx(Section, {
      title: 'Alias availability',
      note: 'Values are provider and model IDs only. A manual alias is held until you mark it configured.',
      children: policy && Object.keys(policy.aliases).length ? jsx('div', { style: { overflowX: 'auto' }, children: jsxs('table', { style: S.table, children: [
        jsx('thead', { children: jsx('tr', { children: ['Alias', 'Model', 'Enabled', 'Availability'].map((name) => jsx('th', { style: S.th, children: name }, name)) }) }),
        jsx('tbody', { children: Object.entries(policy.aliases).map(([name, alias]) => jsxs('tr', { children: [
          jsx('td', { style: { ...S.td, fontWeight: 600 }, children: name }),
          jsx('td', { style: { ...S.td, ...S.mono }, children: `${alias.provider} · ${alias.model}` }),
          jsx('td', { style: S.td, children: jsx('input', { type: 'checkbox', 'aria-label': `${name} enabled`, checked: alias.enabled, disabled: !jsonFresh, onChange: (event) => dispatch({ type: 'draft/alias', name, field: 'enabled', value: event.target.checked }) }) }),
          jsx('td', { style: S.td, children: jsx('select', { 'aria-label': `${name} availability`, value: alias.availability, disabled: !jsonFresh, onChange: (event) => dispatch({ type: 'draft/alias', name, field: 'availability', value: event.target.value }), style: { ...S.input, width: '128px' }, children: ['configured', 'manual'].map((value) => jsx('option', { value, children: value }, value)) }) }),
        ] }, name)) }),
      ] }) }) : jsx('p', { style: S.muted, children: 'No aliases configured. Add one through the JSON editor below.' }),
    }),
    jsx(Section, {
      title: 'Full policy JSON',
      note: 'The server validates the complete policy. Saving uses the exact revision shown above to reject stale overwrites.',
      children: jsxs('div', { style: { display: 'flex', flexDirection: 'column', gap: '8px' }, children: [
        jsx('textarea', {
          'aria-label': 'Full policy JSON', spellCheck: false, style: S.textarea, value: state.text, disabled: state.saving,
          onChange: (event) => dispatch({ type: 'draft/json', text: event.target.value }),
        }),
        state.jsonError ? jsx('p', { style: S.error, children: state.jsonError }) : null,
        jsxs('div', { style: { ...S.row, ...S.spacer }, children: [
          jsxs('div', { style: S.row, children: [
            jsx('button', { type: 'button', style: S.btn(false), disabled: !policy || Boolean(state.jsonError) || state.saving, onClick: () => dispatch({ type: 'draft/format' }), children: 'Format' }),
            jsx('button', { type: 'button', style: S.btn(false), disabled: !dirty || state.saving, onClick: () => dispatch({ type: 'draft/discard' }), children: 'Discard draft' }),
          ] }),
          jsxs('div', { style: S.row, children: [
            jsx('span', { style: S.muted, children: stale ? 'Saving locked (stale)' : dirty ? 'Unsaved changes' : 'Matches server' }),
            jsx('button', { type: 'button', style: S.btn(true), disabled: saveDisabled, onClick: saveNow, children: state.saving ? 'Saving…' : 'Save policy' }),
          ] }),
        ] }),
      ] }),
    }),
  ] })
}

export function OrchestraPanel({ ctx }) {
  const [state, dispatch] = useReducer(reducer, undefined, initialState)
  const alive = useRef(true)
  const seq = useRef(0)
  const savingGuard = useRef(false)
  const stateRef = useRef(state)
  stateRef.current = state

  async function refresh() {
    if (stateRef.current.saving || stateRef.current.refreshing) return
    const id = ++seq.current
    dispatch({ type: 'load/start' })
    const result = await readOverview(ctx)
    if (!alive.current || id !== seq.current) return
    if (result.ok) dispatch({ type: 'load/ok', overview: result.overview })
    else dispatch({ type: 'load/fail', error: result.error })
  }

  async function save() {
    const current = stateRef.current
    if (savingGuard.current || !canSave(current)) return
    savingGuard.current = true
    dispatch({ type: 'save/start' })
    const result = await savePolicy(ctx, current.baseRevision, current.draft)
    savingGuard.current = false
    if (!alive.current) return
    if (result.ok) dispatch({ type: 'save/ok', overview: result.overview })
    else if (result.saved) dispatch({ type: 'save/unverified', revision: result.revision, policy: result.policy, overview: result.overview, error: result.error })
    else {
      dispatch({ type: 'save/fail', error: result.error })
      // Refresh read-only: the draft and its base revision stay untouched.
      const id = ++seq.current
      const read = await readOverview(ctx)
      if (alive.current && id === seq.current) {
        if (read.ok) dispatch({ type: 'load/ok', overview: read.overview })
      }
    }
  }

  useEffect(() => {
    alive.current = true
    refresh()
    return () => { alive.current = false; seq.current += 1 }
  }, [ctx])

  const saveNow = () => void save()
  const refreshNow = () => void refresh()

  const header = jsxs('header', { style: S.header, children: [
    jsxs('div', { children: [
      jsx('h1', { style: S.h1, children: 'Orchestra' }),
      jsx('p', { style: S.sub, children: state.overview
        ? `Routing policy and workflow evidence · revision ${state.overview.revision}${state.dirty ? ' · unsaved draft' : ''}`
        : 'Routing policy and workflow evidence' }),
    ] }),
    jsxs('div', { style: S.row, children: [
      state.overview ? jsx(Badge, { tone: state.overview.policy.enabled ? 'ok' : 'neutral', children: state.overview.policy.enabled ? 'policy enabled' : 'policy disabled' }) : null,
      jsx('button', { type: 'button', style: S.btn(false), disabled: state.refreshing || state.saving || (!state.overview && state.status === 'loading'), onClick: () => void refresh(), children: state.refreshing ? 'Refreshing…' : 'Refresh' }),
    ] }),
  ] })

  const tabs = jsx('div', { role: 'tablist', 'aria-label': 'Orchestra views', style: S.tabs, children: [
    ['overview', 'Overview'], ['settings', 'Settings'],
  ].map(([id, label]) => jsx('button', {
    type: 'button', role: 'tab', id: `orchestra-tab-${id}`, 'aria-selected': state.tab === id, 'aria-controls': `orchestra-panel-${id}`,
    tabIndex: state.tab === id ? 0 : -1, style: S.tab(state.tab === id), onClick: () => dispatch({ type: 'tab/set', tab: id }), children: label,
  }, id)) })

  let body
  if (state.overview) {
    body = state.tab === 'settings'
      ? jsx(SettingsView, { state, dispatch, saveNow, refreshNow })
      : jsx(OverviewView, { overview: state.overview })
  } else if (state.status === 'error') {
    body = jsxs('div', { role: 'alert', style: S.card, children: [
      jsx('p', { style: S.error, children: state.error || 'The Orchestra backend did not respond.' }),
      jsx('div', { children: jsx('button', { type: 'button', style: S.btn(true), onClick: () => void refresh(), children: 'Retry' }) }),
    ] })
  } else {
    body = jsx('p', { style: { ...S.muted, padding: '18px' }, role: 'status', children: 'Loading Orchestra policy and activity…' })
  }

  return jsxs('div', { style: S.page, 'aria-busy': !state.overview && state.status !== 'error' ? true : undefined, children: [
    header,
    state.message && state.tab === 'overview' ? jsx(Banner, { tone: state.message.kind === 'ok' ? 'neutral' : 'bad', children: state.message.text }) : null,
    tabs,
    jsx('div', { id: `orchestra-panel-${state.tab}`, role: 'tabpanel', 'aria-labelledby': `orchestra-tab-${state.tab}`, tabIndex: 0, children: body }),
  ] })
}

const plugin = {
  id: 'orchestra',
  name: 'Orchestra',
  description: 'Live routing policy and workflow evidence for Hermes.',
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
