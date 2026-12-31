// Behavior contract for the Orchestra Desktop half. Run: node --test tests/desktop.test.mjs
// Hermes injects its own React and SDK; deterministic stubs let these pure file
// contracts run in Node without dependencies or a live profile.
import test from 'node:test'
import assert from 'node:assert/strict'
import { registerHooks } from 'node:module'
import { readFileSync } from 'node:fs'
import path from 'node:path'
import { fileURLToPath, pathToFileURL } from 'node:url'

const HERE = path.dirname(fileURLToPath(import.meta.url))
const SOURCE_PATH = path.resolve(process.env.ORCHESTRA_TIMELINE_PLUGIN ?? path.join(HERE, '../desktop/plugin.js'))
const SOURCE = readFileSync(SOURCE_PATH, 'utf8')
const PLUGIN_URL = pathToFileURL(SOURCE_PATH).href

const STUBS = {
  'orchestra-test:sdk': "export const ROUTES_AREA = 'routes'\nexport const SIDEBAR_NAV_AREA = 'sidebar.nav'\n",
  'orchestra-test:react': `
    let hooks
    export function withHooks(next, render) {
      hooks = next
      try { return render() } finally { hooks = undefined }
    }
    export const useEffect = (...args) => hooks.useEffect(...args)
    export const useReducer = (...args) => hooks.useReducer(...args)
    export const useRef = (...args) => hooks.useRef(...args)
  `,
  'orchestra-test:jsx': 'export const Fragment = Symbol.for("react.fragment")\nexport function jsx(type, props, key) { return { type, props: props || {}, key } }\nexport const jsxs = jsx\n',
}
registerHooks({
  resolve(specifier, context, nextResolve) {
    if (specifier === '@hermes/plugin-sdk') return { url: 'orchestra-test:sdk', shortCircuit: true }
    if (specifier === 'react') return { url: 'orchestra-test:react', shortCircuit: true }
    if (specifier === 'react/jsx-runtime') return { url: 'orchestra-test:jsx', shortCircuit: true }
    return nextResolve(specifier, context)
  },
  load(url, context, nextLoad) {
    if (STUBS[url]) return { format: 'module', source: STUBS[url], shortCircuit: true }
    if (url === PLUGIN_URL) return { format: 'module', source: SOURCE, shortCircuit: true }
    return nextLoad(url, context)
  },
})

const mod = await import(PLUGIN_URL)
const action = (type, payload = {}) => ({ type, ...payload })
const A_TYPE = { loadStart: 'load/start', loadOk: 'load/ok', loadFail: 'load/fail', tab: 'tab/set',
  number: 'draft/number', alias: 'draft/alias', json: 'draft/json', format: 'draft/format', discard: 'draft/discard',
  saveStart: 'save/start', saveOk: 'save/ok', saveUnverified: 'save/unverified', saveFail: 'save/fail', saveAmbiguous: 'save/ambiguous' }

// The live routing checkbox and its dedicated setter are gone; edit the legacy field via the policy JSON editor.
function setDraftEnabled(state, value) {
  return mod.reducer(state, action(A_TYPE.json, { text: mod.dumpPolicy({ ...state.draft, enabled: value }) }))
}

function alias(overrides = {}) {
  return {
    provider: 'custom:local', model: 'qwen-fast', vision: false, context_tokens: 32768, reasoning_effort: 'low',
    enabled: true, availability: 'configured', request_limit: 5, window_seconds: 3600, ...overrides,
  }
}

function policy(overrides = {}) {
  return {
    enabled: false, max_parallel: 4, max_brief_bytes: 12000,
    aliases: { fast: alias(), smart: alias({ model: 'qwen-smart', vision: true, availability: 'manual', reasoning_effort: null }) },
    roles: { scout: ['fast', 'smart'], coder: ['fast'] },
    ...overrides,
  }
}

function overview(overrides = {}) {
  return {
    ok: true, revision: 3, policy: policy(),
    active: [{ alias: 'fast', used: 2, limit: 5 }, { alias: 'smart', used: 0, limit: 0 }],
    events: [{ id: 9, at: 1766200000, kind: 'route_admitted', detail: { role: 'scout', reason: 'configured', skipped: [{ alias: 'smart', reason: 'inactive' }] } }],
    runs: [{
      id: 'a'.repeat(32), version: 2, revision: 3, workflow: 'feature', state: 'verifying', policy_stale: false, blocked_from: null,
      artifact: 'b'.repeat(64),
      evidence: { artifact: 'b'.repeat(64), revision: 3, checks: {
        requirements_defined: { outcome: 'pass', actor: 'operator' },
        implementation_complete: { outcome: 'not_verified', actor: null },
        tests_added: { outcome: 'not_verified', actor: null }, tests_pass: { outcome: 'not_verified', actor: null },
      }, approval: null },
    }],
    workflows: [{ id: 'feature', title: 'Feature', checks: ['requirements_defined', 'implementation_complete', 'tests_added', 'tests_pass'] }],
    ...overrides,
  }
}

function loaded(overrides = {}) {
  const normalized = mod.normalizeOverview(overview(overrides))
  assert.equal(normalized.ok, true, normalized.error)
  return mod.reducer(mod.initialState(), action(A_TYPE.loadOk, { overview: normalized.overview }))
}

test('alias setup creates and edits a validated policy draft without enabling routing', () => {
  let state = loaded({ policy: policy({ aliases: {}, roles: {} }), active: [] })
  const saved = state.overview.policy
  const edit = (type, payload) => { state = mod.reducer(state, action(type, payload)) }
  edit('alias-editor/open', {})
  edit('alias-editor/field', { field: 'name', value: 'local' })
  edit('alias-editor/field', { field: 'provider', value: 'custom:local' })
  edit('alias-editor/apply', {})
  assert.match(state.aliasEditor.error, /model ID/)
  assert.deepEqual(state.draft.aliases, {})
  assert.equal(mod.canSave(state), false)
  edit('alias-editor/field', { field: 'model', value: 'lab/model-v2' })
  edit('alias-editor/apply', {})
  assert.equal(state.aliasEditor, null)
  assert.equal(state.draft.aliases.local.model, 'lab/model-v2')
  assert.equal(state.draft.aliases.local.enabled, false)
  assert.equal(state.draft.aliases.local.availability, 'configured')
  edit('alias-editor/open', { name: 'local' })
  edit('alias-editor/field', { field: 'context_tokens', value: '131072' })
  edit('alias-editor/field', { field: 'vision', value: true })
  edit('alias-editor/apply', {})
  assert.equal(state.draft.aliases.local.context_tokens, 131072)
  assert.equal(state.draft.aliases.local.vision, true)
  assert.equal(state.draft.enabled, false)
  assert.equal(state.overview.policy, saved)
  assert.deepEqual(JSON.parse(state.text), state.draft)
  assert.equal(mod.canSave(state), true)
})

test('renaming an alias updates every role in place and leaves saved policy untouched', () => {
  let state = loaded()
  const saved = state.overview.policy
  const edit = (type, payload) => { state = mod.reducer(state, action(type, payload)) }
  edit('alias-editor/open', { name: 'fast' })
  edit('alias-editor/field', { field: 'name', value: 'smart' })
  edit('alias-editor/apply', {})
  assert.match(state.aliasEditor?.error ?? '', /already exists/)
  edit('alias-editor/field', { field: 'name', value: 'quick' })
  edit('alias-editor/apply', {})
  assert.deepEqual(state.draft.roles.scout, ['quick', 'smart'])
  assert.deepEqual(state.draft.roles.coder, ['quick'])
  assert.deepEqual(state.draft.aliases.quick, saved.aliases.fast)
  assert.equal(Object.hasOwn(state.draft.aliases, 'fast'), false)
  assert.equal(state.overview.policy, saved)
})

test('role setup orders fallbacks and protects referenced aliases', () => {
  let state = loaded({ policy: policy({ roles: {} }) })
  const edit = (type, payload) => { state = mod.reducer(state, action(type, payload)) }
  edit('draft/role', { role: 'scout', operation: 'add', name: 'fast' })
  edit('draft/role', { role: 'scout', operation: 'add', name: 'smart' })
  edit('draft/role', { role: 'scout', operation: 'add', name: 'fast' })
  edit('draft/role', { role: 'scout', operation: 'move', index: 1, delta: -1 })
  assert.deepEqual(state.draft.roles.scout, ['smart', 'fast'])
  edit('alias-editor/open', { name: 'fast' })
  edit('alias-editor/remove', {})
  assert.match(state.aliasEditor.error, /scout/)
  assert.equal(state.draft.aliases.fast.model, 'qwen-fast')
  edit('alias-editor/cancel', {})
  edit('draft/role', { role: 'scout', operation: 'remove', index: 1 })
  edit('alias-editor/open', { name: 'fast' })
  edit('alias-editor/remove', {})
  assert.equal(Object.hasOwn(state.draft.aliases, 'fast'), false)
  edit('draft/role', { role: 'scout', operation: 'remove', index: 0 })
  assert.deepEqual(state.draft.roles, {})
  assert.deepEqual(JSON.parse(state.text), state.draft)
})

test('plugin is opt-in and registers a scoped page + sidebar nav without unsafe imports', () => {
  const p = mod.default
  assert.equal(p.id, 'orchestra')
  assert.equal(p.defaultEnabled, false)
  const registered = []
  p.register({ register: (item) => registered.push(item) })
  const page = registered.find((item) => item.id === 'page')
  const nav = registered.find((item) => item.id === 'nav')
  assert.equal(page.area, 'routes')
  assert.deepEqual(page.data, { path: '/plugins/orchestra' })
  assert.equal(typeof page.render, 'function')
  assert.equal(nav.area, 'sidebar.nav')
  assert.deepEqual(nav.data, { path: '/plugins/orchestra', label: 'Orchestra', codicon: 'circuit-board' })
  const imports = [...SOURCE.matchAll(/^import .* from '([^']+)'/gm)].map((match) => match[1]).sort()
  assert.deepEqual(imports, ['@hermes/plugin-sdk', 'react', 'react/jsx-runtime'])
  for (const banned of ['dangerouslySetInnerHTML', '.innerHTML', 'eval(', 'new Function(', 'fetch(', 'localStorage', 'document.']) {
    assert.equal(SOURCE.includes(banned), false, `unexpected browser door: ${banned}`)
  }
})

test('normalizeOverview reads the live backend contract and bounds untrusted output', () => {
  const result = mod.normalizeOverview(overview({
    events: [{ id: 1, at: 1766200000, kind: 'route_admitted', detail: { note: '<img src=x onerror=alert(1)>' + 'x'.repeat(500) } }],
  }))
  assert.equal(result.ok, true)
  const view = result.overview
  assert.equal(view.revision, 3)
  assert.equal(view.policy.enabled, false)
  assert.equal(view.policy.aliases.fast.model, 'qwen-fast')
  assert.equal(view.active[0].used, 2)
  assert.equal(view.runs[0].passed, 1)
  assert.equal(view.runs[0].total, 4)
  assert.equal(view.runs[0].artifact, 'b'.repeat(64))
  assert.equal(view.events[0].route.reason, '')
  assert.doesNotMatch(JSON.stringify(view.events[0]), /<img src=x/)
  assert.deepEqual(view.workflows[0].checks, ['requirements_defined', 'implementation_complete', 'tests_added', 'tests_pass'])
})

test('normalizeOverview never silently repairs invalid server policy or activity', () => {
  assert.equal(mod.normalizeOverview(null).ok, false)
  assert.equal(mod.normalizeOverview({ ok: false, error: 'unavailable' }).error, 'unavailable')
  assert.equal(mod.normalizeOverview(overview({ revision: -1 })).ok, false)
  const unknownPolicy = policy()
  unknownPolicy.max_inflight = 2
  assert.match(mod.normalizeOverview(overview({ policy: unknownPolicy })).error, /unrecognized policy/)
  const unknownAlias = policy()
  unknownAlias.aliases.fast.max_inflight = 2
  assert.equal(mod.normalizeOverview(overview({ policy: unknownAlias })).ok, false)
  const view = mod.normalizeOverview(overview({ runs: [{ id: 'bad' }], workflows: [{ id: '' }], active: 'x', events: 'x' }))
  assert.equal(view.ok, true)
  assert.deepEqual(view.overview.runs, [])
  assert.deepEqual(view.overview.workflows, [])
  assert.deepEqual(view.overview.active, [])
  assert.deepEqual(view.overview.events, [])
  assert.equal(view.overview.auditAvailable, false)
})

test('policyProblem enforces complete-form engine policy rules', () => {
  assert.equal(mod.policyProblem(policy()), null)
  const effortNone = policy()
  effortNone.aliases.fast.reasoning_effort = 'none'
  assert.equal(mod.policyProblem(effortNone), null)
  assert.equal(mod.normalizeOverview(overview({ policy: effortNone })).ok, true, 'accepts backend effort none')
  const effortUltra = policy()
  effortUltra.aliases.fast.reasoning_effort = 'ultra'
  assert.equal(mod.policyProblem(effortUltra), null)
  const wideContext = policy()
  wideContext.aliases.fast.context_tokens = 10000000
  assert.equal(mod.policyProblem(wideContext), null)
  const tooWide = policy()
  tooWide.aliases.fast.context_tokens = 10000001
  assert.match(mod.policyProblem(tooWide), /context_tokens/)
  assert.match(mod.policyProblem(policy({ max_parallel: 13 })), /max_parallel/)
  assert.match(mod.policyProblem(policy({ max_parallel: true })), /max_parallel/)
  assert.match(mod.policyProblem(policy({ max_brief_bytes: 1023 })), /max_brief_bytes/)
  assert.match(mod.policyProblem(policy({ unknown: 1 })), /Unknown policy field/)
  const urlProvider = policy()
  urlProvider.aliases.fast.provider = 'https://example.invalid/v1'
  assert.match(mod.policyProblem(urlProvider), /provider ID/)
  const inherited = policy()
  inherited.aliases.fast.model = 'inherit'
  assert.match(mod.policyProblem(inherited), /model ID/)
  const longModel = policy()
  longModel.aliases.fast.model = 'm'.repeat(193)
  assert.match(mod.policyProblem(longModel), /model ID/)
  const maxModel = policy()
  maxModel.aliases.fast.model = 'm'.repeat(192)
  assert.equal(mod.policyProblem(maxModel), null)
  const dup = policy()
  dup.aliases.copy = alias({ provider: 'CUSTOM:local' })
  assert.match(mod.policyProblem(dup), /same provider and model/)
  const missing = policy()
  delete missing.aliases.fast.enabled
  assert.match(mod.policyProblem(missing), /missing enabled/)
  const badAvailability = policy()
  badAvailability.aliases.smart.availability = 'paused'
  assert.match(mod.policyProblem(badAvailability), /availability/)
  assert.match(mod.policyProblem(policy({ roles: { coding: ['fast'] } })), /Unknown role/)
  assert.match(mod.policyProblem(policy({ roles: { scout: ['missing'] } })), /not configured/)
  assert.match(mod.policyProblem(policy({ roles: { scout: ['fast', 'fast'] } })), /repeat/)
  assert.match(mod.policyProblem(policy({ roles: { scout: [] } })), /one to four/)
  const tooMany = policy({ aliases: Object.fromEntries(Array.from({ length: 49 }, (_, i) => [`a${i}`, alias({ model: `m${i}` })])) })
  assert.match(mod.policyProblem(tooMany), /at most 48/)
})

test('dirty draft survives refresh, adopts clean updates, and locks on a newer server revision', () => {
  let state = loaded()
  assert.equal(state.status, 'ready')
  assert.equal(state.dirty, false)
  assert.equal(state.baseRevision, 3)
  assert.equal(mod.isStale(state), false)

  state = setDraftEnabled(state, true)
  assert.equal(state.draft.enabled, true)
  assert.equal(state.dirty, true)
  assert.equal(mod.canSave(state), true)
  assert.match(state.text, /"enabled": true/)

  state = mod.reducer(state, action(A_TYPE.json, { text: mod.dumpPolicy(policy()) }))
  assert.equal(state.dirty, false)
  assert.equal(mod.canSave(state), false)

  state = setDraftEnabled(state, true)
  const newer = mod.normalizeOverview(overview({ revision: 4, policy: policy({ max_parallel: 2 }) })).overview
  state = mod.reducer(state, action(A_TYPE.loadOk, { overview: newer }))
  assert.equal(state.overview.revision, 4)
  assert.equal(state.baseRevision, 3)
  assert.equal(state.draft.enabled, true)
  assert.equal(mod.isStale(state), true)
  assert.equal(mod.canSave(state), false)
  state = mod.reducer(state, action(A_TYPE.saveStart))
  state = mod.reducer(state, action(A_TYPE.discard))
  assert.equal(state.baseRevision, 3, 'discard is blocked while saving')

  state = loaded()
  state = mod.reducer(state, action(A_TYPE.loadOk, { overview: newer }))
  assert.equal(state.baseRevision, 4)
  assert.equal(state.draft.max_parallel, 2)
  assert.equal(state.dirty, false)
})

test('JSON and number edits keep one validated draft and block bad input', () => {
  let state = loaded()
  const bad = mod.reducer(state, action(A_TYPE.json, { text: '{"enabled":' }))
  assert.match(bad.jsonError, /JSON syntax/)
  assert.equal(bad.draft.max_parallel, 4)
  assert.equal(mod.canSave(bad), false)

  const invalid = JSON.stringify(policy({ max_parallel: 99 }))
  const rejected = mod.reducer(state, action(A_TYPE.json, { text: invalid }))
  assert.ok(rejected.jsonError)
  assert.equal(rejected.draft.max_parallel, 4)
  assert.equal(mod.isStale(rejected), false)

  const valid = JSON.stringify(policy({ max_parallel: 6 }))
  state = mod.reducer(state, action(A_TYPE.json, { text: valid }))
  assert.equal(state.jsonError, '')
  assert.equal(state.draft.max_parallel, 6)
  assert.equal(state.parallelText, '6')
  assert.equal(state.dirty, true)

  const emptyText = mod.reducer(loaded(), action(A_TYPE.number, { key: 'max_parallel', text: '' }))
  assert.match(mod.numberProblem(emptyText), /Max parallel/)
  assert.equal(emptyText.parallelText, '')
  assert.equal(emptyText.draft.max_parallel, 4)
  assert.equal(mod.canSave(emptyText), false)
  const high = mod.reducer(loaded(), action(A_TYPE.number, { key: 'max_brief_bytes', text: '9' }))
  assert.match(mod.numberProblem(high), /max_brief_bytes/)
  const good = mod.reducer(emptyText, action(A_TYPE.number, { key: 'max_parallel', text: '11' }))
  assert.equal(good.draft.max_parallel, 11)
  assert.equal(mod.numberProblem(good), '')
  assert.match(good.text, /"max_parallel": 11/)
})

test('structured alias controls reject values outside the schema', () => {
  let state = loaded()
  state = mod.reducer(state, action(A_TYPE.alias, { name: 'smart', field: 'enabled', value: false }))
  assert.equal(state.draft.aliases.smart.enabled, false)
  assert.equal(state.dirty, true)
  state = mod.reducer(state, action(A_TYPE.alias, { name: 'smart', field: 'availability', value: 'bogus' }))
  assert.equal(state.draft.aliases.smart.availability, 'manual')
  const unknown = mod.reducer(state, action(A_TYPE.alias, { name: 'absent', field: 'enabled', value: false }))
  assert.equal(unknown, state)
})

test('save transitions distinguish verified, unverified, and failed writes', () => {
  let state = setDraftEnabled(loaded(), true)
  state = mod.reducer(state, action(A_TYPE.saveStart))
  assert.equal(state.saving, true)
  assert.equal(mod.canSave(state), false)
  const saved = mod.normalizeOverview(overview({ revision: 4, policy: { ...policy(), enabled: true } })).overview
  const ok = mod.reducer(state, action(A_TYPE.saveOk, { overview: saved }))
  assert.equal(ok.saving, false)
  assert.equal(ok.baseRevision, 4)
  assert.equal(ok.dirty, false)
  assert.match(ok.message.text, /verified at revision 4/)

  const mismatch = mod.normalizeOverview(overview({ revision: 5, policy: policy({ max_parallel: 2 }) })).overview
  const unverified = mod.reducer(state, action(A_TYPE.saveUnverified, { revision: 4, policy: policy({ enabled: true }), overview: mismatch, error: 'different state' }))
  assert.equal(unverified.savedUnverified, true)
  assert.equal(unverified.baseRevision, 3)
  assert.equal(unverified.overview.revision, 5)
  assert.equal(unverified.dirty, true)
  assert.equal(mod.isStale(unverified), true)

  const failed = mod.reducer(state, action(A_TYPE.saveFail, { error: 'Policy changed' }))
  assert.equal(failed.saving, false)
  assert.equal(failed.message.text, 'Policy changed')
  assert.equal(failed.dirty, true)
})

test('savePolicy PUTs exact revision + policy and only accepts matching policy readback', async () => {
  const calls = []
  const nextPolicy = { ...policy(), enabled: true }
  const ctx = { rest: async (pathName, opts) => {
    calls.push({ pathName, opts })
    if (pathName === '/overview') throw new Error('save verification must not depend on /overview')
    if (pathName === '/policy' && opts?.method === 'PUT') return { ok: true, revision: 4, policy: nextPolicy }
    assert.equal(pathName, '/policy')
    assert.equal(opts, undefined)
    return { ok: true, revision: 4, policy: nextPolicy }
  } }
  const result = await mod.savePolicy(ctx, 3, nextPolicy)
  assert.equal(result.ok, true)
  assert.equal(result.verified, true)
  assert.equal(result.revision, 4)
  assert.deepEqual(calls.map((call) => call.pathName), ['/policy', '/policy'])
  assert.equal(calls[0].opts.method, 'PUT')
  assert.deepEqual(calls[0].opts.body, { revision: 3, policy: nextPolicy })

  const unchanged = { rest: async (pathName, opts) => {
    if (pathName === '/overview') throw new Error('save verification must not depend on /overview')
    if (opts?.method === 'PUT') return { ok: true, revision: 4, policy: nextPolicy }
    assert.equal(pathName, '/policy')
    return { ok: true, revision: 4, policy: nextPolicy }
  } }
  const noOp = await mod.savePolicy(unchanged, 4, nextPolicy)
  assert.equal(noOp.ok, true)
  assert.equal(noOp.revision, 4)
})

test('readPolicy uses the authenticated policy-only endpoint and bounds failures', async () => {
  const calls = []
  const read = await mod.readPolicy({ rest: async (pathName, opts) => {
    calls.push({ pathName, opts })
    return { ok: true, revision: 3, policy: policy() }
  } })
  assert.equal(read.ok, true)
  assert.equal(read.revision, 3)
  assert.deepEqual(read.policy, policy())
  assert.deepEqual(calls, [{ pathName: '/policy', opts: undefined }])
  assert.equal(mod.normalizePolicyReadback(null).ok, false)
  assert.equal(mod.normalizePolicyReadback({ ok: false, error: 'unavailable' }).error, 'unavailable')
  assert.equal(mod.normalizePolicyReadback({ ok: true, revision: -1, policy: policy() }).ok, false)
  assert.equal(mod.normalizePolicyReadback({ ok: true, revision: 3, policy: { bad: true } }).ok, false)
  assert.equal(mod.normalizePolicyReadback({ ok: true, revision: 3, policy: policy() }).ok, true)
  const failed = await mod.readPolicy({ rest: async () => { throw new Error('offline ' + 'x'.repeat(400)) } })
  assert.equal(failed.ok, false)
  assert.ok(failed.error.length <= 240)
})

test('savePolicy reports unverified readback and never retries or rebases', async () => {
  const nextPolicy = { ...policy(), enabled: true }
  let calls = 0
  const ctx = { rest: async (pathName, opts) => {
    calls += 1
    if (pathName === '/policy' && opts?.method === 'PUT') return { ok: true, revision: 4, policy: nextPolicy }
    assert.equal(pathName, '/policy')
    return { ok: true, revision: 5, policy: policy({ max_parallel: 2 }) }
  } }
  const result = await mod.savePolicy(ctx, 3, nextPolicy)
  assert.equal(result.ok, false)
  assert.equal(result.saved, true)
  assert.equal(result.verified, false)
  assert.equal(result.readback.revision, 5)
  assert.equal(result.overview, undefined)
  assert.match(result.error, /Not verified/)
  assert.equal(calls, 2)

  const readError = { rest: async (pathName, opts) => {
    if (pathName === '/policy' && opts?.method === 'PUT') return { ok: true, revision: 4, policy: nextPolicy }
    throw new Error('backend offline')
  } }
  const partial = await mod.savePolicy(readError, 3, nextPolicy)
  assert.equal(partial.saved, true)
  assert.equal(partial.verified, false)
  assert.match(partial.error, /backend offline/)

  const refusalBody = JSON.stringify({ ok: false, code: 'orchestra_policy_not_written', error: 'Policy changed; refresh and reapply your changes.' })
  const refusedError = Object.assign(new Error(`409: ${refusalBody}`), { statusCode: 409 })
  const refused = async () => { throw refusedError }
  let attempts = 0
  const fail = await mod.savePolicy({ rest: async () => { attempts += 1; return refused() } }, 3, nextPolicy)
  assert.equal(fail.ok, false)
  assert.equal(fail.saved, false)
  assert.equal(fail.ambiguous, false)
  assert.match(fail.error, /Policy changed/)
  assert.equal(attempts, 1)

  const timeout = await mod.savePolicy({ rest: async () => { throw new Error('Timed out connecting to Hermes backend after 30000ms') } }, 3, nextPolicy)
  assert.equal(timeout.ok, false)
  assert.equal(timeout.saved, false)
  assert.equal(timeout.verified, false)
  assert.equal(timeout.ambiguous, true)
  assert.deepEqual(timeout.policy, nextPolicy)
  assert.match(timeout.error, /outcome is unknown/i)
  assert.equal(timeout.overview, undefined)

  const malformedSuccess = await mod.savePolicy({ rest: async () => ({ ok: true }) }, 3, nextPolicy)
  assert.equal(malformedSuccess.ambiguous, true)
  assert.equal(malformedSuccess.saved, false)
  assert.match(malformedSuccess.error, /malformed success response/i)

  const malformed = await mod.savePolicy({ rest: async () => ({ ok: false, error: 'bad shape' }) }, 3, nextPolicy)
  assert.equal(malformed.ok, false)
  assert.equal(malformed.saved, false)
  assert.equal(malformed.ambiguous, true)
})

test('savePolicy keeps the draft locked for a generic intermediary error at a policy refusal status', async () => {
  const requested = { ...policy(), enabled: true }
  for (const status of [409, 413, 415, 422]) {
    const result = await mod.savePolicy({ rest: async () => {
      throw new Error(`${status}: {"ok":false,"error":"Upstream request failed."}`)
    } }, 3, requested)
    assert.equal(result.ambiguous, true, `generic ${status} cannot prove the save failed`)
    assert.deepEqual(result.policy, requested)
  }
})

test('savePolicy recognizes definitive policy refusals through the Hermes Electron API bridge', async () => {
  const requested = { ...policy(), enabled: true }
  const prefix = "Error invoking remote method 'hermes:api': Error: "
  const error = 'Policy changed; refresh and reapply your changes.'
  const marked = JSON.stringify({ ok: false, code: 'orchestra_policy_not_written', error })
  const result = await mod.savePolicy({ rest: async () => { throw new Error(`${prefix}409: ${marked}`) } }, 3, requested)
  assert.equal(result.ambiguous, false, 'The Electron renderer wrapper preserves the known refusal')
  assert.equal(result.error, error)

  for (const message of [
    `${prefix}409: ${JSON.stringify({ ok: false, error })}`,
    `${prefix}408: ${marked}`,
    `Error invoking remote method 'hermes:connection': Error: 409: ${marked}`,
    `${prefix}${prefix}409: ${marked}`,
    `Unexpected error: ${prefix}409: ${marked}`,
  ]) {
    const failed = await mod.savePolicy({ rest: async () => { throw new Error(message) } }, 3, requested)
    assert.equal(failed.ambiguous, true)
    assert.deepEqual(failed.policy, requested)
  }
})

test('savePolicy only treats bounded policy-endpoint refusals as definitive', async () => {
  const requested = { ...policy(), enabled: true }
  const envelope = (status, error, extra = {}) => Object.assign(
    new Error(`${status}: ${JSON.stringify({ ok: false, code: 'orchestra_policy_not_written', error, ...extra })}`), { statusCode: status })
  const definitive = [
    [409, 'Policy changed; refresh and reapply your changes.'],
    [422, 'max_parallel must be an integer from 1 to 12.'],
    [413, 'Policy request exceeds 64 KiB.'],
    [415, 'Send application/json.'],
  ]
  for (const [status, message] of definitive) {
    const result = await mod.savePolicy({ rest: async () => { throw envelope(status, message) } }, 3, requested)
    assert.equal(result.ok, false, `${status} contract refusal`)
    assert.equal(result.saved, false)
    assert.equal(result.verified, false)
    assert.equal(result.ambiguous, false, `${status} contract refusal must be definitive`)
    assert.equal(result.error, message)
  }
  const ambiguousErrors = [
    envelope(409, 'Request failed.', { code: 'other_request_not_written' }),
    envelope(409, 'Request failed.', { detail: 'unexpected' }),
    envelope(409, 42),
    envelope(409, 'x'.repeat(241)),
    Object.assign(new Error(envelope(409, 'Policy changed.').message), { statusCode: 403 }),
    new Error(envelope(409, 'Policy changed.').message + ' '.repeat(2048)),
    envelope(408, 'Request timed out.'),
    new Error('403: {"detail":"Forbidden"}'),
    Object.assign(new Error('404: Not Found'), { statusCode: 404 }),
    new Error('429: {"ok":false,"error":"Too many requests."}'),
    new Error('400: {"ok":false,"error":"Bad request."}'),
    new Error('409: Policy changed; refresh and reapply your changes.'),
    new Error('409: {"error":"Policy changed."}'),
    new Error('409: {"ok":false,"error":"Policy changed.","detail":"extra"}'),
  ]
  for (const error of ambiguousErrors) {
    const result = await mod.savePolicy({ rest: async () => { throw error } }, 3, requested)
    assert.equal(result.ok, false, error.message.slice(0, 40))
    assert.equal(result.saved, false)
    assert.equal(result.verified, false)
    assert.equal(result.ambiguous, true, `must stay ambiguous: ${error.message.slice(0, 80)}`)
    assert.deepEqual(result.policy, requested)
  }
  const resolvedBody = await mod.savePolicy({ rest: async () => ({ ok: false, code: 'orchestra_policy_not_written', error: 'Policy changed.' }) }, 3, requested)
  assert.equal(resolvedBody.ambiguous, true, 'a resolved ok:false is not a policy-endpoint HTTP refusal')
})

test('readOverview returns bounded errors instead of throwing', async () => {
  const errored = await mod.readOverview({ rest: async () => { throw new Error('offline ' + 'x'.repeat(400)) } })
  assert.equal(errored.ok, false)
  assert.ok(errored.error.length <= 240)
  const ok = await mod.readOverview({ rest: async () => overview() })
  assert.equal(ok.ok, true)
  assert.equal(ok.overview.revision, 3)
})

test('identifier parity and secret redaction match the Python policy boundary', () => {
  for (const bad of ['http://example', 'https:/example.invalid/models', 'hTtPs:example.invalid/models',
    'HTTP:fixture-host', 'file://model', 'file:/tmp/fixture', 'FiLe:/tmp/fixture',
    '127.0.0.1:8080/v1', '192.0.2.1:80', 'LOCALHOST:3000/v1', 'dev.example.invalid:8443/v1',
    'MaIlTo:ops@example.invalid', 'Wss:example.invalid/socket', 'ftp:example.invalid/files',
    'ws:/example.invalid/socket',
    'file:C:/fixtures/model', 'FiLe:z:/fixtures/model', 'file:C:\\fixtures\\model',
    'C:/route', 'C:\\route', '/tmp/route', '\\server\\share',
    'sk-proj-abc', '«redacted:sk_live_…»', 'ghp_' + 'a'.repeat(20), 'AKIA' + 'A'.repeat(16), 'https://example.invalid/v1',
    'org/sk-proj-abc', 'skills/deep/ghp_' + 'a'.repeat(20)]) {
    for (const field of ['provider', 'model']) {
      const candidate = policy()
      candidate.aliases.fast[field] = bad
      assert.ok(mod.policyProblem(candidate), `${field}=${bad} should be refused`)
    }
  }
  const valid = policy()
  valid.aliases.fast.provider = 'custom:local'
  valid.aliases.fast.model = 'qwen:latest'
  assert.equal(mod.policyProblem(valid), null)
  valid.aliases.fast.provider = 'file:x'
  valid.aliases.fast.model = 'data:tag'
  assert.equal(mod.policyProblem(valid), null, 'namespaced legacy identifiers stay valid')
  valid.aliases.fast.model = 'file:x'
  assert.equal(mod.policyProblem(valid), null, 'a colon label without an absolute path stays valid')
  valid.aliases.fast.model = 'file:cpu/model'
  assert.equal(mod.policyProblem(valid), null, 'a multi-character namespace is not a drive letter')
  for (const model of ['custom:local', 'llama:7', 'registry.example:local', 'namespaced:8080tag',
    'custom:person@revision']) {
    valid.aliases.fast.model = model
    assert.equal(mod.policyProblem(valid), null, `legitimate pinned model ${model} stays valid`)
  }
  valid.aliases.fast.provider = 'p'
  valid.aliases.fast.model = 'org/task-model'
  assert.equal(mod.policyProblem(valid), null, 'sk- inside a normal word is not a credential')
  valid.aliases.fast.model = 'org/model:tag'
  assert.equal(mod.policyProblem(valid), null)
  assert.equal(mod.safeText('token «redacted:sk-…» and ghp_' + 'a'.repeat(20)), 'token «redacted:sk-…» and [redacted]')
  assert.equal(mod.errorText('failed with «redacted:sk_live_…»'), 'failed with «redacted:sk_live_…»')
  const redacted = mod.normalizeOverview(overview({
    events: [{ id: 1, at: 1766200000, kind: 'route_refused', detail: { note: 'credential AKIA' + 'A'.repeat(16) } }],
  }))
  assert.equal(redacted.ok, true)
  assert.doesNotMatch(JSON.stringify(redacted.overview.events[0]), /credential|AKIA/)
})

test('Desktop rejects additional credential families and redacts them from text', () => {
  const samples = ['sk_test_', 'ghs_', 'ghu_', 'ghr_', 'glpat-'].map(prefix => `${prefix}fixture`)
  samples.push('ai' + 'za' + 'z'.repeat(35))
  for (const [index, sample] of samples.entries()) {
    const alias = policy().aliases.fast
    for (const [field, aliases] of [
      ['alias', { [sample]: alias }],
      ['provider', { route: { ...alias, provider: `custom:${sample}` } }],
      ['model', { route: { ...alias, model: `org/nested/${sample.toUpperCase()}` } }],
    ]) {
      const problem = mod.policyProblem({ ...policy(), aliases, roles: {} })
      assert.ok(problem, `fixture ${index} at ${field}`)
      assert.ok(!problem.toLowerCase().includes(sample), `fixture ${index} should not be echoed`)
    }
    assert.equal(mod.safeText(`failed with (${sample.toUpperCase()})`), 'failed with ([redacted])')
  }
})

test('normalizeOverview preserves configured alias identities in activity', () => {
  const configured = policy()
  configured.aliases = { 'task-run': { ...configured.aliases.fast, model: 'org/task-model' } }
  configured.roles = { scout: ['task-run'] }
  const result = mod.normalizeOverview(overview({
    policy: configured,
    active: [{ alias: 'task-run', used: 4, limit: 5 }],
    events: [{ kind: 'route_admitted', detail: { alias: 'task-run', model: 'org/task-model' } }],
  }))
  assert.equal(result.ok, true)
  assert.deepEqual(result.overview.active, [{ alias: 'task-run', used: 4, limit: 5 }])
  assert.equal(result.overview.events[0].route.alias, 'task-run')
  assert.doesNotMatch(JSON.stringify(result.overview.events[0]), /org\/task-model/)
})

test('normalizeOverview bounds counters and only trusts bound operator approvals', () => {
  const base = overview()
  base.active = [{ alias: 'fast', used: -1, limit: -2 }, { alias: 'smart', used: 1.5, limit: 3 }]
  base.events = [{ id: -1, at: -5, kind: 'x', detail: null }, { id: 2, at: 10, kind: 'y', detail: null }]
  base.runs = [{ ...overview().runs[0],
    evidence: { artifact: 'b'.repeat(64), revision: 3, checks: {
      requirements_defined: { outcome: 'pass', actor: 'operator' }, implementation_complete: { outcome: 'pass', actor: 'operator' },
      tests_added: { outcome: 'pass', actor: 'host' }, tests_pass: { outcome: 'pass', actor: 'host' },
    }, approval: { actor: 'operator', artifact: 'b'.repeat(64), revision: 3, decision: 'approved' } },
  }]
  let view = mod.normalizeOverview(base).overview
  assert.deepEqual(view.active.map((row) => [row.used, row.limit]), [[null, null], [null, 3]])
  assert.equal(view.events[0].id, null)
  assert.equal(view.events[0].at, null)
  assert.equal(view.runs[0].passed, 4, 'trusted operator/host passes count')
  assert.equal(view.runs[0].total, 4)
  assert.equal(view.runs[0].approval, false, 'approval on a verifying run is not trusted')
  base.runs[0].state = 'ready'
  view = mod.normalizeOverview(base).overview
  assert.equal(view.runs[0].approval, true)
  base.runs[0].evidence.approval.artifact = 'c'.repeat(64)
  assert.equal(mod.normalizeOverview(base).overview.runs[0].approval, false)
  base.runs[0].evidence.approval.artifact = 'b'.repeat(64)
  base.runs[0].evidence.approval.revision = 2
  assert.equal(mod.normalizeOverview(base).overview.runs[0].approval, false)
  base.runs[0].evidence.approval.revision = 3
  assert.equal(mod.normalizeOverview(base).overview.runs[0].approval, true)
  for (const invalid of [undefined, null, -1, 1.5, '3']) {
    base.runs[0].revision = invalid
    base.runs[0].evidence.approval.revision = invalid
    assert.equal(mod.normalizeOverview(base).overview.runs[0].approval, false)
  }
  base.runs[0].revision = 3
  base.runs[0].evidence.approval.revision = 3
  base.runs[0].state = 'blocked'
  assert.equal(mod.normalizeOverview(base).overview.runs[0].approval, false)
})

test('incomplete or misbound workflow evidence cannot be reported as approved', () => {
  const run = () => ({ ...overview().runs[0], state: 'ready', evidence: {
    artifact: 'b'.repeat(64), revision: 3,
    checks: Object.fromEntries(overview().workflows[0].checks.map(id => [id, { outcome: 'pass', actor: 'host' }])),
    approval: { actor: 'operator', artifact: 'b'.repeat(64), revision: 3, decision: 'approved' },
  } })
  for (const change of [
    r => { r.evidence.revision = 2 },
    r => { r.evidence.artifact = 'c'.repeat(64) },
    r => { delete r.evidence.checks.tests_pass },
    r => { r.evidence.checks.unlisted = { outcome: 'pass', actor: 'host' } },
    r => { r.evidence.checks.tests_pass.actor = 'agent' },
    r => { r.evidence.checks.tests_pass.actor = ['host'] },
    r => { r.evidence.checks.tests_pass.outcome = ['pass'] },
    r => { r.evidence.checks.tests_pass.outcome = 'bogus' },
  ]) {
    const input = run()
    change(input)
    const [normalized] = mod.normalizeOverview({ ...overview(), runs: [input] }).overview.runs
    assert.equal(normalized.approval, false)
    assert.equal(normalized.checks, null)
  }
})

test('tab keyboard navigation follows ARIA wrap and Home/End semantics', () => {
  assert.equal(mod.nextTab('overview', 'ArrowRight'), 'timeline')
  assert.equal(mod.nextTab('overview', 'ArrowLeft'), 'settings')
  assert.equal(mod.nextTab('settings', 'ArrowRight'), 'overview')
  assert.equal(mod.nextTab('settings', 'ArrowLeft'), 'timeline')
  assert.equal(mod.nextTab('settings', 'Home'), 'overview')
  assert.equal(mod.nextTab('overview', 'End'), 'settings')
  for (const key of ['Enter', ' ', 'Tab', 'Escape', 'ArrowUp', undefined]) assert.equal(mod.nextTab('overview', key), null)
  assert.equal(mod.nextTab('missing', 'ArrowRight'), null)
})

test('draft edits and discard are locked while saving or verification is pending', () => {
  let state = setDraftEnabled(loaded(), true)
  state = mod.reducer(state, action(A_TYPE.saveStart))
  for (const next of [
    setDraftEnabled(state, false),
    mod.reducer(state, action(A_TYPE.number, { key: 'max_parallel', text: '9' })),
    mod.reducer(state, action(A_TYPE.alias, { name: 'smart', field: 'enabled', value: false })),
    mod.reducer(state, action(A_TYPE.json, { text: mod.dumpPolicy(policy()) })),
    mod.reducer(state, action(A_TYPE.format)),
    mod.reducer(state, action(A_TYPE.discard)),
  ]) assert.equal(next, state)

  let unverified = setDraftEnabled(loaded(), true)
  unverified = mod.reducer(unverified, action(A_TYPE.saveStart))
  unverified = mod.reducer(unverified, action(A_TYPE.saveUnverified, {
    revision: 4, policy: { ...policy(), enabled: true }, overview: null, error: 'readback offline',
  }))
  assert.equal(unverified.savedUnverified, true)
  assert.equal(mod.canSave(unverified), false)
  for (const next of [
    setDraftEnabled(unverified, false),
    mod.reducer(unverified, action(A_TYPE.json, { text: mod.dumpPolicy(policy()) })),
    mod.reducer(unverified, action(A_TYPE.discard)),
  ]) assert.equal(next, unverified)
})

test('unverified saves never fabricate server state and refresh reconciles honestly', () => {
  const requested = { ...policy(), enabled: true }
  let state = setDraftEnabled(loaded(), true)
  state = mod.reducer(state, action(A_TYPE.saveStart))
  state = mod.reducer(state, action(A_TYPE.saveUnverified, {
    revision: 4, policy: requested, overview: null, error: 'readback offline',
  }))
  assert.equal(state.overview.revision, 3, 'no fabricated revisioned overview')
  assert.deepEqual(state.overview.policy, policy())
  assert.equal(state.pendingSave.revision, 4)
  assert.deepEqual(state.pendingSave.policy, requested)
  assert.equal(state.baseRevision, 3)
  assert.equal(state.dirty, true)

  const matching = mod.normalizeOverview(overview({ revision: 4, policy: requested })).overview
  const verified = mod.reducer(state, action(A_TYPE.loadOk, { overview: matching }))
  assert.equal(verified.savedUnverified, false)
  assert.equal(verified.pendingSave, null)
  assert.equal(verified.baseRevision, 4)
  assert.equal(verified.overview.revision, 4)
  assert.equal(verified.dirty, false)
  assert.match(verified.message.text, /verified at revision 4/i)

  const differing = mod.normalizeOverview(overview({ revision: 5, policy: policy({ max_parallel: 2 }) })).overview
  const mismatch = mod.reducer(state, action(A_TYPE.loadOk, { overview: differing }))
  assert.equal(mismatch.savedUnverified, true)
  assert.equal(mismatch.overview.revision, 5)
  assert.equal(mismatch.baseRevision, 3)
  assert.deepEqual(mismatch.draft, requested)
  assert.equal(mismatch.dirty, true)
  assert.equal(mod.canSave(mismatch), false)
  assert.equal(mismatch.message.kind, 'error')
  assert.match(mismatch.message.text, /could not be verified/)

  const afterFail = mod.reducer(state, action(A_TYPE.saveFail, { error: 'refused' }))
  assert.equal(afterFail.saving, false)
  assert.equal(afterFail.savedUnverified, false)
  assert.equal(afterFail.pendingSave, null)
})

test('ambiguous saves keep the draft locked and refresh reconciles both outcomes', () => {
  const requested = { ...policy(), enabled: true }
  let state = setDraftEnabled(loaded(), true)
  state = mod.reducer(state, action(A_TYPE.saveStart))
  assert.equal(state.saving, true)
  state = mod.reducer(state, action(A_TYPE.saveAmbiguous, { error: 'Save outcome is unknown.' }))
  assert.equal(state.saving, false)
  assert.equal(state.savedUnverified, true)
  assert.equal(state.pendingSave.revision, 4)
  assert.deepEqual(state.pendingSave.policy, requested)
  assert.equal(state.overview.revision, 3)
  assert.equal(state.baseRevision, 3)
  assert.deepEqual(state.draft, requested)
  assert.equal(state.dirty, true)
  assert.match(state.message.text, /unknown/)
  assert.equal(mod.canSave(state), false)
  assert.match(mod.settingsStatus(state), /Verification required/)
  assert.equal(setDraftEnabled(state, false), state)
  assert.equal(mod.reducer(state, action(A_TYPE.discard)), state)

  const committed = mod.normalizeOverview(overview({ revision: 4, policy: requested })).overview
  const afterCommit = mod.reducer(state, action(A_TYPE.loadOk, { overview: committed }))
  assert.equal(afterCommit.savedUnverified, false)
  assert.equal(afterCommit.baseRevision, 4)
  assert.equal(afterCommit.overview.revision, 4)
  assert.deepEqual(afterCommit.draft, requested)
  assert.equal(afterCommit.dirty, false)
  assert.equal(afterCommit.message.kind, 'ok')
  assert.match(afterCommit.message.text, /verified at revision 4/i)

  const notCommitted = mod.normalizeOverview(overview({ revision: 3, policy: policy() })).overview
  const afterReadback = mod.reducer(state, action(A_TYPE.loadOk, { overview: notCommitted }))
  assert.equal(afterReadback.savedUnverified, true)
  assert.equal(afterReadback.baseRevision, 3)
  assert.deepEqual(afterReadback.draft, requested)
  assert.equal(afterReadback.dirty, true)
  assert.equal(mod.canSave(afterReadback), false)
  assert.match(mod.settingsStatus(afterReadback), /Saving locked/)
  assert.match(afterReadback.message.text, /could not be verified.*revision 3/i)
  const laterCommit = mod.reducer(afterReadback, action(A_TYPE.loadOk, { overview: committed }))
  assert.equal(laterCommit.savedUnverified, false)
  assert.deepEqual(laterCommit.overview.policy, requested)
  const discarded = mod.reducer(afterReadback, action(A_TYPE.discard))
  assert.equal(discarded.savedUnverified, false)
  assert.equal(discarded.pendingSave, null)
  assert.deepEqual(discarded.draft, policy())
})

test('policy-only verification and reconciliation keep activity explicitly unavailable', () => {
  const requested = { ...policy(), enabled: true }
  const policyOnly = mod.policyOnlyOverview(4, requested, 'Stored audit event is invalid.')
  assert.equal(policyOnly.revision, 4)
  assert.deepEqual(policyOnly.policy, requested)
  assert.equal(policyOnly.activityAvailable, false)
  assert.equal(policyOnly.activityError, 'Stored audit event is invalid.')

  let state = setDraftEnabled(loaded(), true)
  state = mod.reducer(state, action(A_TYPE.saveStart))
  state = mod.reducer(state, action(A_TYPE.saveOk, { revision: 4, policy: requested }))
  assert.equal(state.saving, false)
  assert.equal(state.baseRevision, 4)
  assert.equal(state.dirty, false)
  assert.equal(state.savedUnverified, false)
  assert.equal(state.overview.activityAvailable, false)
  assert.deepEqual(state.overview.policy, requested)
  assert.match(state.message.text, /verified at revision 4/i)

  let pending = setDraftEnabled(loaded(), true)
  pending = mod.reducer(pending, action(A_TYPE.saveStart))
  pending = mod.reducer(pending, action(A_TYPE.saveAmbiguous, { error: 'Save outcome is unknown.' }))
  const committed = mod.reducer(pending, action(A_TYPE.loadOk, { overview: policyOnly }))
  assert.equal(committed.savedUnverified, false)
  assert.equal(committed.pendingSave, null)
  assert.equal(committed.baseRevision, 4)
  assert.equal(committed.dirty, false)
  assert.equal(committed.overview.activityAvailable, false)
  assert.deepEqual(committed.draft, requested)
  assert.match(committed.message.text, /verified at revision 4/i)

  const notCommitted = mod.policyOnlyOverview(3, policy(), 'Stored workflow run is invalid.')
  const mismatch = mod.reducer(pending, action(A_TYPE.loadOk, { overview: notCommitted }))
  assert.equal(mismatch.savedUnverified, true)
  assert.equal(mismatch.pendingSave.conflict, true)
  assert.equal(mismatch.baseRevision, 3)
  assert.equal(mismatch.dirty, true)
  assert.equal(mismatch.overview.activityAvailable, false)
  assert.equal(mod.canSave(mismatch), false)
  assert.match(mismatch.message.text, /could not be verified.*revision 3/i)
  const discarded = mod.reducer(mismatch, action(A_TYPE.discard))
  assert.equal(discarded.savedUnverified, false)
  assert.equal(discarded.pendingSave, null)
  assert.equal(discarded.overview.activityAvailable, false)
  assert.deepEqual(discarded.draft, policy())
})

const { withHooks } = await import('orchestra-test:react')
const flushRequests = () => new Promise((resolve) => setImmediate(resolve))

function* elements(node) {
  if (Array.isArray(node)) {
    for (const child of node) yield* elements(child)
  } else if (node?.props) {
    yield node
    yield* elements(node.props.children)
    // Stateful child owns a different hook scope; test it with its own harness.
    if (typeof node.type === 'function' && ![mod.RouteSimulator, mod.RouteIntake, mod.BatchRouteRehearsal, mod.RouteActivitySearch].includes(node.type)) {
      yield* elements(node.type(node.props))
    }
  }
}

function mountPanel(ctx, { runAliasAutosave = false, runProviderHealth = false, runProjects = false } = {}) {
  let state, effect, aliasEffect, aliasState, effectIndex, healthEffect, healthDeps, stopHealth, projectsEffect, projectsDeps
  let autosave = runAliasAutosave
  const refs = []
  let refIndex = 0
  const hooks = {
    useEffect: (setup, dependencies) => {
      const index = effectIndex++
      if (index === 0) effect ??= setup
      else if (index === 1 && autosave && dependencies[0] !== aliasState) {
        aliasState = dependencies[0]
        aliasEffect = setup
      } else if (index === 2 && runProviderHealth && !dependencies.every((value, i) => value === healthDeps?.[i])) {
        healthDeps = dependencies
        healthEffect = setup
      } else if (index === 3 && runProjects && !dependencies.every((value, i) => value === projectsDeps?.[i])) {
        projectsDeps = dependencies
        projectsEffect = setup
      }
    },
    useReducer: (reducer, value, init) => [state ??= init(value), (action) => { state = reducer(state, action) }],
    useRef: (value) => refs[refIndex++] ??= { current: value },
  }
  function panel() {
    refIndex = effectIndex = 0
    const result = withHooks(hooks, () => mod.OrchestraPanel({ ctx }))
    const pending = aliasEffect
    aliasEffect = undefined
    pending?.()
    const pendingProjects = projectsEffect
    projectsEffect = undefined
    pendingProjects?.()
    if (healthEffect) {
      stopHealth?.()
      stopHealth = healthEffect()
      healthEffect = undefined
    }
    return result
  }
  function find(type, children) {
    for (const node of elements(panel())) {
      if (node.type === type && (children === undefined || node.props.children === children || node.props['aria-label'] === children
        || (type === 'th' && node.props.children?.props?.children === children))) return node.props
    }
  }
  const button = (label) => find('button', label)
  panel()
  const unmount = effect()
  button('Settings').onClick()
  return {
    button,
    find,
    click(label) {
      const target = button(label)
      assert.ok(target && !target.disabled, `${label} should be available`)
      target.onClick()
    },
    editor: () => find('textarea', 'Full policy JSON'),
    briefInput: () => [...elements(panel())].find(({ type, props }) => type === 'input' && props.max === 64000).props,
    parallelInput: () => [...elements(panel())].find(({ type, props }) => type === 'input' && props.max === 12).props,
    snapshot: () => find(mod.SettingsView).state,
    runAutosave() { autosave = true; panel() },
    unmount() { stopHealth?.(); unmount() },
  }
}

test('provider health is read-only and a failed poll removes Offline without losing a draft', async (t) => {
  t.mock.timers.enable({ apis: ['setTimeout'] })
  const committed = policy({ provider_guard: { provider: 'custom:local', check_availability: true } })
  const calls = []
  let result = { supported: true, revision: 3, provider: 'custom:local', status: 'offline' }
  const panel = mountPanel({ rest: async (...args) => {
    calls.push(args)
    if (args[0] === '/overview') return overview({ policy: committed })
    if (args[0] === '/policy') return { ok: true, revision: 3, policy: committed }
    assert.equal(args[0], '/provider-health')
    if (result instanceof Error) throw result
    return result
  } }, { runProviderHealth: true })
  t.after(panel.unmount)
  await flushRequests()
  panel.snapshot()
  await flushRequests()
  assert.deepEqual(calls.filter(([url]) => url === '/provider-health'), [['/provider-health', { timeoutMs: 6000 }]])
  assert.equal(panel.button('fast status: Offline')?.disabled, true)
  panel.briefInput().onChange({ target: { value: '14000' } })
  result = new Error('unavailable')
  t.mock.timers.tick(30_000)
  await flushRequests()
  assert.ok(panel.button('fast status: enabled'))
  assert.equal(panel.snapshot().draft.max_brief_bytes, 14000)
  assert.equal(panel.snapshot().dirty, true)
  assert.equal(calls.some(([, options]) => options?.method && options.method !== 'GET'), false)
  assert.equal(calls.filter(([url]) => url === '/provider-health').length, 2)
})

test('alias autosave excludes unfinished provider input and each structured commit is verified', async (t) => {
  let revision = 3
  let committed = policy()
  const writes = []
  const panel = mountPanel({ rest: async (url, options) => {
    if (url === '/overview') return overview({ revision, policy: committed })
    if (url === '/provider-health') return { supported: true, revision, provider: null, status: 'unknown' }
    assert.equal(url, '/policy')
    if (options?.method === 'PUT') {
      assert.equal(options.body.revision, revision)
      writes.push(options.body.policy)
      committed = options.body.policy
      revision += 1
    }
    return { ok: true, revision, policy: committed }
  } }, { runProviderHealth: true })
  t.after(panel.unmount)
  await flushRequests()
  panel.snapshot()
  await flushRequests()
  const change = (label, target) => {
    const input = panel.find('input', label)
    assert.ok(input && !input.disabled, `${label} should be available`)
    input.onChange({ target })
  }
  change('Hermes provider', { value: 'custom:my-local' })
  change('Check availability', { checked: true })
  change('Limit distinct models', { checked: true })
  change('Provider model limit', { value: '1.5' })
  assert.equal(panel.button('Save policy').disabled, true)
  panel.briefInput().onChange({ target: { value: '14000' } })
  panel.click('fast status: enabled')
  panel.runAutosave()
  await flushRequests()
  assert.equal(writes.length, 1)
  assert.equal(writes[0].aliases.fast.enabled, false)
  assert.equal(writes[0].provider_guard, undefined)
  assert.equal(writes[0].max_brief_bytes, 12000)
  assert.equal(panel.find('input', 'Provider model limit').value, '1.5')
  assert.equal(panel.find('input', 'Check availability').checked, true)
  assert.equal(panel.snapshot().draft.max_brief_bytes, 14000)
  const limit = panel.find('input', 'Provider model limit')
  limit.onChange({ target: { value: '8' } })
  limit.onBlur()
  panel.snapshot()
  await flushRequests()
  assert.equal(writes.length, 2)
  assert.deepEqual(writes[1].provider_guard, { provider: 'custom:my-local', check_availability: true, limit_enabled: true, limit: 8 })
  assert.equal(writes[1].max_brief_bytes, 12000)
  panel.briefInput().onBlur()
  panel.snapshot()
  await flushRequests()
  assert.equal(writes.length, 3)
  assert.equal(writes[2].max_brief_bytes, 14000)
  assert.match(panel.snapshot().message.text, /Saved and verified at revision 6/)
  assert.equal(panel.snapshot().dirty, false)
})

test('reconciling an ambiguous alias autosave retains the provider draft', async (t) => {
  let revision = 3
  let committed = policy()
  const writes = []
  const panel = mountPanel({ rest: async (url, options) => {
    if (url === '/overview') return overview({ revision, policy: committed })
    if (url === '/provider-health') return { supported: true, revision, provider: null, status: 'unknown' }
    assert.equal(url, '/policy')
    if (options?.method === 'PUT') {
      writes.push(options.body.policy)
      committed = options.body.policy
      revision += 1
      if (writes.length === 1) throw new Error('The connection closed after the write')
    }
    return { ok: true, revision, policy: committed }
  } }, { runAliasAutosave: true, runProviderHealth: true })
  t.after(panel.unmount)
  await flushRequests()
  panel.snapshot()
  await flushRequests()
  panel.find('input', 'Hermes provider').onChange({ target: { value: 'custom:my-local' } })
  panel.click('fast status: enabled')
  panel.snapshot()
  await flushRequests()
  assert.equal(writes.length, 1)
  assert.equal(writes[0].provider_guard, undefined)
  const reconciled = panel.snapshot()
  assert.equal(reconciled.overview.revision, 4)
  assert.equal(reconciled.savedUnverified, false)
  assert.equal(reconciled.dirty, true)
  assert.equal(reconciled.draft.provider_guard?.provider, 'custom:my-local')
  assert.equal(reconciled.draft.provider_guard?.check_availability, false)
})

test('session-slot edits autosave without touching admission limits even when activity is unavailable', async (t) => {
  const delegation = { max_concurrent_children: 27, session_slots: true }
  let revision = 3
  let committed = policy({ aliases: { fast: alias({ parallel: 5, request_limit: 42, description: 'Keep this.' }) }, roles: {} })
  const writes = []
  const panel = mountPanel({ rest: async (path, options) => {
    if (path === '/overview') throw new Error('Activity unavailable in this fixture')
    if (path !== '/policy') return { ok: false }
    if (options?.method === 'PUT') {
      writes.push(options.body)
      assert.equal(options.body.revision, revision)
      committed = options.body.policy
      revision += 1
      return { ok: true, revision, policy: committed }
    }
    return { ok: true, revision, policy: committed, delegation }
  } }, { runAliasAutosave: true })
  t.after(panel.unmount)
  await flushRequests()
  assert.equal(panel.find('input', 'fast parallel').value, '5')
  assert.equal(panel.find('output', 'Max parallel').children, '27')
  panel.find('input', 'fast parallel').onChange({ target: { value: '7' } })
  assert.equal(writes.length, 0)
  panel.find('input', 'fast parallel').onBlur()
  panel.snapshot()
  await flushRequests()
  assert.equal(writes.length, 1)
  assert.deepEqual(committed.aliases.fast, alias({ parallel: 7, request_limit: 42, description: 'Keep this.' }))
  assert.equal(committed.max_parallel, 4)
  assert.equal(panel.find('output', 'Max parallel').children, '27')
  assert.match(panel.snapshot().message.text, /Saved and verified at revision 4/)
  panel.find('input', 'fast parallel').onChange({ target: { value: '0' } })
  panel.find('input', 'fast parallel').onKeyDown({ key: 'Enter', preventDefault() {} })
  panel.snapshot()
  await flushRequests()
  assert.equal(writes.length, 2)
  assert.equal(committed.aliases.fast.parallel, 0)
  assert.equal(committed.aliases.fast.request_limit, 42)
  assert.equal(panel.find('input', 'fast parallel').value, '0')
  panel.find('input', 'New alias ID').onChange({ target: { value: 'fresh' } })
  panel.find('input', 'New alias provider').onChange({ target: { value: 'custom:local' } })
  panel.find('input', 'New alias model').onChange({ target: { value: 'new-model' } })
  panel.click('Add alias')
  panel.snapshot()
  await flushRequests()
  assert.equal(writes.length, 3)
  assert.equal(committed.aliases.fresh.parallel, 0)
  assert.equal(committed.aliases.fresh.request_limit, 0)
})

function mountSettingsControl(panel, component) {
  const cells = [], refs = []
  let stateIndex, refIndex
  const hooks = {
    useReducer: (reduce, initial) => {
      const index = stateIndex++
      if (index >= cells.length) cells.push(initial)
      return [cells[index], (edit) => { cells[index] = reduce(cells[index], edit) }]
    },
    useRef: (value) => refs[refIndex++] ??= { current: value },
  }
  return (type, label) => {
    stateIndex = refIndex = 0
    assert.equal(typeof component, 'function', 'Settings should provide the stateful control')
    const props = panel.find(component)
    assert.ok(props, 'control should mount in Settings')
    const tree = withHooks(hooks, () => component(props))
    return [...elements(tree)].find((node) => node.type === type && (label === undefined
      || node.props['aria-label'] === label || node.props.role === label || node.props.children === label))?.props
  }
}

test('route simulator loads a scenario without dispatch and invalidates a result on edits', async () => {
  const cells = [], refs = []
  let stateIndex, refIndex, finish
  const calls = []
  const ctx = { rest: (path, options) => {
    calls.push({ path, ...options })
    return new Promise((resolve) => { finish = resolve })
  } }
  const props = { ctx, revision: 7, currentPolicy: policy(), draft: policy({ enabled: false }) }
  const hooks = {
    useReducer: (reduce, initial) => {
      const index = stateIndex++
      if (index >= cells.length) cells.push(initial)
      return [cells[index], (edit) => { cells[index] = reduce(cells[index], edit) }]
    },
    useRef: (value) => refs[refIndex++] ??= { current: value },
  }
  const find = (type, label) => {
    stateIndex = refIndex = 0
    const tree = withHooks(hooks, () => mod.RouteSimulator(props))
    return [...elements(tree)].find((node) => node.type === type && (label === undefined
      || (Array.isArray(node.props.children) ? node.props.children.includes(label) : node.props.children === label)))
  }
  find('label', 'Scenario').props.children[1].props.onChange({ target: { value: 'Vision review' } })
  assert.equal(calls.length, 0)
  const pending = find('form').props.onSubmit({ preventDefault() {} })
  assert.deepEqual(calls, [{ path: '/route-preview', method: 'POST', body: {
    scenario: { agent_role: 'scout', brief_bytes: 1024, min_context_tokens: 0, index: 0, vision_required: true },
    draft: { policy: props.draft, revision: 7 },
  } }])
  find('label', 'Scenario').props.children[1].props.onChange({ target: { value: 'Large context' } })
  const refusal = { selected: null, reason: 'policy_disabled', candidates: [] }
  const reply = { ok: true, revision: 7, as_of: 1700000000, required_context_tokens: 128000,
    runtime_availability: 'not_checked', current: refusal, proposed: refusal }
  finish(reply)
  await pending
  assert.equal(find(mod.RoutePreviewResult), undefined)
  const next = find('form').props.onSubmit({ preventDefault() {} })
  assert.equal(calls[1].body.scenario.min_context_tokens, 128000)
  finish(reply)
  await next
  assert.deepEqual(find(mod.RoutePreviewResult).props.preview, {
    revision: 7, as_of: 1700000000, required_context_tokens: 128000,
    runtime_availability: 'not_checked', current: refusal, proposed: refusal,
  })
  props.revision += 1
  assert.equal(find(mod.RoutePreviewResult), undefined)
})

test('route decision change names the draft delta from the single preview result', () => {
  const route = (name, model, effort = null) => ({ alias: name, provider: 'custom:local', model, reasoning_effort: effort })
  const fast = route('fast', 'qwen-fast', 'low'), smart = route('smart', 'qwen-smart')
  const candidates = [{ alias: 'fast', status: 'selected', reason: null }, { alias: 'smart', status: 'eligible', reason: null }]
  const accepted = { selected: fast, reason: 'configured', candidates }
  const refused = { selected: null, reason: 'no_eligible_route',
    candidates: [{ alias: 'fast', status: 'ineligible', reason: 'vision_required' }, { alias: 'smart', status: 'ineligible', reason: 'vision_required' }] }
  const swapped = { selected: smart, reason: 'fallback',
    candidates: [{ alias: 'fast', status: 'ineligible', reason: 'vision_required' }, { alias: 'smart', status: 'selected', reason: null }] }
  const reordered = { selected: fast, reason: 'configured',
    candidates: [{ alias: 'fast', status: 'selected', reason: null }, { alias: 'smart', status: 'ineligible', reason: 'context_window' }] }
  assert.match(mod.routeDecisionChange(accepted, accepted), /unchanged/i)
  assert.match(mod.routeDecisionChange(accepted, swapped), /selected route changed/i)
  assert.match(mod.routeDecisionChange(accepted, swapped), /fast.*smart/i)
  assert.match(mod.routeDecisionChange(accepted, swapped), /fallback/i)
  assert.match(mod.routeDecisionChange(accepted, refused), /newly refuses/i)
  assert.match(mod.routeDecisionChange(refused, accepted), /no longer refuses/i)
  assert.match(mod.routeDecisionChange(accepted, reordered), /same outcome/i)
  assert.match(mod.routeDecisionChange(accepted, reordered), /candidate decisions changed/i)
  assert.match(mod.routeDecisionChange(refused, refused), /unchanged/i)
  assert.match(mod.routeDecisionChange(refused, { ...refused, reason: 'policy_disabled' }), /reason changed/i)
  assert.equal(mod.routeDecisionChange(accepted, undefined), null)
})

test('policy change summary reports control changes, route order, and alias changes', () => {
  const current = policy({ max_parallel: 2, roles: { scout: ['fast', 'smart'] } })
  const draft = policy({ max_parallel: 3, roles: { scout: ['smart', 'fast'], coder: ['smart'] },
    aliases: { ...current.aliases, fast: alias({ vision: true }), spare: alias({ model: 'qwen-spare' }) } })
  const summary = mod.policyChangeSummary(current, draft)
  assert.ok(summary.controls.includes('Max parallel: 2 → 3'))
  assert.ok(summary.roles.some((row) => row.role === 'scout' && row.after.join(' → ') === 'smart → fast'))
  assert.ok(summary.roles.some((row) => row.role === 'coder' && row.before.length === 0))
  assert.ok(summary.aliases.includes('Added spare'))
  assert.ok(summary.aliases.some((row) => row.includes('fast') && row.includes('Vision: off → on')))
  const reordered = { ...current, aliases: { smart: current.aliases.smart, fast: current.aliases.fast } }
  const orderSummary = mod.policyChangeSummary(current, reordered)
  assert.ok(orderSummary.aliases.includes('Alias order — fast, smart → smart, fast'))
  assert.deepEqual(orderSummary.controls, [])
  assert.deepEqual(orderSummary.roles, [])
  assert.deepEqual(mod.policyChangeSummary(current, current), { controls: [], aliases: [], roles: [] })
  assert.equal(mod.policyChangeSummary(current, null), null)
})

test('overview separates unbounded from remaining admissions and states the rolling window', () => {
  const current = policy({ aliases: { fast: alias({ request_limit: 0 }), smart: alias({ model: 'qwen-smart' }) } })
  const rows = mod.normalizeOverview(overview({ policy: current, active: [
    { alias: 'fast', used: 4, limit: 0 }, { alias: 'smart', used: 2, limit: 5 },
  ] })).overview.active
  assert.deepEqual(rows.map((row) => mod.admissionAllowance(row, current.aliases[row.alias])), [
    '4 admitted · no admission ceiling · rolling 3,600s', '2 admitted · 3 remaining · rolling 3,600s',
  ])
  assert.equal(mod.admissionAllowance({ alias: 'fast', used: null, limit: 5 }, current.aliases.fast), 'Admission count unavailable')
})

test('structured autosave applies named controls only and cannot submit raw JSON', () => {
  const { overview: view } = mod.normalizeOverview(overview())
  const edited = { ...view.policy, enabled: !view.policy.enabled, review: {
    mode: 'on_demand', primary_alias: null, fallback_alias: null, required_workflows: [],
  } }
  const saved = mod.controlAutoPolicy(view.policy, edited, ['review'])
  assert.equal(saved.enabled, view.policy.enabled)
  assert.equal(saved.review.mode, 'on_demand')
  const loaded = mod.reducer(mod.initialState(), { type: 'load/ok', overview: view })
  const raw = mod.reducer(loaded, { type: 'draft/json', text: mod.dumpPolicy(edited) })
  const attempted = mod.reducer(raw, { type: 'draft/review', field: 'mode', value: 'off', autosave: true })
  assert.equal(attempted, raw)
  assert.equal(mod.canSave(raw), true)
})

test('overview renders a snapshot recovery time only for a trusted exhausted admission count', () => {
  const asOf = 1766200000
  const reopensAt = asOf + 120
  function rendered(row, snapshot = asOf) {
    const input = overview({ admissions_as_of: snapshot, active: [row], events: [], runs: [], workflows: [] })
    const { overview: view } = mod.normalizeOverview(input)
    return [...elements(mod.OverviewView({ overview: view }))].flatMap(({ props }) =>
      [props.children, props.title].filter((value) => typeof value === 'string'))
  }
  const full = { alias: 'fast', used: 7, limit: 5, reopens_at: reopensAt }
  const ready = rendered(full)
  const timestamp = new Date(reopensAt * 1000).toLocaleString()
  assert.ok(ready.some((text) => text.includes(`Headroom reopens ${timestamp}`)), ready.join('\n'))
  assert.ok(ready.some((text) => /snapshot.*no new tasks.*not a provider availability check/i.test(text)))
  assert.ok(ready.includes('7 / 5 · Full'))
  for (const [row, snapshot] of [
    [{ ...full, reopens_at: asOf }, asOf], [{ ...full, reopens_at: '1766200120' }, asOf],
    [{ ...full, reopens_at: asOf + 3601 }, asOf], [full, null], [{ ...full, limit: 4 }, asOf],
    [{ ...full, reopens_at: null }, asOf],
  ]) {
    const text = rendered(row, snapshot).join('\n')
    assert.match(text, /Headroom recovery time unavailable/)
    assert.doesNotMatch(text, /Headroom reopens/)
  }
  for (const row of [{ ...full, used: 4 }, { ...full, used: null }]) {
    assert.doesNotMatch(rendered(row).join('\n'), /Headroom (reopens|recovery time unavailable)/)
  }
})

test('named disabled policy examples can be opened in Desktop', () => {
  for (const name of ['policy-single-route.json', 'policy-ordered-fallback.json']) {
    const raw = JSON.parse(readFileSync(path.resolve(HERE, '../examples', name), 'utf8'))
    assert.equal(raw.enabled, false)
    assert.equal(mod.policyProblem(raw), null, name)
  }
})

test('alias table has no details or availability editor and remains save-capable', async (t) => {
  let revision = 3
  const committed = policy()
  const panel = mountPanel({ rest: async (path) => path === '/overview'
    ? overview({ revision, policy: committed }) : { ok: true, revision, policy: committed } })
  t.after(panel.unmount)
  await flushRequests()
  assert.equal(panel.find('button', 'Details for fast'), undefined)
  assert.equal(panel.find('button', 'fast availability: configured'), undefined)
  assert.equal(panel.find('input', 'Context tokens'), undefined)
  panel.parallelInput().onChange({ target: { value: '5' } })
  assert.equal(panel.button('Save policy').disabled, true)
})

test('migration review loads a disabled draft locally, then only explicit Save writes', async (t) => {
  const requests = []
  const initial = policy({ max_parallel: 2 })
  const imported = policy({ enabled: false, max_parallel: 7, roles: { scout: ['smart', 'fast'] } })
  let committed = initial, revision = 3
  const panel = mountPanel({ rest: async (path, options) => {
    requests.push([path, options?.method ?? 'GET', options?.body])
    if (options?.method === 'PUT') { committed = options.body.policy; revision += 1 }
    return path === '/overview' ? overview({ revision, policy: committed }) : { ok: true, revision, policy: committed }
  } })
  t.after(panel.unmount)
  await flushRequests()
  panel.parallelInput().onChange({ target: { value: '4' } })
  panel.find('textarea', 'Disabled migration JSON').onChange({ target: { value: JSON.stringify({ ...imported, enabled: true }) } })
  panel.click('Review migration')
  assert.ok(panel.find('span', 'Paste a complete Orchestra policy with the legacy routing field disabled.'))
  panel.find('textarea', 'Disabled migration JSON').onChange({ target: { value: JSON.stringify(imported) } })
  panel.click('Review migration')
  assert.equal(panel.parallelInput().value, '4')
  const roleChanges = panel.find('table', 'Role chain changes')
  assert.ok(roleChanges, 'compare saved and proposed fallback order without staging')
  assert.ok(panel.find('th', 'Saved chain'))
  assert.ok(panel.find('th', 'Proposed chain'))
  const rows = roleChanges.children.find(({ type }) => type === 'tbody').props.children
  assert.deepEqual(rows.map((row) => row.props.children.map((cell) => cell.props.children)), [
    ['scout', 'fast → smart', 'smart → fast'], ['coder', 'fast', 'Not routed'],
  ])
  assert.ok(panel.button('Replace unsaved draft'))
  assert.equal(requests.length, 2)
  panel.click('Replace unsaved draft')
  assert.equal(panel.parallelInput().value, '7')
  assert.equal(panel.snapshot().baseRevision, 3)
  assert.equal(requests.length, 2)
  panel.click('Save policy')
  await flushRequests()
  assert.deepEqual(requests.filter(([, method]) => method === 'PUT'), [['/policy', 'PUT', { revision: 3, policy: imported }]])
  assert.equal(panel.snapshot().overview.revision, 4)
  assert.equal(panel.snapshot().overview.policy.enabled, false)
})

test('migration report shows only known diagnostic categories before explicit staging', async (t) => {
  const saved = policy()
  const requests = []
  const panel = mountPanel({ rest: async (path, options) => {
    requests.push([path, options?.method ?? 'GET'])
    return path === '/overview' ? overview({ revision: 3, policy: saved }) : { ok: true, revision: 3, policy: saved }
  } })
  t.after(panel.unmount)
  await flushRequests()
  const report = process.env.ORCHESTRA_MIGRATION_REPORT
    ? JSON.parse(readFileSync(process.env.ORCHESTRA_MIGRATION_REPORT, 'utf8'))
    : { schema: 'orchestra.migration-report.v1', policy: policy({ enabled: false, max_parallel: 7 }),
      diagnostics: ['legacy_fields', 'roles'] }
  const proposed = report.policy
  const initialRequests = structuredClone(requests)
  const review = (input) => {
    panel.find('textarea', 'Disabled migration JSON').onChange({ target: { value: JSON.stringify(input) } })
    panel.click('Review migration')
  }
  review(report)
  assert.ok(panel.find('li', 'Legacy settings were omitted or shadowed.'))
  assert.ok(panel.find('li', 'Role mappings or chains were changed or omitted.'))
  assert.ok(panel.button('Use as draft'))
  assert.equal(panel.editor().value, mod.dumpPolicy(saved))
  for (const invalid of [{ ...report, diagnostics: ['private-field'] }, { ...report, diagnosticText: 'private-field' },
    { ...report, diagnostics: ['roles', 'roles'] }, { ...report, policy: { ...proposed, enabled: true } }]) {
    review(invalid)
    assert.equal(panel.button('Use as draft'), undefined)
    assert.equal(panel.find('li', 'private-field'), undefined)
  }
  review(report)
  panel.click('Use as draft')
  assert.equal(panel.editor().value, mod.dumpPolicy(proposed))
  assert.deepEqual(panel.snapshot().overview.policy, saved)
  assert.deepEqual(requests, initialRequests)
})

test('disabled policy download uses only confirmed policy and round-trips without staging', async (t) => {
  const requests = []
  let committed = policy({ enabled: true, max_parallel: 2 }), revision = 3
  let mode = 'both'
  const panel = mountPanel({ rest: async (path, options) => {
    requests.push([path, options?.method ?? 'GET'])
    assert.equal(options?.method, undefined, 'download and migration review never write')
    if (mode === 'offline' || (mode === 'policy' && path === '/overview')) throw new Error('offline')
    return path === '/overview' ? overview({ revision, policy: committed }) : { ok: true, revision, policy: committed }
  } })
  t.after(panel.unmount)
  const download = () => panel.find('a', 'Download disabled policy JSON')
  assert.equal(download(), undefined)
  await flushRequests()
  panel.parallelInput().onChange({ target: { value: '' } })
  assert.equal(panel.find('span', 'Fix invalid numbers')['role'], 'status')
  assert.equal(panel.button('Save policy').disabled, true)
  panel.parallelInput().onChange({ target: { value: '5' } })
  const count = requests.length
  const draftText = panel.editor().value
  const text = decodeURIComponent(download().href.split(',')[1])
  assert.deepEqual(JSON.parse(text), { ...committed, enabled: false })
  assert.ok(panel.find('span', 'Saved revision 3: download copy clears the legacy routing field (saved field is on). For review or migration import, not a database backup.'))
  assert.equal(download().download, 'orchestra-disabled-policy-r3.json')
  panel.find('textarea', 'Disabled migration JSON').onChange({ target: { value: text } })
  panel.click('Review migration')
  assert.ok(panel.button('Replace unsaved draft'))
  assert.equal(panel.editor().value, draftText)
  assert.equal(panel.snapshot().overview.revision, 3)
  assert.equal(panel.snapshot().overview.policy.enabled, true)
  assert.equal(requests.length, count)
  mode = 'offline'
  panel.click('Refresh')
  assert.equal(download(), undefined, 'refreshing hides the cached export')
  await flushRequests()
  panel.click('Discard draft')
  assert.equal(download(), undefined, 'discard is not a fresh policy read')
  assert.ok(panel.find('code', 'hermes orchestra policy-preflight'))
  committed = { ...committed, enabled: false }
  revision = 4
  mode = 'policy'
  panel.click('Refresh')
  await flushRequests()
  assert.equal(panel.snapshot().overview.activityAvailable, false)
  assert.equal(download().download, 'orchestra-disabled-policy-r4.json')
  assert.deepEqual(JSON.parse(decodeURIComponent(download().href.split(',')[1])), committed)
  assert.ok(panel.find('span', 'Saved revision 4: download copy clears the legacy routing field (saved field is off). For review or migration import, not a database backup.'))
})

test('opening and filtering Timeline makes no writes and keeps the unsaved Settings draft', async (t) => {
  const requests = []
  const committed = policy({ max_parallel: 2 })
  const panel = mountPanel({ rest: async (path, options) => {
    requests.push([path, options?.method ?? 'GET'])
    return path === '/overview' ? overview({ revision: 1, policy: committed }) : { ok: true, revision: 1, policy: committed }
  } })
  t.after(panel.unmount)
  await flushRequests()
  assert.equal(panel.parallelInput().value, '2')
  assert.equal(panel.parallelInput()['aria-describedby'], 'orchestra-task-cap-help')
  panel.parallelInput().onChange({ target: { value: '3' } })
  panel.click('Overview')
  const focused = []
  panel.button('Timeline').ref({ focus: () => focused.push('Timeline') })
  panel.button('Settings').ref({ focus: () => focused.push('Settings') })
  panel.click('Open Timeline')
  assert.equal(panel.button('Timeline')['aria-selected'], true)
  assert.equal(panel.find('select')['aria-label'], 'Filter audit events')
  panel.find('select').onChange({ target: { value: 'policy' } })
  assert.equal(panel.find('select').value, 'policy')
  const outcomeFilter = () => panel.find('select', 'Filter child outcome')
  assert.equal(outcomeFilter()?.value, '')
  outcomeFilter().onChange({ target: { value: 'unknown' } })
  assert.equal(outcomeFilter().value, 'unknown')
  outcomeFilter().onChange({ target: { value: '__proto__' } })
  assert.equal(outcomeFilter().value, '')
  assert.ok(panel.find('p', 'No matching events in this snapshot.'))
  let prevented = false
  panel.button('Timeline').onKeyDown({ key: 'ArrowRight', preventDefault: () => { prevented = true } })
  assert.equal(prevented, true)
  assert.deepEqual(focused, ['Timeline', 'Settings'])
  assert.equal(panel.button('Settings')['aria-selected'], true)
  assert.equal(panel.parallelInput().value, '3')
  assert.equal(panel.snapshot().baseRevision, 1)
  assert.equal(panel.snapshot().overview.policy.max_parallel, 2)
  assert.equal(panel.parallelInput()['aria-describedby'], 'orchestra-task-cap-help orchestra-committed-max-parallel')
  assert.equal(panel.find('span', 'Saved: 2 (revision 1)').id, 'orchestra-committed-max-parallel')
  assert.equal(panel.find('span', 'Unsaved changes').title, 'Unsaved draft. Switching Orchestra tabs keeps your edits without changing the saved policy.')
  assert.equal(panel.button('Save policy').disabled, true)
  panel.click('Discard draft')
  assert.equal(panel.parallelInput().value, '2')
  assert.equal(panel.parallelInput()['aria-describedby'], 'orchestra-task-cap-help')
  assert.equal(panel.find('span', 'Saved: 2 (revision 1)'), undefined)
  assert.equal(panel.button('Save policy').disabled, true)
  assert.deepEqual(requests.sort(), [['/overview', 'GET'], ['/policy', 'GET']])
})

test('workflow drill-down reads the selected run and directs routine work back to chat without changing Settings', async (t) => {
  const requests = []
  const first = overview().runs[0]
  const second = { ...first, id: 'c'.repeat(32) }
  const artifact = 'd'.repeat(64)
  const previous = Promise.withResolvers()
  const panel = mountPanel({ rest: async (path, options) => {
    requests.push([path, options?.method ?? 'GET'])
    if (path === '/policy') return { ok: true, revision: 3, policy: policy() }
    if (path === '/overview') return overview({ runs: [first, second] })
    if (path === `/workflow-runs/${first.id}`) return previous.promise
    assert.equal(path, `/workflow-runs/${second.id}`)
    return { ok: true, run: { ...second, version: 7, artifact, evidence: { ...second.evidence, artifact }, allowed_actions: ['record_check'] } }
  } })
  t.after(panel.unmount)
  await flushRequests()
  panel.parallelInput().onChange({ target: { value: '5' } })
  panel.click('Overview')
  assert.equal(requests.length, 2, 'no detail request until an operator selects a run')
  panel.click(`View run ${first.id}`)
  assert.ok(panel.find('p', 'Loading workflow run…'))
  panel.click(`View run ${second.id}`)
  await flushRequests()
  previous.resolve({ ok: true, run: { ...first, allowed_actions: ['record_check'] } })
  await flushRequests()
  assert.ok(panel.find('h2', 'Workflow run details'))
  assert.ok(panel.find('code', artifact), 'render the fresh artifact, not the overview row')
  assert.ok(panel.find('p', 'Unverified checks stay unverified when the owning session reports completion.'))
  assert.ok(panel.find('p', 'Next action from the handoff: Continue in the owning Hermes session.'))
  assert.ok(panel.find('p', 'Available operator actions: Record check.'))
  assert.ok(panel.find('p', 'Recording checks requires a Desktop connection with owner access.'))
  assert.equal(panel.find('form', 'Record workflow check'), undefined)
  panel.click('Close run details')
  assert.equal(panel.find('h2', 'Workflow run details'), undefined)
  panel.click('Settings')
  assert.equal(panel.parallelInput().value, '5')
  assert.deepEqual(requests, [['/overview', 'GET'], ['/policy', 'GET'],
    [`/workflow-runs/${first.id}`, 'GET'], [`/workflow-runs/${second.id}`, 'GET']])
})

function queueRow(id, overrides = {}) {
  return { id, version: 2, workflow: 'feature', state: 'verifying', revision: 3,
    blocked_from: null, policy_stale: false, needs_operator: [], ...overrides }
}

const queueRows = Array.from({ length: 30 }, (_, i) => queueRow((255 - i).toString(16).padStart(32, '0')))

function submitQueue(panel) {
  return panel.find('form', 'Search workflow queue').onSubmit({ preventDefault() {} })
}

test('workflow queue opens authenticated host detail only on request', {
  skip: !process.env.ORCHESTRA_TIMELINE_SNAPSHOT || process.env.ORCHESTRA_TIMELINE_SCENARIO !== 'registration',
}, async (t) => {
  const snapshot = JSON.parse(readFileSync(process.env.ORCHESTRA_TIMELINE_SNAPSHOT, 'utf8'))
  const { page, detail, overview: initialOverview } = snapshot.workflow_queue
  const id = page.runs[0].id
  const calls = []
  const panel = mountPanel({ rest: async (url, options) => {
    calls.push([url, options?.method ?? 'GET'])
    if (url === '/overview') return { ...initialOverview, runs: [] }
    if (url === '/policy') return { ok: true, revision: initialOverview.revision, policy: initialOverview.policy }
    if (url === `/workflow-runs?state=planned&workflow=feature&run_id=${id}`) return page
    if (url === `/workflow-runs/${id}`) return detail
    assert.fail(`Unexpected request: ${url}`)
  } })
  t.after(panel.unmount)
  await flushRequests()
  panel.click('Overview')
  panel.find('select', 'Queue state').onChange({ target: { value: 'planned' } })
  panel.find('select', 'Queue workflow').onChange({ target: { value: 'feature' } })
  panel.find('input', 'Queue run ID').onChange({ target: { value: id } })
  await submitQueue(panel)
  assert.ok(panel.find('code', id))
  assert.equal(panel.find('code', 'a'.repeat(64)), undefined)
  assert.equal(panel.find('h2', 'Workflow run details'), undefined)
  await panel.button(`View queued run ${id}`).onClick({})
  assert.ok(panel.find('h2', 'Workflow run details'))
  assert.ok(panel.find('code', 'a'.repeat(64)))
  assert.deepEqual(calls, ['/overview', '/policy', `/workflow-runs?state=planned&workflow=feature&run_id=${id}`,
    `/workflow-runs/${id}`].map((url) => [url, 'GET']))
})

test('Overview queue filters persisted runs, pages by ID, and opens the exact existing detail', async (t) => {
  const run = { ...overview().runs[0], id: '0'.repeat(32) }
  const cursor = 'e2'.padStart(32, '0')
  const calls = []
  const panel = mountPanel({ rest: async (path, options) => {
    calls.push([path, options?.method ?? 'GET'])
    if (path === '/overview') return overview()
    if (path === '/policy') return { ok: true, revision: 3, policy: policy() }
    if (path === `/workflow-runs/${run.id}`) return { ok: true, run: { ...run, allowed_actions: [] } }
    if (path.endsWith(`cursor=${cursor}`) || path.endsWith(`run_id=${run.id}`)) {
      return { ok: true, runs: [queueRow(run.id, { needs_operator: ['pending_checks'] })], next_cursor: null }
    }
    return { ok: true, runs: queueRows, next_cursor: cursor }
  } })
  t.after(panel.unmount)
  await flushRequests()
  panel.click('Overview')
  assert.equal(calls.length, 2, 'opening Overview does not fetch the queue')
  assert.ok(panel.find('h2', 'Workflow queue'))
  panel.find('select', 'Queue state').onChange({ target: { value: 'verifying' } })
  panel.find('select', 'Queue workflow').onChange({ target: { value: 'feature' } })
  assert.equal(calls.length, 2, 'editing filters does not fetch')
  await submitQueue(panel)
  assert.ok(panel.find('code', queueRows[0].id))
  panel.click('Next page')
  await flushRequests()
  assert.ok(panel.find('code', run.id))
  assert.ok(panel.find('td', 'Checks not all passed'))
  assert.equal(panel.find('code', queueRows[0].id), undefined)
  assert.ok(panel.button('Next page').disabled)
  assert.equal(panel.find('h2', 'Workflow run details'), undefined, 'queue rows do not open evidence or actions')
  let restored = false
  const view = panel.button(`View queued run ${run.id}`)
  await view.onClick({ currentTarget: { focus() { restored = true } } })
  assert.ok(panel.find('h2', 'Workflow run details'))
  assert.ok(panel.find('code', run.artifact))
  let detailFocused = false
  const detail = mod.WorkflowRunDetail(panel.find(mod.WorkflowRunDetail))
  detail.props.ref({ focus() { detailFocused = true } })
  assert.equal(detailFocused, true)
  panel.click('Close run details')
  assert.equal(restored, true)
  panel.click('First page')
  await flushRequests()
  assert.ok(panel.find('code', queueRows[0].id))
  panel.find('input', 'Queue run ID').onChange({ target: { value: run.id } })
  assert.equal(panel.find('code', queueRows[0].id), undefined)
  await submitQueue(panel)
  assert.ok(panel.find('code', run.id))
  assert.deepEqual(calls, ['/overview', '/policy', '/workflow-runs?state=verifying&workflow=feature',
    `/workflow-runs?state=verifying&workflow=feature&cursor=${cursor}`, `/workflow-runs/${run.id}`,
    '/workflow-runs?state=verifying&workflow=feature', `/workflow-runs?state=verifying&workflow=feature&run_id=${run.id}`]
    .map((path) => [path, 'GET']))
})

test('Overview queue filters by operator need and rejects mismatched or invalid need filters', async (t) => {
  const id = '3'.repeat(32)
  const calls = []
  const panel = mountPanel({ rest: async (path) => {
    calls.push(path)
    if (path === '/overview') return overview({ runs: [] })
    if (path === '/policy') return { ok: true, revision: 3, policy: policy() }
    if (path === '/workflow-runs?needs=pending_checks') {
      return { ok: true, runs: [queueRow(id, { needs_operator: ['pending_checks'] })], next_cursor: null }
    }
    assert.fail(`Unexpected request: ${path}`)
  } })
  t.after(panel.unmount)
  await flushRequests()
  panel.click('Overview')
  panel.find('select', 'Queue needs').onChange({ target: { value: 'pending_checks' } })
  await submitQueue(panel)
  assert.ok(panel.find('code', id))
  assert.ok(panel.find('td', 'Checks not all passed'))
  assert.ok(panel.find('p', '1 matching runs on this page · 1 flagged · end of results.'))
  assert.deepEqual(calls, ['/overview', '/policy', '/workflow-runs?needs=pending_checks'])

  const mismatched = await mod.readWorkflowQueue({ rest: async () => ({ ok: true, runs: [queueRow(id)], next_cursor: null }) },
    { needs: 'pending_checks' })
  assert.equal(mismatched.ok, false)
  let called = false
  const invalid = await mod.readWorkflowQueue({ rest: async () => { called = true } }, { needs: 'Pending checks' })
  assert.equal(invalid.ok, false)
  assert.equal(called, false)
})

test('confirmed policy save rereads an opened Approval queue before returning to Overview', async (t) => {
  const id = '3'.repeat(32)
  let revision = 3
  let committed = policy()
  const queueReads = []
  const panel = mountPanel({ rest: async (path, options) => {
    if (path === '/overview') return overview({ revision, policy: committed, runs: [] })
    if (path === '/policy') {
      if (options?.method === 'PUT') {
        committed = options.body.policy
        revision += 1
      }
      return { ok: true, revision, policy: committed }
    }
    assert.equal(path, '/workflow-runs?needs=approval')
    queueReads.push(revision)
    const runs = revision === 3 ? [queueRow(id, { state: 'review', needs_operator: ['approval'] })] : []
    return { ok: true, runs, next_cursor: null }
  } })
  t.after(panel.unmount)
  await flushRequests()
  panel.click('Overview')
  panel.find('select', 'Queue needs').onChange({ target: { value: 'approval' } })
  await submitQueue(panel)
  assert.ok(panel.find('td', 'Readiness not approved'))
  panel.click('Settings')
  panel.editor().onChange({ target: { value: mod.dumpPolicy({ ...panel.snapshot().draft, max_parallel: 5 }) } })
  panel.click('Save policy')
  await flushRequests()
  panel.click('Overview')
  assert.ok(panel.find('p', 'No matching workflow runs.'))
  assert.equal(panel.find('td', 'Readiness not approved'), undefined)
  assert.deepEqual(queueReads, [3, 4])
})

test('global Refresh rereads the loaded workflow queue but does not start an unsearched queue', async (t) => {
  const id = '3'.repeat(32)
  let ready = false
  let queueReads = 0
  const panel = mountPanel({ rest: async (path) => {
    if (path === '/overview') return overview({ runs: [] })
    if (path === '/policy') return { ok: true, revision: 3, policy: policy() }
    assert.equal(path, `/workflow-runs?run_id=${id}`)
    queueReads += 1
    return { ok: true, runs: [queueRow(id, ready ? { state: 'ready', version: 3 } : {})], next_cursor: null }
  } })
  t.after(panel.unmount)
  await flushRequests()
  panel.click('Overview')
  panel.click('Refresh')
  await flushRequests()
  assert.equal(queueReads, 0)
  panel.find('input', 'Queue run ID').onChange({ target: { value: id } })
  await submitQueue(panel)
  assert.ok(panel.find('td', 'verifying'))
  ready = true
  panel.click('Refresh')
  await flushRequests()
  assert.ok(panel.find('td', 'ready'))
  assert.deepEqual(queueReads, 2)
})

test('a newer queue version withholds a queue-only run handoff until exact reload', async (t) => {
  const run = { ...overview().runs[0], allowed_actions: ['record_check'] }
  const blocked = { state: 'blocked', version: 3, blocked_from: 'verifying' }
  let queueVersion = {}, exactRun = run
  const panel = mountPanel({ rest: async (url) => {
    if (url === '/overview') return overview({ runs: [] })
    if (url === '/policy') return { ok: true, revision: 3, policy: policy() }
    if (url === '/workflow-runs') return { ok: true, runs: [queueRow(run.id, queueVersion)], next_cursor: null }
    if (url === `/workflow-runs/${run.id}`) return { ok: true, run: exactRun, operator_writes: true }
    assert.fail(`Unexpected request: ${url}`)
  } })
  t.after(panel.unmount)
  await flushRequests()
  panel.click('Overview')
  await submitQueue(panel)
  await panel.button(`View queued run ${run.id}`).onClick({})
  assert.match(panel.find('a', 'Download handoff JSON').download, /-v2\.json$/)
  assert.ok(panel.find('form', 'Record workflow check'))
  queueVersion = blocked
  await submitQueue(panel)
  assert.ok(panel.find('td', 'blocked ← verifying'))
  assert.equal(panel.find('a', 'Download handoff JSON'), undefined)
  assert.equal(panel.find('form', 'Record workflow check'), undefined)
  panel.find('select', 'Queue state').onChange({ target: { value: 'ready' } })
  assert.equal(panel.find('a', 'Download handoff JSON'), undefined, 'filter changes cannot restore known stale detail')
  exactRun = { ...run, ...blocked, allowed_actions: [] }
  panel.click('Reload run')
  await flushRequests()
  assert.match(panel.find('a', 'Download handoff JSON').download, /-v3\.json$/)
})

test('queue edits reject invalid exact IDs and invalidate an in-flight page', async (t) => {
  const delayed = Promise.withResolvers()
  const requests = []
  const run = overview().runs[0]
  const panel = mountPanel({ rest: async (path) => {
    requests.push(path)
    if (path === '/overview') throw new Error('Overview activity unavailable')
    if (path === '/policy') return { ok: true, revision: 3, policy: policy() }
    if (path === '/workflow-runs') return delayed.promise
    if (path === `/workflow-runs?state=verifying&run_id=${run.id}`) return { ok: true, runs: [queueRow(run.id)], next_cursor: null }
    if (path === `/workflow-runs/${run.id}`) return { ok: true, run: { ...run, allowed_actions: [] } }
    return { ok: true, runs: [], next_cursor: null }
  } })
  t.after(panel.unmount)
  await flushRequests()
  panel.click('Overview')
  panel.find('input', 'Queue run ID').onChange({ target: { value: 'A'.repeat(32) } })
  await submitQueue(panel)
  panel.find('input', 'Queue run ID').onChange({ target: { value: `${run.id}extra` } })
  assert.ok(panel.button('Search queue').disabled)
  await submitQueue(panel)
  assert.deepEqual(requests, ['/overview', '/policy'])
  panel.find('input', 'Queue run ID').onChange({ target: { value: '' } })
  const previous = submitQueue(panel)
  panel.find('select', 'Queue state').onChange({ target: { value: 'blocked' } })
  await submitQueue(panel)
  delayed.resolve({ ok: true, runs: queueRows, next_cursor: queueRows.at(-1).id })
  await previous
  assert.ok(panel.find('p', 'No matching workflow runs.'))
  assert.equal(panel.find('code', queueRows[0].id), undefined)
  assert.ok(panel.button('Next page').disabled)
  assert.deepEqual(requests, ['/overview', '/policy', '/workflow-runs', '/workflow-runs?state=blocked'])
  panel.find('select', 'Queue state').onChange({ target: { value: 'verifying' } })
  panel.find('input', 'Queue run ID').onChange({ target: { value: run.id } })
  await submitQueue(panel)
  await panel.button(`View queued run ${run.id}`).onClick({})
  assert.ok(panel.find('h2', 'Workflow run details'), 'independent queue results still open details without recent activity')
  assert.ok(panel.find('code', run.artifact))
})

test('workflow queue reader rejects malformed, unordered, or out-of-filter pages', async () => {
  const [first, second] = queueRows
  const criteria = { state: 'verifying', workflow: 'feature' }
  const cases = [
    [[second, first], null], [[first, first], null], [[first], null, criteria, first.id],
    [[first], null, { ...criteria, run_id: second.id }], [[first], null, { ...criteria, state: 'planned' }],
    [[first], null, { ...criteria, workflow: 'bugfix' }], [[{ ...first, policy_stale: 0 }], null],
    [[{ ...first, blocked_from: 'building' }], null], [[{ ...first, state: 'blocked', blocked_from: 'ready' }], null, {}],
    [[{ ...first, version: 0 }], null], [[{ ...first, revision: -1 }], null], [[{ ...first, id: `${first.id}\n` }], null],
    [[{ ...first, allowed_actions: ['approve'] }], null], [[{ ...first, id: 'A'.repeat(32) }], null],
    [[{ ...first, needs_operator: ['pending_checks', 'pending_checks'] }], null],
    [[{ ...first, needs_operator: ['unknown'] }], null], [[{ ...first, needs_operator: 'pending_checks' }], null],
    [[first], first.id], [queueRows, first.id], [[...queueRows, queueRow('0'.repeat(32))], null],
    [[first], undefined],
  ]
  for (const [runs, next_cursor, filters = criteria, cursor = null] of cases) {
    assert.equal((await mod.readWorkflowQueue({ rest: async () => ({ ok: true, runs, next_cursor }) }, filters, cursor)).ok, false,
      JSON.stringify({ first: runs[0], size: runs.length, next_cursor, filters, cursor }))
  }
  const blocked = queueRow(first.id, { state: 'blocked', blocked_from: 'verifying', policy_stale: true })
  const result = await mod.readWorkflowQueue({ rest: async () => ({ ok: true, runs: [blocked], next_cursor: null }) },
    { state: 'blocked', run_id: blocked.id })
  assert.equal(result.ok, true)
  assert.deepEqual(result.page.runs, [blocked])
})

test('run details open and export the exact Timeline without unrelated filters or writes', async (t) => {
  const first = overview().runs[0]
  const second = { ...first, id: 'c'.repeat(32) }
  const workflowEvent = (id, run) => ({ id, at: 1766200000, kind: 'workflow',
    detail: { id: run.id, workflow: run.workflow, action: 'submit', state: run.state, revision: run.revision } })
  const snapshot = overview({ runs: [first, second], events: [workflowEvent(12, first), workflowEvent(11, second),
    workflowEvent(10, first), ...overview().events] })
  const requests = []
  const panel = mountPanel({ rest: async (path, options) => {
    requests.push([path, options?.method ?? 'GET'])
    if (path === '/overview') return snapshot
    if (path === '/policy') return { ok: true, revision: snapshot.revision, policy: snapshot.policy }
    assert.equal(path, `/workflow-runs/${first.id}`)
    return { ok: true, run: { ...first, allowed_actions: ['record_check'] } }
  } })
  t.after(panel.unmount)
  await flushRequests()
  panel.parallelInput().onChange({ target: { value: '5' } })
  panel.click('Timeline')
  for (const [label, value] of [['Filter audit events', 'policy'], ['Filter event kind', 'route_admitted'],
    ['Filter child outcome', 'completed'], ['Filter workflow run', second.id], ['Filter recorded policy revision', '999']]) {
    panel.find('select', label).onChange({ target: { value } })
  }
  panel.click('Overview')
  panel.click(`View run ${first.id}`)
  await flushRequests()
  let focused = false
  panel.button('Timeline').ref({ focus: () => { focused = true } })
  panel.click('View run in Timeline')
  assert.equal(panel.button('Timeline')['aria-selected'], true)
  assert.equal(focused, true)
  assert.equal(panel.find('select', 'Filter workflow run').value, first.id)
  const link = panel.find('a', 'Download activity JSON')
  const record = JSON.parse(decodeURIComponent(link.href.split(',', 2)[1]))
  assert.deepEqual(record.filters, { category: 'all', kind: '', childOutcome: '', run: first.id, revision: '' })
  assert.deepEqual(record.events.map(({ id, workflow }) => [id, workflow.runId]), [[12, first.id], [10, first.id]])
  panel.click('Overview')
  assert.ok(panel.find('h2', 'Workflow run details'))
  panel.click('Settings')
  assert.equal(panel.parallelInput().value, '5')
  assert.deepEqual(requests, [['/overview', 'GET'], ['/policy', 'GET'], [`/workflow-runs/${first.id}`, 'GET']])
})

test('reloading a workflow compares prior and current check evidence without writing', async (t) => {
  const snapshot = overview()
  const before = { ...snapshot.runs[0], allowed_actions: ['record_check'] }
  const artifact = '9'.repeat(64)
  const revised = { ...before, version: before.version + 1, state: 'building', artifact, allowed_actions: [],
    evidence: { ...before.evidence, artifact, checks: Object.fromEntries(Object.keys(before.evidence.checks)
      .map(id => [id, { outcome: 'not_verified', actor: null }])) } }
  const reads = []
  let current = before
  const panel = mountPanel({ rest: async (path, options) => {
    if (path === '/overview') return snapshot
    if (path === '/policy') return { ok: true, revision: snapshot.revision, policy: snapshot.policy }
    reads.push([path, options?.method ?? 'GET'])
    return { ok: true, run: current }
  } })
  t.after(panel.unmount)
  await flushRequests()
  panel.click('Overview')
  panel.click(`View run ${before.id}`)
  await flushRequests()
  assert.equal(panel.find('h3', 'Changes since last read'), undefined)
  current = revised
  panel.click('Reload run')
  await flushRequests()
  assert.ok(panel.find('h3', 'Changes since last read'))
  assert.ok(panel.find('p', 'Run version 2 → 3. The artifact changed.'))
  assert.ok(panel.find('li', 'Requirements defined: Passed (Operator) → Not verified · Reset'))
  assert.equal(panel.find('li', 'Tests pass: Not verified → Not verified · Reset'), undefined)
  assert.ok(panel.find('code', before.artifact))
  assert.ok(panel.find('code', revised.artifact))
  panel.click('Close run details')
  panel.click(`View run ${before.id}`)
  await flushRequests()
  assert.equal(panel.find('h3', 'Changes since last read'), undefined)
  assert.deepEqual(reads, Array(3).fill([`/workflow-runs/${before.id}`, 'GET']))
})

const receiptPreview = {
  schema: 'orchestra.check-evidence-preview.v1', status: 'previewed', reason: null,
  records: [
    { position: 1, kind: 'test', reported_verdict: 'pass', reported_exit_code: 0, checkout_status: 'stale', checkout_reason: 'checkout_differs' },
    { position: 2, kind: 'build', reported_verdict: 'fail', reported_exit_code: 1, checkout_status: 'matches', checkout_reason: 'checkout_matches_observed_endpoints' },
  ],
}

function submitReceiptPreview(panel, raw) {
  const form = panel.find('form', 'Preview check receipts')
  assert.ok(form, 'a verifying run should expose the receipt preview form')
  const field = { value: raw }
  form.onSubmit({ preventDefault() {}, currentTarget: { elements: { namedItem: () => field } } })
  assert.equal(field.value, '', 'do not retain the pasted JSON after preview')
}

function selectReceiptFile(panel, file) {
  const input = panel.find('input', 'Evidence preview file')
  assert.equal(input?.type, 'file')
  const target = { files: [file], value: 'local-report.json' }
  const result = input.onChange({ currentTarget: target })
  assert.equal(target.value, '', 'allow choosing the same file again without keeping its name')
  return result
}

test('receipt projection refuses raw receipts, invalid enums and oversized paste', () => {
  for (const raw of [JSON.stringify({ ...receiptPreview, records: [{ ...receiptPreview.records[0], argv: ['fixture'] }] }),
    JSON.stringify({ ...receiptPreview, records: [{ ...receiptPreview.records[0], checkout_status: 'verified' }] }),
    JSON.stringify({ ...receiptPreview, records: [{ ...receiptPreview.records[0], reported_exit_code: 1 }] }),
    `${' '.repeat(16384)}${JSON.stringify(receiptPreview)}`]) {
    assert.equal(mod.readCheckReceiptPreview(raw).ok, false)
  }
  const result = mod.readCheckReceiptPreview(JSON.stringify(receiptPreview))
  assert.deepEqual(result, { ok: true, records: receiptPreview.records.map(({ kind, reported_verdict, checkout_status }) =>
    ({ kind, reported_verdict, checkout_status })) })
})

test('receipt behavior coverage refuses mismatched or command-backed native results', () => {
  const fixture = { id: 'alias', behavior: 'Edit an alias', expected: 'The draft remains local.',
    surface: 'fixture', check: 1, observed: 'pass' }
  const native = { id: 'picker', behavior: 'Open file dialog', expected: 'The OS opens the picker.',
    surface: 'native-desktop', check: null, observed: 'not_exercised' }
  const read = (coverage) => mod.readCheckReceiptPreview(JSON.stringify({ ...receiptPreview, coverage }))
  assert.deepEqual(read([fixture, native]).coverage, [fixture, native])
  for (const invalid of [[{ ...fixture, observed: 'fail' }], [{ ...native, check: 1, observed: 'pass' }],
    [{ ...native, observed: 'pass' }], [fixture, fixture], [{ ...fixture, check: 3 }]]) {
    assert.equal(read(invalid).ok, false)
  }
})

test('workflow receipt file stays local, respects size, and cannot replace a newer preview', async (t) => {
  const requests = []
  const snapshot = overview()
  const run = { ...snapshot.runs[0], allowed_actions: ['record_check'] }
  const path = `/workflow-runs/${run.id}`
  const panel = mountPanel({ rest: async (url, options) => {
    requests.push([url, options?.method ?? 'GET'])
    if (url === '/overview') return snapshot
    if (url === '/policy') return { ok: true, revision: snapshot.revision, policy: snapshot.policy }
    assert.equal(url, path)
    return { ok: true, operator_writes: true, run }
  } })
  t.after(panel.unmount)
  await flushRequests()
  panel.click('Overview')
  panel.click(`View run ${run.id}`)
  await flushRequests()

  const chooseFile = (file) => selectReceiptFile(panel, file)
  await chooseFile(new Blob([JSON.stringify(receiptPreview)], { type: 'application/json' }))
  assert.ok(panel.find('p', '2 of 2 receipts need review'))
  let opened = false
  await chooseFile({ size: 16385, arrayBuffer() { opened = true; throw new Error('unexpected read') } })
  assert.equal(opened, false)
  assert.ok(panel.find('p', 'Receipt previews are limited to 16 KiB.'))
  await chooseFile(new Blob([new Uint8Array([0xff])]))
  assert.ok(panel.find('p', 'Could not read an evidence-preview JSON file as UTF-8.'))

  let finish
  const late = chooseFile({ size: 42, arrayBuffer: () => new Promise((resolve) => { finish = resolve }) })
  submitReceiptPreview(panel, JSON.stringify({ ...receiptPreview, records: [receiptPreview.records[0]] }))
  finish(await new Blob([JSON.stringify(receiptPreview)]).arrayBuffer())
  await late
  assert.ok(panel.find('p', '1 receipt needs review'))

  const closing = chooseFile({ size: 42, arrayBuffer: () => new Promise((resolve) => { finish = resolve }) })
  panel.click('Close run details')
  panel.click(`View run ${run.id}`)
  await flushRequests()
  finish(await new Blob([JSON.stringify(receiptPreview)]).arrayBuffer())
  await closing
  assert.equal(panel.find('table', 'Reported check receipts'), undefined)
  assert.deepEqual(requests, [['/overview', 'GET'], ['/policy', 'GET'], [path, 'GET'], [path, 'GET']])
})

test('workflow next action summary mirrors the exact-version handoff for owners and nonowners', () => {
  const run = { ...overview().runs[0], allowed_actions: ['record_check'] }
  const next = { action: 'record_check', role: 'operator', check: 'implementation_complete' }
  const line = mod.workflowNextActionSummary(run, next, true)
  assert.match(line, /Next action from the handoff: Record a required check \(Implementation complete\) — operator\./)
  assert.match(mod.workflowNextActionSummary(run, next, false), /requires a Desktop connection with owner access/)
  assert.doesNotMatch(mod.workflowNextActionSummary(run, next, false), /— operator\./)
  assert.match(mod.workflowNextActionSummary({ ...run, policy_stale: true }, { action: 'create', role: 'workflow_owner' }, false),
    /Create a new run because the policy changed — workflow owner\./)
  assert.match(mod.workflowNextActionSummary({ ...run, state: 'blocked' }, { action: 'resume', role: 'workflow_owner' }, false),
    /Resume the blocked run — workflow owner\./)
  assert.equal(mod.workflowNextActionSummary(run, { action: 'reload', role: 'operator' }, false),
    'Next action from the handoff: Reload the run.')
  assert.equal(mod.workflowNextActionSummary(run, null, true), null)
  assert.equal(mod.workflowNextActionSummary(run, { action: 'invented', role: 'operator' }, true), null)
})

for (const observed of ['exact write', 'mismatched readback']) {
  test(`workflow check form records an exact artifact (${observed})`, async (t) => {
    const requests = []
    const snapshot = overview()
    const run = { ...snapshot.runs[0], allowed_actions: ['record_check'] }
    const path = `/workflow-runs/${run.id}`
    const expected = { version: run.version, artifact: run.artifact, check: 'tests_pass', outcome: 'pass' }
    let current = run
    const panel = mountPanel({ rest: async (url, options) => {
      requests.push([url, options?.method ?? 'GET'])
      if (url === '/overview') return snapshot
      if (url === '/policy') return { ok: true, revision: snapshot.revision, policy: snapshot.policy }
      if (url === `${path}/checks`) {
        assert.deepEqual(options.body, expected)
        current = { ...current, version: current.version + 1, evidence: { ...current.evidence,
          checks: { ...current.evidence.checks, tests_pass: { outcome: 'pass', actor: 'operator' } } } }
        return { ...expected, ok: true, id: run.id, revision: current.revision, version: current.version }
      } else assert.equal(url, path)
      const unconfirmed = observed === 'mismatched readback' && requests.filter(([url]) => url === path).length === 2
      return { ok: true, operator_writes: true, run: unconfirmed ? run : current }
    } })
    t.after(panel.unmount)
    await flushRequests()
    panel.click('Overview')
    panel.click(`View run ${run.id}`)
    await flushRequests()
    if (observed === 'exact write') {
      submitReceiptPreview(panel, JSON.stringify(receiptPreview))
      assert.ok(panel.find('table', 'Reported check receipts'))
      assert.ok(panel.find('th', '1 · Test'))
      assert.ok(panel.find('th', '2 · Build'))
      assert.ok(panel.find('p', '2 of 2 receipts need review'))
      assert.ok(panel.find('h3', 'Required checks · 1/4 passed'))
      assert.deepEqual(requests, [['/overview', 'GET'], ['/policy', 'GET'], [path, 'GET']])
    }
    const submit = panel.find('form', 'Record workflow check').onSubmit
    assert.equal(panel.find('select', 'Required check').defaultValue, '', 'separate evidence entry requires an explicit choice')
    const event = { preventDefault() {}, currentTarget: { elements: { namedItem: (name) => ({ value: expected[name] }) } } }
    submit(event)
    submit(event)
    await flushRequests()
    if (observed === 'exact write') {
      assert.ok(panel.find('p', 'Check recording confirmed at version 3.'))
      assert.ok(panel.find('h3', 'Required checks · 2/4 passed'))
      assert.equal(panel.find('table', 'Reported check receipts'), undefined)
    } else {
      assert.ok(panel.find('p', 'Check recording not confirmed. Reload the run before trying again. The recorded check did not match the run readback.'))
      assert.equal(panel.find('form', 'Record workflow check'), undefined)
      panel.click('Reload run')
      await flushRequests()
      assert.ok(panel.find('h3', 'Required checks · 2/4 passed'))
    }
    assert.deepEqual(requests.slice(2, 5), [[path, 'GET'], [`${path}/checks`, 'POST'], [path, 'GET']])
    assert.equal(requests.filter(([, method]) => method === 'POST').length, 1)
  })
}

test('recording a judge report reads back the exact verdict without approving the run', async (t) => {
  const snapshot = overview()
  const seed = snapshot.runs[0]
  const run = { ...seed, state: 'review', allowed_actions: ['record_judge_verdict', 'approve'], evidence: { ...seed.evidence,
    checks: Object.fromEntries(Object.keys(seed.evidence.checks).map((id) => [id, { outcome: 'pass', actor: 'operator' }])),
  } }
  const path = `/workflow-runs/${run.id}`, digest = 'b'.repeat(64)
  const verdict = { decision: 'pass', report_digest: digest, artifact: run.artifact, revision: run.revision,
    reviewed_version: run.version, recorded_by: 'operator' }
  const writes = []
  const panel = mountPanel({ rest: async (url, options) => {
    if (options?.method === 'POST') {
      writes.push([url, options.body])
      return { ok: true, id: run.id, version: run.version + 1, artifact: run.artifact, revision: run.revision, judge_verdict: verdict }
    }
    if (url !== path) return snapshot
    return { ok: true, operator_writes: true, run: writes.length ? { ...run, version: run.version + 1,
      allowed_actions: ['approve'], evidence: { ...run.evidence, judge_verdict: verdict } } : run }
  } })
  t.after(panel.unmount)
  await flushRequests()
  panel.click('Overview')
  panel.click(`View run ${run.id}`)
  await flushRequests()
  const submit = panel.find('form', 'Record judge verdict').onSubmit
  const fields = { decision: { value: 'pass' }, report_digest: { value: digest }, confirmed: { checked: true } }
  await submit({ preventDefault() {}, currentTarget: { elements: { namedItem: (id) => fields[id] } } })
  await flushRequests()
  assert.deepEqual(writes, [[`${path}/judge-verdict`, { version: run.version, artifact: run.artifact, decision: 'pass', report_digest: digest }]])
  assert.ok(panel.find('p', 'Judge verdict confirmed at version 3.'))
  assert.ok(panel.find('p', 'Ready for operator approval.'))
  assert.ok(panel.button('Approve run…'))
  assert.equal(panel.button('Confirm approval'), undefined)
  const receipt = JSON.parse(decodeURIComponent(panel.find('a', 'Download handoff JSON').href.split(',')[1]))
  assert.equal(receipt.operator_approved, false)
  assert.deepEqual(receipt.judge_verdict, verdict)
})

test('Workflow Judge settings save both alias choices and alias autosave preserves them', async (t) => {
  const snapshot = overview()
  const name = Object.keys(snapshot.policy.aliases)[0]
  snapshot.policy.aliases.reserved = { ...snapshot.policy.aliases[name], model: 'demo-judge:free' }
  const panel = mountPanel({ rest: async (url, options) => {
    if (options?.method === 'PUT') {
      snapshot.revision++
      snapshot.policy = options.body.policy
    }
    return snapshot
  } })
  t.after(panel.unmount)
  await flushRequests()
  panel.click('Settings')
  const choose = (field, value) => panel.find('select', field).onChange({ target: { value } })
  assert.ok(panel.find('select', 'Workflow Judge model'))
  choose('Workflow Judge mode', 'on_demand')
  choose('Workflow Judge model', name)
  choose('Fallback judge model', 'reserved')
  assert.deepEqual(mod.policyChangeSummary(snapshot.policy, panel.snapshot().draft).controls,
    ['Workflow Judge mode: Off → On demand', `Workflow Judge model: Not set → ${name}`, 'Fallback judge model: Not set → reserved'])
  panel.runAutosave()
  await flushRequests()
  assert.deepEqual(snapshot.policy.review, { mode: 'on_demand', primary_alias: name, fallback_alias: 'reserved', required_workflows: [] })
  const checkbox = panel.find('input', 'reserved judge only')
  assert.equal(checkbox.checked, false)
  checkbox.onChange({ target: { checked: true } })
  assert.equal(panel.snapshot().aliasSavePending, true)
  const pending = panel.snapshot()
  assert.equal(mod.aliasAutoPolicy(pending.overview.policy, pending.draft).aliases.reserved.judge_only, true)
  assert.equal(mod.aliasAutoPolicy(pending.overview.policy, pending.draft).review.fallback_alias, 'reserved')
  panel.runAutosave()
  await flushRequests()
  assert.equal(snapshot.policy.aliases.reserved.judge_only, true)
  assert.equal(snapshot.policy.review.fallback_alias, 'reserved')
  assert.equal(panel.find('select', 'Fallback judge model').value, 'reserved')
  assert.equal(panel.find('input', 'reserved judge only').checked, true)
})

test('Workflow Judge sends an explicitly confirmed artifact and reads back the actual binding without approving', async (t) => {
  const snapshot = overview()
  const seed = snapshot.runs[0]
  const run = { ...seed, state: 'review', allowed_actions: ['run_workflow_judge'], evidence: { ...seed.evidence,
    checks: Object.fromEntries(Object.keys(seed.evidence.checks).map((id) => [id, { outcome: 'pass', actor: 'operator' }])),
  } }
  const path = `/workflow-runs/${run.id}`
  const judge = { source: 'main', alias: null, provider: 'custom:fixture', model: 'demo-contributor:free', reasoning_effort: null }
  const verdict = { artifact: run.artifact, revision: run.revision, reviewed_version: run.version,
    recorded_by: 'workflow_judge', report_digest: 'b'.repeat(64), decision: 'pass', judge }
  const writes = []
  const panel = mountPanel({ rest: async (url, options) => {
    if (options?.method === 'POST') {
      writes.push([url, options.body])
      return { ok: true, id: run.id, version: run.version + 1, artifact: run.artifact, revision: run.revision, judge_verdict: verdict }
    }
    if (url !== path) return snapshot
    return { ok: true, operator_writes: true, run: writes.length ? { ...run, version: run.version + 1,
      allowed_actions: ['approve'], evidence: { ...run.evidence, judge_verdict: verdict } } : run }
  } })
  t.after(panel.unmount)
  await flushRequests()
  panel.click('Overview')
  panel.click(`View run ${run.id}`)
  await flushRequests()
  assert.equal(panel.button('Approve run…'), undefined)
  const submit = panel.find('form', 'Run Orchestra Workflow Judge').onSubmit
  const fields = { artifact_text: { value: '' }, artifact_file: { files: [new File(['\uFEFF+example\r\n'], 'artifact.diff')] },
    confirmed: { checked: false } }
  const event = { preventDefault() {}, currentTarget: { elements: { namedItem: (id) => fields[id] } } }
  await submit(event)
  assert.equal(writes.length, 0)
  fields.confirmed.checked = true
  await submit(event)
  await flushRequests()
  assert.deepEqual(writes, [[`${path}/workflow-judge`, { version: run.version, artifact: run.artifact, artifact_text: '\uFEFF+example\r\n', confirm: true }]])
  assert.ok(panel.find('p', 'Workflow Judge confirmed at version 3.'))
  assert.ok(panel.button('Approve run…'))
  const receipt = JSON.parse(decodeURIComponent(panel.find('a', 'Download handoff JSON').href.split(',')[1]))
  assert.equal(receipt.operator_approved, false)
  assert.deepEqual(receipt.judge_verdict, verdict)
})

test('a confirmed optional verdict refreshes the queue without changing its blockers', async (t) => {
  const snapshot = overview()
  const seed = snapshot.runs[0]
  const run = { ...seed, state: 'review', allowed_actions: ['record_judge_verdict', 'approve'], evidence: { ...seed.evidence,
    checks: Object.fromEntries(Object.keys(seed.evidence.checks).map((id) => [id, { outcome: 'pass', actor: 'operator' }])),
  } }
  const path = `/workflow-runs/${run.id}`, digest = 'b'.repeat(64)
  const verdict = { decision: 'pass', report_digest: digest, artifact: run.artifact, revision: run.revision,
    reviewed_version: run.version, recorded_by: 'operator' }
  const updatedRun = { ...run, version: run.version + 1, allowed_actions: ['approve'],
    evidence: { ...run.evidence, judge_verdict: verdict } }
  let recorded = false
  const requests = []
  const panel = mountPanel({ rest: async (url, options) => {
    requests.push([url, options?.method ?? 'GET'])
    if (url === '/overview') return snapshot
    if (url === '/policy') return { ok: true, revision: snapshot.revision, policy: snapshot.policy }
    if (url === '/workflow-runs') return { ok: true, runs: [queueRow(run.id, {
      version: recorded ? run.version + 1 : run.version, state: 'review', revision: run.revision,
      needs_operator: ['approval'],
    })], next_cursor: null }
    if (url === `${path}/judge-verdict` && options?.method === 'POST') {
      recorded = true
      return { ok: true, id: run.id, version: run.version + 1, artifact: run.artifact, revision: run.revision, judge_verdict: verdict }
    }
    assert.equal(url, path)
    return { ok: true, operator_writes: true, run: recorded ? updatedRun : run }
  } })
  t.after(panel.unmount)
  await flushRequests()
  panel.click('Overview')
  await submitQueue(panel)
  await flushRequests()
  assert.ok(panel.find('td', 'Readiness not approved'))
  await panel.button(`View queued run ${run.id}`).onClick({ currentTarget: { focus() {} } })
  await flushRequests()
  const submit = panel.find('form', 'Record judge verdict').onSubmit
  const fields = { decision: { value: 'pass' }, report_digest: { value: digest }, confirmed: { checked: true } }
  await submit({ preventDefault() {}, currentTarget: { elements: { namedItem: (id) => fields[id] } } })
  await flushRequests()
  assert.deepEqual(requests.slice(-3), [[`${path}/judge-verdict`, 'POST'], [path, 'GET'], ['/workflow-runs', 'GET']])
  assert.ok(panel.find('td', 'Readiness not approved'))
  assert.ok(panel.find('td', `v${run.version + 1}`))
})

for (const outcome of ['confirmed', 'unconfirmed', 'read only']) {
  test(`workflow approval requires explicit confirmation (${outcome})`, async (t) => {
    const snapshot = overview()
    const seed = snapshot.runs[0]
    const run = { ...seed, state: 'review', allowed_actions: ['approve'], evidence: { ...seed.evidence,
      checks: Object.fromEntries(Object.keys(seed.evidence.checks).map((check) => [check, { outcome: 'pass', actor: 'operator' }])),
    } }
    const path = `/workflow-runs/${run.id}`
    const approval = { actor: 'operator', decision: 'approved', artifact: run.artifact, revision: run.revision }
    const posts = []
    let detailReads = 0
    const panel = mountPanel({ rest: async (url, options) => {
      if (options?.method === 'POST') {
        posts.push([url, options.body])
        return { ok: true, id: run.id, version: 3, artifact: run.artifact, revision: run.revision, approval }
      }
      if (url === '/overview') return snapshot
      if (url === '/policy') return { ok: true, revision: snapshot.revision, policy: snapshot.policy }
      assert.equal(url, path)
      detailReads += 1
      const ready = detailReads > 1 && outcome === 'confirmed'
      return { ok: true, operator_writes: outcome !== 'read only', run: ready ? {
        ...run, state: 'ready', version: 3, allowed_actions: ['archive'], evidence: { ...run.evidence, approval },
      } : run }
    } })
    t.after(panel.unmount)
    await flushRequests()
    panel.parallelInput().onChange({ target: { value: '5' } })
    panel.click('Overview')
    panel.click(`View run ${run.id}`)
    await flushRequests()
    if (outcome === 'read only') {
      assert.ok(panel.find('p', 'Ready for operator approval.'))
      assert.equal(panel.button('Approve run…'), undefined)
      assert.deepEqual(posts, [])
      return
    }
    panel.click('Approve run…')
    assert.deepEqual(posts, [])
    panel.click('Cancel approval')
    assert.equal(panel.button('Confirm approval'), undefined)
    assert.deepEqual(posts, [])
    panel.click('Approve run…')
    const confirm = panel.button('Confirm approval').onClick
    confirm()
    confirm()
    await flushRequests()
    assert.deepEqual(posts, [[`${path}/approval`, { version: 2, artifact: run.artifact }]])
    assert.equal(detailReads, 2)
    assert.equal(panel.button('Confirm approval'), undefined)
    if (outcome === 'confirmed') {
      assert.ok(panel.find('p', 'Approval confirmed at version 3.'))
      assert.ok(panel.find('p', `Approved under policy r${run.revision}.`))
    } else {
      assert.ok(panel.find('p', 'Approval not confirmed. Reload the run before trying again. The stored approval did not match the run readback.'))
      assert.equal(panel.button('Approve run…'), undefined)
      panel.click('Reload run')
      await flushRequests()
      assert.ok(panel.button('Approve run…'))
    }
    panel.click('Settings')
    assert.equal(panel.parallelInput().value, '5')
  })
}

for (const confirmed of [true, false]) {
  test(`workflow archive confirms run removal (${confirmed})`, async (t) => {
    const snapshot = overview()
    const run = { ...snapshot.runs[0], policy_stale: true, allowed_actions: ['archive'] }
    const path = `/workflow-runs/${run.id}`
    const { id, version, artifact, revision, state, policy_stale } = run
    const requests = []
    const fresh = Promise.withResolvers()
    const archiveEvent = { id: 10, at: 1766200001, kind: 'workflow', detail: { id, workflow: run.workflow, state, action: 'archive' } }
    let overviewReads = 0
    const panel = mountPanel({ rest: async (url, options) => {
      if (url === '/overview') return ++overviewReads === 1 ? snapshot : fresh.promise
      if (url === '/policy') return { ok: true, revision: snapshot.revision, policy: snapshot.policy }
      requests.push([url, options?.method ?? 'GET', options?.body])
      if (url === path) return { ok: true, operator_writes: true, run }
      assert.equal(url, `${path}/archive`)
      if (options?.method === 'POST') return { ok: true, receipt: { id, version, artifact, revision, state, policy_stale } }
      return { ok: true, archive: { id: confirmed ? id : 'c'.repeat(32), workflow: run.workflow, state, action: 'archive' } }
    } })
    t.after(panel.unmount)
    await flushRequests()
    panel.parallelInput().onChange({ target: { value: '5' } })
    panel.click('Overview')
    panel.click(`View run ${id}`)
    await flushRequests()
    panel.click('Archive run…')
    assert.equal(requests.length, 1)
    panel.click('Cancel archive')
    assert.equal(panel.button('Confirm archive'), undefined)
    panel.click('Archive run…')
    const archive = panel.button('Confirm archive').onClick
    const receiptLink = () => panel.find('a', 'Download archive receipt JSON')
    assert.equal(receiptLink(), undefined)
    archive()
    archive()
    assert.equal(receiptLink(), undefined, 'pending archive must not expose a receipt')
    await flushRequests()
    assert.deepEqual(requests, [[path, 'GET', undefined], [`${path}/archive`, 'POST', { version, artifact }],
      [`${path}/archive`, 'GET', undefined]])
    assert.equal(panel.button('Confirm archive'), undefined)
    if (confirmed) {
      assert.ok(panel.find('h3', 'Archive receipt'))
      assert.ok(panel.find('code', artifact))
      assert.ok(receiptLink())
      assert.equal(receiptLink().download, `orchestra-archive-${id}-v${version}.json`)
      assert.deepEqual(JSON.parse(decodeURIComponent(receiptLink().href.split(',')[1])), {
        schema: 'orchestra.archive-receipt.v1', id, version, artifact, revision, state, policy_stale,
      })
      assert.equal(requests.length, 3, 'the receipt download is local')
      assert.equal(panel.button(`View run ${id}`), undefined)
      panel.click('View run in Timeline')
      assert.equal(panel.find('select', 'Filter workflow run').value, id)
      assert.ok(panel.find('p', 'No matching events in this snapshot.'))
      assert.equal(panel.find('a', 'Download activity JSON'), undefined, 'Must not export before the archive audit read')
      assert.equal(overviewReads, 2, 'Archive readback should trigger one fresh activity read')
      fresh.resolve({ ...snapshot, runs: [], events: [archiveEvent, ...snapshot.events] })
      await flushRequests()
      const link = panel.find('a', 'Download activity JSON')
      const data = JSON.parse(decodeURIComponent(link.href.split(',')[1]))
      assert.equal(data.filters.run, id)
      assert.deepEqual(data.events.map((event) => [event.id, event.workflow.action]), [[10, 'archive']])
    } else {
      assert.equal(overviewReads, 1, 'An unconfirmed archive does not trigger a fresh snapshot')
      assert.equal(panel.find('h3', 'Archive receipt'), undefined)
      assert.equal(receiptLink(), undefined)
      assert.ok(panel.find('p', 'Archive not confirmed. Check Timeline or reload the run before trying again.'))
      assert.equal(panel.button('Archive run…'), undefined)
    }
    panel.click('Settings')
    assert.equal(panel.parallelInput().value, '5')
  })
}

async function exerciseArchiveSaveOverlap(t, archiveBeforeSave) {
  const current = overview()
  const run = { ...current.runs[0], policy_stale: true, allowed_actions: ['archive'] }
  const { id, version, artifact, revision, state, policy_stale } = run
  const archivePath = `/workflow-runs/${id}/archive`
  const marker = Promise.withResolvers()
  const pendingOverview = Promise.withResolvers()
  const save = Promise.withResolvers()
  const requested = policy({ max_parallel: 5 })
  const updated = overview({ revision: 4, policy: requested, runs: [], events: [
    { id: 10, at: 1766200001, kind: 'workflow', detail: { id, workflow: run.workflow, state, action: 'archive' } },
  ] })
  let overviewReads = 0
  let policyReads = 0
  const panel = mountPanel({ rest: async (url, options) => {
    if (url === '/overview') {
      overviewReads += 1
      if (overviewReads === 1) return current
      if (overviewReads === 2 && archiveBeforeSave) return pendingOverview.promise
      return updated
    }
    if (url === '/policy' && options?.method === 'PUT') return save.promise
    if (url === '/policy') return ++policyReads <= (archiveBeforeSave ? 2 : 1)
      ? { ok: true, revision: 3, policy: current.policy } : { ok: false, error: 'Unavailable' }
    if (url === `/workflow-runs/${id}`) return { ok: true, operator_writes: true, run }
    assert.equal(url, archivePath)
    if (options?.method === 'POST') return { ok: true, receipt: { id, version, artifact, revision, state, policy_stale } }
    return marker.promise
  } })
  t.after(panel.unmount)
  await flushRequests()
  panel.parallelInput().onChange({ target: { value: '5' } })
  panel.click('Overview')
  panel.click(`View run ${id}`)
  await flushRequests()
  panel.click('Archive run…')
  panel.click('Confirm archive')
  await flushRequests()
  const archive = { ok: true, archive: { id, workflow: run.workflow, state, action: 'archive' } }
  if (archiveBeforeSave) {
    marker.resolve(archive)
    await flushRequests()
    assert.ok(panel.find('h3', 'Archive receipt'))
    assert.equal(overviewReads, 2, 'archive activity is still in flight')
  }
  panel.click('Settings')
  panel.editor().onChange({ target: { value: mod.dumpPolicy(panel.snapshot().draft) } })
  panel.click('Save policy')
  assert.equal(panel.snapshot().saving, true, 'save must remain in flight')
  if (!archiveBeforeSave) {
    marker.resolve(archive)
    await flushRequests()
    assert.equal(overviewReads, 1, 'wait for the in-flight policy save')
  }
  save.resolve({ ok: true, revision: 4, policy: requested })
  await flushRequests()
  assert.equal(overviewReads, archiveBeforeSave ? 3 : 2, 'save must replace unfinished archive activity')
  if (archiveBeforeSave) pendingOverview.resolve(current)
  await flushRequests()
  assert.equal(panel.snapshot().savedUnverified, true, 'activity does not verify the policy write')
  assert.equal(panel.parallelInput().value, '5')
  panel.click('Timeline')
  const link = panel.find('a', 'Download activity JSON')
  assert.ok(link)
  const data = JSON.parse(decodeURIComponent(link.href.split(',')[1]))
  assert.deepEqual(data.events.map((event) => [event.id, event.workflow.runId, event.workflow.action]), [[10, id, 'archive']])
}

for (const archiveBeforeSave of [false, true]) {
  test(`archive refresh survives an acknowledged policy save without readback (archive first: ${archiveBeforeSave})`,
    async (t) => exerciseArchiveSaveOverlap(t, archiveBeforeSave))
}

if (process.env.ORCHESTRA_TIMELINE_SCENARIO === 'workflow' && process.env.ORCHESTRA_TIMELINE_SNAPSHOT) {
  test('archive click exports exact authenticated host activity', async (t) => {
    const { historical, archived, archive_receipt: receipt, archive_marker: marker,
      archive_detail: detail, policy_rehearsal: policy } = JSON.parse(readFileSync(process.env.ORCHESTRA_TIMELINE_SNAPSHOT, 'utf8'))
    assert.equal(detail.operator_writes, true)
    const id = detail.run.id
    const runPath = `/workflow-runs/${id}`
    const archivePath = `${runPath}/archive`
    const fresh = Promise.withResolvers()
    let markerRead = false
    let overviewReads = 0
    const panel = mountPanel({ rest: async (url, options) => {
      if (url === '/policy') return policy.readback
      if (url === '/overview') {
        if (++overviewReads === 1) return historical
        assert.equal(markerRead, true, 'Refresh must start after reading the archive marker')
        return fresh.promise
      }
      if (url === runPath) return detail
      assert.equal(url, archivePath)
      if (options?.method === 'POST') {
        const { version, artifact } = receipt
        assert.deepEqual(options.body, { version, artifact })
        return { ok: true, receipt }
      }
      assert.equal(options?.method ?? 'GET', 'GET')
      markerRead = true
      return marker
    } })
    t.after(panel.unmount)
    await flushRequests()
    const hostCap = String(policy.readback.delegation.max_concurrent_children)
    assert.equal(panel.find('output', 'Max parallel').children, hostCap)
    panel.briefInput().onChange({ target: { value: '15000' } })
    panel.click('Overview')
    panel.click(`View run ${id}`)
    await flushRequests()
    panel.click('Archive run…')
    panel.click('Confirm archive')
    await flushRequests()
    assert.ok(panel.find('h3', 'Archive receipt'))
    panel.click('View run in Timeline')
    assert.equal(panel.find('a', 'Download activity JSON'), undefined)
    assert.equal(overviewReads, 2)
    fresh.resolve(archived)
    await flushRequests()
    const link = panel.find('a', 'Download activity JSON')
    const record = JSON.parse(decodeURIComponent(link.href.split(',')[1]))
    const expected = archived.events.filter((event) => event.kind === 'workflow' && event.detail.id === id)
    assert.ok(archived.events.some((event) => event.kind === 'workflow' && event.detail.id !== id))
    assert.equal(expected[0].detail.action, 'archive')
    assert.deepEqual(record.events.map((event) => ({ id: event.id, at: event.at, action: event.workflow.action })),
      expected.map((event) => ({ id: event.id, at: event.at, action: event.detail.action })))
    assert.equal(record.filters.run, id)
    assert.ok(record.events.every((event) => event.workflow.runId === id))
    panel.click('Settings')
    assert.equal(panel.briefInput().value, '15000')
    assert.equal(panel.find('output', 'Max parallel').children, hostCap)
  })
  test('checkout receipt preview leaves host workflow evidence unchanged until confirmed write', async (t) => {
    const { check_preview: fixture, local_receipt_preview: report } = JSON.parse(readFileSync(process.env.ORCHESTRA_TIMELINE_SNAPSHOT, 'utf8'))
    const { overview: snapshot, detail, payload, receipt, readback } = fixture
    const path = `/workflow-runs/${detail.run.id}`
    const calls = []
    let recorded = false
    const panel = mountPanel({ rest: async (url, options) => {
      calls.push([url, options?.method ?? 'GET'])
      if (url === '/overview') return snapshot
      if (url === '/policy') return { ok: true, revision: snapshot.revision, policy: snapshot.policy }
      if (url === `${path}/checks`) {
        assert.equal(options.method, 'POST')
        assert.deepEqual(options.body, payload)
        recorded = true
        return receipt
      }
      assert.equal(url, path)
      return recorded ? readback : detail
    } })
    t.after(panel.unmount)
    await flushRequests()
    panel.click('Overview')
    panel.click(`View run ${detail.run.id}`)
    await flushRequests()
    await selectReceiptFile(panel, new Blob([JSON.stringify(report)], { type: 'application/json' }))
    assert.ok(panel.find('code', detail.run.artifact))
    assert.ok(panel.find('th', '1 · Test'))
    assert.ok(panel.find('th', '2 · Test'))
    assert.ok(panel.find('p', '1 of 2 receipts need review'))
    assert.ok(panel.find('h3', 'Required checks · 3/4 passed'))
    assert.deepEqual(calls, [['/overview', 'GET'], ['/policy', 'GET'], [path, 'GET']])
    const check = panel.find('form', 'Record workflow check')
    check.onSubmit({ preventDefault() {}, currentTarget: { elements: { namedItem: (name) => ({ value: payload[name] }) } } })
    await flushRequests()
    assert.deepEqual(calls.slice(3), [[`${path}/checks`, 'POST'], [path, 'GET']])
    assert.ok(panel.find('p', `Check recording confirmed at version ${readback.run.version}.`))
    assert.ok(panel.find('h3', 'Required checks · 4/4 passed'))
    assert.equal(panel.find('table', 'Reported check receipts'), undefined)
  })

  test('retained Timeline exports a host archive no longer in Overview', async (t) => {
    const { busy, retained, archive_receipt: receipt } = JSON.parse(readFileSync(process.env.ORCHESTRA_TIMELINE_SNAPSHOT, 'utf8'))
    const calls = []
    const panel = mountPanel({ rest: async (url, options) => {
      if (url === '/overview') return busy
      if (url === '/policy') return { ok: true, revision: busy.revision, policy: busy.policy }
      calls.push([url, options?.method ?? 'GET'])
      return retained
    } })
    t.after(panel.unmount)
    await flushRequests()
    panel.click('Timeline')
    panel.find('input', 'Exact workflow run ID').onChange({ target: { value: receipt.id } })
    panel.click('Find run by ID')
    await flushRequests()
    const href = panel.find('a', 'Download loaded run activity JSON').href
    const data = JSON.parse(decodeURIComponent(href.split(',')[1]))
    assert.deepEqual(calls, [[`/activity?run_id=${receipt.id}`, 'GET']])
    assert.equal(data.run_id, receipt.id)
    assert.equal(data.events[0].workflow.action, 'archive')
    assert.deepEqual(data.events.map(({ id, at, workflow }) => [id, at, workflow.runId, workflow.action]),
      retained.events.map(({ id, at, detail }) => [id, at, detail.id, detail.action]))
    assert.doesNotMatch(JSON.stringify(data), /artifact|"version"/)
    assert.equal(busy.events.some((event) => event.detail.id === receipt.id), false)
  })
}

test('Timeline finds retained archive events beyond Overview and exports only the loaded page', async (t) => {
  const id = 'a'.repeat(32)
  const other = 'c'.repeat(32)
  const event = (eventId, action, run = id) => ({ id: eventId, at: 1766200000, kind: 'workflow',
    detail: { id: run, workflow: 'feature', state: 'ready', action, artifact: 'b'.repeat(64), version: 4 } })
  const retained = Array.from({ length: 30 }, (_, index) => event(80 - index, index === 0 ? 'archive' : 'record_check'))
  const recent = overview({ events: [event(200, 'submit', other)], runs: [] })
  const calls = []
  const panel = mountPanel({ rest: async (url, options) => {
    if (url === '/overview') return recent
    if (url === '/policy') return { ok: true, revision: recent.revision, policy: recent.policy }
    calls.push([url, options?.method ?? 'GET'])
    if (url === `/activity?run_id=${id}`) return { ok: true, run_id: id, events: retained, next_before: 51 }
    assert.equal(url, `/activity?run_id=${id}&before=51`)
    return { ok: true, run_id: id, events: [event(1, 'create')], next_before: null }
  } })
  t.after(panel.unmount)
  await flushRequests()
  panel.parallelInput().onChange({ target: { value: '5' } })
  panel.click('Timeline')
  const input = panel.find('input', 'Exact workflow run ID')
  assert.ok(input, 'Timeline should expose a retained-history search')
  input.onChange({ target: { value: id } })
  panel.click('Find run by ID')
  await flushRequests()
  const readExport = () => JSON.parse(decodeURIComponent(panel.find('a', 'Download loaded run activity JSON').href.split(',')[1]))
  const first = readExport()
  assert.equal(first.run_id, id)
  assert.equal(first.next_before, 51)
  assert.equal(first.events.length, 30)
  assert.equal(first.events[0].workflow.action, 'archive')
  assert.ok(first.events.every(({ workflow }) => workflow.runId === id))
  assert.doesNotMatch(JSON.stringify(first), /artifact|"version"/)
  panel.click('Older page')
  await flushRequests()
  const older = readExport()
  assert.equal(older.before, 51)
  assert.equal(older.next_before, null)
  assert.deepEqual(older.events.map(({ id }) => id), [1])
  assert.deepEqual(calls, [[`/activity?run_id=${id}`, 'GET'], [`/activity?run_id=${id}&before=51`, 'GET']])
  panel.click('Settings')
  assert.equal(panel.parallelInput().value, '5')
})

test('retained activity reader refuses wrong-run rows and nonadvancing cursors', async () => {
  const id = 'a'.repeat(32)
  const row = { id: 4, at: 1766200000, kind: 'workflow', detail: { id, workflow: 'feature', state: 'ready', action: 'archive' } }
  const payload = { ok: true, run_id: id, events: [row], next_before: null }
  for (const raw of [{ ...payload, run_id: 'b'.repeat(32) },
    { ...payload, events: [{ ...row, detail: { ...row.detail, id: 'b'.repeat(32) } }] },
    { ...payload, next_before: row.id }, { ...payload, events: [{ ...row, id: 5 }] }]) {
    assert.equal((await mod.readRunActivity({ rest: async () => raw }, id, 5)).ok, false)
  }
})

test('route history reads a filtered retained page without exporting raw fields', async () => {
  const filters = { kind: 'route_refused', role: 'reviewer', alias: 'senior' }
  const row = { id: 21, at: 1766200000, kind: 'route_refused', detail: { role: 'reviewer', revision: 2,
    reason: 'no_eligible_route', skipped: [{ alias: 'senior', reason: 'admission_limit' }], private: 'never copy raw response' } }
  const raw = { ok: true, events: [row], next_before: null }
  const calls = []
  const result = await mod.readRouteActivity({ rest: async (path, opts) => { calls.push([path, opts]); return raw } }, filters, 25)
  assert.deepEqual(calls, [['/route-activity?kind=route_refused&role=reviewer&alias=senior&before=25', undefined]])
  assert.equal(result.ok, true)
  assert.deepEqual(result.page.events.map(({ id }) => id), [21])
  assert.equal(result.page.events[0].route.skipped[0].alias, 'senior')
  assert.doesNotMatch(JSON.stringify(result.page), /never copy raw response/)
  for (const bad of [{ ...raw, next_before: row.id }, { ...raw, events: [{ ...row, id: 25 }] },
    { ...raw, events: [{ ...row, detail: { ...row.detail, role: 'coder' } }] },
    { ...raw, events: [{ ...row, detail: { ...row.detail, skipped: [] } }] }]) {
    assert.equal((await mod.readRouteActivity({ rest: async () => bad }, filters, 25)).ok, false)
  }
})

test('route history reads the authenticated host page', {
  skip: !process.env.ORCHESTRA_TIMELINE_SNAPSHOT || process.env.ORCHESTRA_TIMELINE_SCENARIO !== 'registration',
}, async () => {
  const { route_activity: activity } = JSON.parse(readFileSync(process.env.ORCHESTRA_TIMELINE_SNAPSHOT, 'utf8'))
  assert.ok(activity)
  const filters = { kind: 'route_refused', role: 'model', alias: 'text' }
  const result = await mod.readRouteActivity({ rest: async (path) => {
    assert.equal(path, '/route-activity?kind=route_refused&role=model&alias=text')
    return activity
  } }, filters)
  assert.equal(result.ok, true)
  assert.deepEqual(result.page.events.map((event) => event.route.skipped), [[{ alias: 'text', reason: 'Task requires vision' }]])
  assert.equal(result.page.next_before, null)
})

test('route history distinguishes a late policy save from a stale intake pin', async () => {
  const events = [{ id: 21, at: 1766200000, kind: 'route_refused', detail: {
    role: 'scout', revision: 2, reason: 'bound_start_stale', skipped: [],
  } }]
  const result = await mod.readRouteActivity({ rest: async () => ({ ok: true, events, next_before: null }) },
    { kind: 'route_refused' })
  assert.equal(result.ok, true)
  assert.equal(result.page.events[0].route.reason, 'Policy changed before the child could start; preview the route again')
  assert.equal(result.page.events[0].route.revision, 2)
})

test('route history explains a missing Hermes provider guard capability', async () => {
  const reason = 'provider_guard_unsupported'
  const events = [{ id: 22, at: 1766200000, kind: 'route_refused', detail: {
    role: 'model', revision: 3, reason, skipped: [{ alias: 'fast', reason }],
  } }]
  const result = await mod.readRouteActivity({ rest: async () => ({ ok: true, events, next_before: null }) },
    { kind: 'route_refused' })
  assert.equal(result.ok, true)
  const label = 'This Hermes host does not support the active provider guard'
  assert.equal(result.page.events[0].route.reason, label)
  assert.deepEqual(result.page.events[0].route.skipped, [{ alias: 'fast', reason: label }])
})

test('Timeline offers a separate on-demand retained route history search', async (t) => {
  const recent = overview({ events: [] })
  const panel = mountPanel({ rest: async (url) => {
    if (url === '/overview') return recent
    if (url === '/policy') return { ok: true, revision: recent.revision, policy: recent.policy }
    throw new Error(`Unexpected automatic request: ${url}`)
  } })
  t.after(panel.unmount)
  await flushRequests()
  panel.click('Timeline')
  const props = panel.find(mod.RouteActivitySearch)
  assert.ok(props)
  let state, seq
  const hooks = {
    useReducer: (reducer, initial) => [state ??= initial, (action) => { state = reducer(state, action) }],
    useRef: (initial) => seq ??= { current: initial },
  }
  const page = Promise.withResolvers()
  const calls = []
  const render = () => withHooks(hooks, () => mod.RouteActivitySearch({ ...props,
    ctx: { rest: async (url) => { calls.push(url); return page.promise } } }))
  const find = (type, label) => [...elements(render())].find((node) => node.type === type
    && (label === undefined || node.props.children === label || node.props['aria-label'] === label))?.props
  find('button', 'Search retained route decisions').onClick()
  assert.deepEqual(calls, [])
  const alias = () => find('input', 'Route history alias')
  const exact = 'a'.repeat(48)
  const pasted = `${exact}b`.slice(0, alias().maxLength)
  alias().onChange({ target: { value: pasted } })
  assert.ok(find('button', 'Find route decisions').disabled)
  assert.ok(find('p', 'Enter an exact Orchestra alias or leave the alias blank.'))
  await find('form').onSubmit({ preventDefault() {} })
  assert.deepEqual(calls, [])
  alias().onChange({ target: { value: exact } })
  const form = find('form')
  const pending = form.onSubmit({ preventDefault() {} })
  alias().onChange({ target: { value: 'expert' } })
  alias().onChange({ target: { value: exact } })
  page.resolve({ ok: true, events: [], next_before: null })
  await pending
  assert.deepEqual(calls, [`/route-activity?alias=${exact}`])
  assert.equal(find('a', 'Download loaded route activity JSON'), undefined)
})

test('retained route history rereads the adjacent newer page and keeps the last page on a failed read', async (t) => {
  const snapshot = overview()
  const calls = []
  const replies = [
    [90, 30, 61], [60, 30, 31], [30, 1, null], null, [60, 30, 31], [90, 30, 61], [60, 30, 31], [89, 1, null],
  ]
  const panel = mountPanel({ rest: async (url, options) => {
    if (url === '/overview') return snapshot
    if (url === '/policy') return { ok: true, revision: snapshot.revision, policy: snapshot.policy }
    calls.push([url, options?.method ?? 'GET'])
    const response = replies.shift()
    if (response === null) return { ok: false, error: 'Read interrupted' }
    const [head, count, next_before] = response
    return { ok: true, next_before, events: Array.from({ length: count }, (_, index) => ({
      id: head - index, at: 1766200000, kind: 'route_refused', detail: {
        role: 'scout', revision: 2, reason: 'no_eligible_route', skipped: [{ alias: 'fast', reason: 'context_limit' }],
      },
    })) }
  } })
  t.after(panel.unmount)
  await flushRequests()
  panel.click('Timeline')
  const find = mountSettingsControl(panel, mod.RouteActivitySearch)
  const button = (label) => find('button', label)
  button('Search retained route decisions').onClick()
  find('select', 'Route history outcome').onChange({ target: { value: 'route_refused' } })
  find('input', 'Route history alias').onChange({ target: { value: 'fast' } })
  await find('form').onSubmit({ preventDefault() {} })
  await button('Older route page').onClick()
  await button('Older route page').onClick()
  const exported = () => JSON.parse(decodeURIComponent(find('a', 'Download loaded route activity JSON').href.split(',')[1]))
  assert.equal(exported().before, 31)
  assert.ok(button('Newer route page'), 'must be able to return to the immediately prior cursor')
  await button('Newer route page').onClick()
  assert.equal(exported().before, 31, 'failed read must leave the last verified page available')
  assert.ok(find('div', 'alert'))
  await button('Newer route page').onClick()
  assert.equal(exported().before, 61)
  assert.equal(exported().events[0].id, 60)
  await button('Newer route page').onClick()
  assert.equal(exported().before, null)
  assert.equal(button('Newer route page'), undefined)

  await button('Older route page').onClick()
  assert.ok(button('Newer route page'))
  find('select', 'Route history role').onChange({ target: { value: 'scout' } })
  assert.equal(find('a', 'Download loaded route activity JSON'), undefined)
  await find('form').onSubmit({ preventDefault() {} })
  assert.equal(button('Newer route page'), undefined)
  const first = '/route-activity?kind=route_refused&alias=fast'
  assert.deepEqual(calls, [first, `${first}&before=61`, `${first}&before=31`, `${first}&before=61`,
    `${first}&before=61`, first, `${first}&before=61`, '/route-activity?kind=route_refused&role=scout&alias=fast']
    .map((url) => [url, 'GET']))
})

test('workflow detail reader rejects a response for a different run or revision-bound artifact', async () => {
  const run = { ...overview().runs[0], allowed_actions: ['record_check'] }
  for (const returned of [{ ...run, id: 'c'.repeat(32) }, { ...run, artifact: 'c'.repeat(64) }]) {
    const ctx = { rest: async () => ({ ok: true, run: returned }) }
    assert.equal((await mod.readWorkflowRun(ctx, run.id)).ok, false)
  }
})

test('Timeline can distinguish a policy-only load from a successfully loaded empty audit', async (t) => {
  const activity = Promise.withResolvers()
  const panel = mountPanel({ rest: async (path) => path === '/overview' ? activity.promise : {
    ok: true, revision: 3, policy: policy(),
  } })
  t.after(panel.unmount)
  await flushRequests()
  panel.click('Timeline')
  assert.ok(panel.find('h2', 'Timeline unavailable'))
  assert.equal(panel.find('select'), undefined)
  activity.resolve(overview({ events: [] }))
  await flushRequests()
  assert.ok(panel.find('p', 'No audit events in this snapshot.'))
  assert.ok(panel.find('select'))
})

test('a cold Desktop-only install points to Agent activation, not policy recovery', async (t) => {
  const calls = []
  const baseline = overview()
  let response = '404: {"detail":"Plugin not found"}'
  const panel = mountPanel({ rest: async (path, options) => {
    calls.push([path, options?.method ?? 'GET'])
    if (response) throw new Error(response)
    return path === '/policy' ? { ok: true, revision: baseline.revision, policy: baseline.policy } : baseline
  } })
  t.after(panel.unmount)
  const setup = () => panel.find('h2', 'Orchestra Agent backend not found')
  const preflight = () => panel.find('code', 'hermes orchestra policy-preflight')
  await flushRequests()
  assert.ok(setup(), 'the native unmounted-plugin response needs the Agent setup path')
  assert.ok(panel.find('strong', 'Desktop: Orchestra'), 'distinguish the separate renderer switch')
  assert.equal(preflight(), undefined, 'no policy check is possible without the Agent half')

  response = '404: {"detail":"Not Found"}'
  panel.click('Retry')
  await flushRequests()
  assert.equal(setup(), undefined, 'a generic missing endpoint is not proof that the Agent is off')
  assert.ok(preflight())

  response = null
  panel.click('Retry')
  await flushRequests()
  assert.equal(setup(), undefined)
  assert.equal(preflight(), undefined)
  assert.ok(panel.parallelInput(), 'a successful retry should open the working Settings tab')
  assert.ok(calls.every(([path, method]) => ['/overview', '/policy'].includes(path) && method === 'GET'))
})

test('policy recovery guidance appears only when committed policy cannot be read', async (t) => {
  let policyReadable = false
  const calls = []
  const baseline = overview()
  const panel = mountPanel({ rest: async (path, options) => {
    calls.push([path, options?.method ?? 'GET'])
    if (path === '/policy' && policyReadable) return { ok: true, revision: baseline.revision, policy: baseline.policy }
    throw new Error('Service unavailable')
  } })
  t.after(panel.unmount)
  const guidance = () => panel.find('code', 'hermes orchestra policy-preflight')
  await flushRequests()
  assert.ok(guidance(), 'a cold load failure needs the read-only recovery command')

  policyReadable = true
  panel.click('Retry')
  await flushRequests()
  assert.equal(guidance(), undefined, 'a failed activity read alone does not need policy recovery')
  panel.parallelInput().onChange({ target: { value: '5' } })
  assert.equal(panel.button('Save policy').disabled, true)

  policyReadable = false
  panel.click('Refresh')
  await flushRequests()
  assert.ok(guidance(), 'a failed policy refresh should show the command alongside the retained draft')
  assert.ok(panel.find('span', 'Saving paused (policy unavailable)'))
  assert.equal(panel.parallelInput().value, '5')
  assert.equal(panel.button('Save policy').disabled, true)

  policyReadable = true
  panel.click('Refresh')
  await flushRequests()
  assert.equal(guidance(), undefined)
  assert.equal(panel.parallelInput().value, '5')
  assert.equal(panel.button('Save policy').disabled, true)
  assert.ok(calls.every(([path, method]) => ['/overview', '/policy'].includes(path) && method === 'GET'))
})

test('Timeline does not export a stale snapshot when both refresh reads fail', async (t) => {
  let fail = false
  let snapshot = overview()
  const panel = mountPanel({ rest: async (path) => {
    if (fail) throw new Error(`${path} unavailable`)
    if (path === '/overview') return snapshot
    assert.equal(path, '/policy')
    return { ok: true, revision: snapshot.revision, policy: snapshot.policy }
  } })
  t.after(panel.unmount)
  await flushRequests()
  panel.parallelInput().onChange({ target: { value: '5' } })
  panel.click('Timeline')
  const exportIds = () => {
    const { href } = panel.find('a', 'Download activity JSON')
    return JSON.parse(decodeURIComponent(href.split(',')[1])).events.map(({ id }) => id)
  }
  assert.deepEqual(exportIds(), [9])

  fail = true
  panel.click('Refresh')
  await flushRequests()
  assert.equal(panel.find('a', 'Download activity JSON'), undefined, 'failed refresh must not restore the stale export')
  assert.ok(panel.find('h2', 'Timeline unavailable'))
  panel.click('Settings')
  assert.equal(panel.parallelInput().value, '5', 'failed activity reads must preserve the draft')

  fail = false
  snapshot = overview({ events: [{ ...snapshot.events[0], id: 10 }] })
  panel.click('Timeline')
  panel.click('Refresh')
  await flushRequests()
  assert.deepEqual(exportIds(), [10])
})

for (const outcome of ['fresh', 'failed', 'older']) {
  test(`policy-first refresh keeps matching activity until the overview settles (${outcome})`, async (t) => {
    const activity = Promise.withResolvers()
    let overviewReads = 0
    const panel = mountPanel({ rest: async (path) => {
      if (path === '/overview') return ++overviewReads === 1 ? overview() : activity.promise
      return { ok: true, revision: 3, policy: policy() }
    } })
    t.after(panel.unmount)
    await flushRequests()
    panel.click('Timeline')
    assert.ok(panel.find('select'))
    panel.click('Refresh')
    await flushRequests()
    assert.ok(panel.find('select'), 'the matching Timeline should stay visible while refreshing')
    assert.ok(panel.find('p', 'Routing policy and workflow evidence · revision 3 · showing last loaded activity'))

    if (outcome === 'failed') activity.reject(new Error('Activity storage is offline.'))
    else activity.resolve(overview({ revision: outcome === 'older' ? 2 : 3, events: [] }))
    await flushRequests()
    assert.equal(Boolean(panel.find('h2', 'Timeline unavailable')), outcome !== 'fresh')
    assert.equal(Boolean(panel.find('p', 'No audit events in this snapshot.')), outcome === 'fresh')
    assert.equal(panel.find('p', 'Routing policy and workflow evidence · revision 3 · showing last loaded activity'), undefined)
  })
}

for (const scenario of [
  { name: 'adopts a newer policy', revision: 4, maxParallel: 2, edited: false },
  { name: 'locks a stale draft without discarding it', revision: 4, maxParallel: 2, edited: true },
  { name: 'retains activity when policy agrees', revision: 3, maxParallel: 4, edited: false },
  { name: 'ignores an older policy', revision: 2, maxParallel: 2, edited: false },
]) {
  test(`Overview-first load ${scenario.name}`, async (t) => {
    const readback = Promise.withResolvers()
    const requests = []
    const panel = mountPanel({ rest: async (path, options) => {
      requests.push([path, options?.method ?? 'GET'])
      return path === '/overview' ? overview() : readback.promise
    } })
    t.after(panel.unmount)
    await flushRequests()
    assert.equal(panel.parallelInput().value, '4', 'Overview may hydrate Settings before policy returns')
    if (scenario.edited) panel.parallelInput().onChange({ target: { value: '8' } })

    readback.resolve({ ok: true, revision: scenario.revision, policy: policy({ max_parallel: scenario.maxParallel }) })
    await flushRequests()

    assert.equal(panel.snapshot().overview.revision, Math.max(3, scenario.revision))
    assert.equal(panel.parallelInput().value, scenario.edited ? '8' : scenario.revision === 4 ? '2' : '4')
    assert.equal(panel.button('Save policy').disabled, true)
    assert.equal(panel.snapshot().baseRevision, scenario.revision === 4 && !scenario.edited ? 4 : 3)
    panel.click('Timeline')
    assert.equal(Boolean(panel.find('h2', 'Timeline unavailable')), scenario.revision === 4)
    assert.deepEqual(requests, [['/overview', 'GET'], ['/policy', 'GET']])
  })
}

test('cold Settings load can save against policy while activity is still pending', async (t) => {
  const activity = Promise.withResolvers()
  const writes = []
  let saved = { ok: true, revision: 4, policy: policy({ enabled: true }) }
  const panel = mountPanel({ rest: async (name, opts) => {
    if (name === '/overview') return activity.promise
    assert.equal(name, '/policy')
    if (opts?.method === 'PUT') {
      writes.push(opts.body)
      saved = { ok: true, revision: 5, policy: opts.body.policy }
    }
    return saved
  } })
  t.after(panel.unmount)
  await flushRequests()
  assert.equal(panel.editor()?.readOnly, false, 'Settings must load before Overview settles')
  assert.equal(panel.snapshot().baseRevision, 4)
  assert.equal(panel.snapshot().overview.activityAvailable, false)
  const requested = policy({ enabled: false })
  panel.editor().onChange({ target: { value: JSON.stringify(requested) } })
  panel.click('Save policy')
  await flushRequests()
  assert.deepEqual(writes, [{ revision: 4, policy: requested }])
  assert.equal(panel.snapshot().baseRevision, 5)
  activity.resolve(overview({ revision: 4, policy: policy({ enabled: true }) }))
  await flushRequests()
  assert.equal(panel.snapshot().baseRevision, 5, 'late Overview cannot roll back verified settings')
})

async function startPanelSave(t, { immediateReadback = false, ambiguous = false, readback }) {
  const requested = policy({ enabled: true })
  const stored = { ok: true, revision: 4, policy: requested }
  const activity = Promise.withResolvers()
  const calls = []
  let firstOverview = true
  let attempted = false
  let firstReadback = true
  const ctx = { rest: async (name, opts) => {
    const method = opts?.method ?? 'GET'
    calls.push(`${method} ${name}`)
    if (name === '/overview') {
      if (!firstOverview) return activity.promise
      firstOverview = false
      return overview()
    }
    assert.equal(name, '/policy')
    if (method === 'PUT') {
      assert.deepEqual(opts.body, { revision: 3, policy: requested })
      attempted = true
      if (ambiguous) throw new Error('Save result timed out')
      return stored
    }
    if (!attempted) return { ok: true, revision: 3, policy: policy() }
    if (firstReadback && !ambiguous) {
      firstReadback = false
      return immediateReadback ? stored : { ok: false, error: 'Readback unavailable' }
    }
    return readback ?? stored
  } }
  const panel = mountPanel(ctx)
  t.after(panel.unmount)
  await flushRequests()
  panel.editor().onChange({ target: { value: JSON.stringify(requested) } })
  panel.click('Save policy')
  await flushRequests()
  return { ...panel, requested, activity, calls }
}

test('panel verifies an exact policy refresh before activity returns and ignores stale activity', async (t) => {
  const panel = await startPanelSave(t, {})
  panel.click('Refresh to verify')
  await flushRequests()
  assert.deepEqual(panel.calls.slice(-2), ['GET /policy', 'GET /overview'])
  assert.equal(panel.editor().readOnly, false, 'exact policy readback must unlock editing before activity returns')
  assert.equal(panel.button('Refresh').disabled, false)
  assert.equal(panel.snapshot().overview.activityAvailable, false)
  assert.match(panel.snapshot().message.text, /verified at revision 4/i)

  panel.activity.resolve(overview())
  await flushRequests()
  assert.equal(panel.snapshot().overview.revision, 4)
  assert.equal(panel.snapshot().baseRevision, 4)
  assert.equal(panel.snapshot().savedUnverified, false)
  assert.match(panel.snapshot().message.text, /verified at revision 4/i)
})

test('panel hides previous activity after a newer save is acknowledged without readback', async (t) => {
  const panel = await startPanelSave(t, {})
  const draftText = panel.editor().value
  assert.equal(panel.snapshot().overview.revision, 3, 'save response alone is not a verified revision')
  assert.equal(panel.editor().readOnly, true)
  panel.click('Timeline')
  assert.ok(panel.find('h2', 'Timeline unavailable'))
  assert.equal(panel.find('select'), undefined)
  panel.click('Settings')
  assert.equal(panel.editor().value, draftText)
  assert.equal(panel.button('Save policy').disabled, true)
})

test('a failed verification refresh cannot restore activity predating an acknowledged save', async (t) => {
  const panel = await startPanelSave(t, { readback: { ok: false, error: 'Readback still unavailable' } })
  panel.click('Refresh to verify')
  await flushRequests()
  panel.activity.resolve(overview())
  await flushRequests()
  assert.equal(panel.editor().readOnly, true)
  panel.click('Timeline')
  assert.ok(panel.find('h2', 'Timeline unavailable'))
})

test('panel exposes newer policy readback without resetting a mismatched draft', async (t) => {
  const newer = { ok: true, revision: 5, policy: policy({ max_parallel: 2 }) }
  const panel = await startPanelSave(t, { readback: newer })
  const draftText = panel.editor().value
  panel.click('Refresh to verify')
  await flushRequests()
  assert.equal(panel.snapshot().overview.revision, 5)
  assert.match(panel.snapshot().message.text, /could not be verified.*revision 5/i)
  assert.equal(panel.editor().value, draftText)
  assert.equal(panel.editor().readOnly, true)
  assert.equal(panel.button('Save policy').disabled, true)
  assert.equal(panel.button('Discard draft').disabled, false)

  panel.activity.resolve(overview({ revision: 4, policy: panel.requested }))
  await flushRequests()
  assert.equal(panel.snapshot().overview.revision, 5, 'an older matching overview must not verify the draft')
  assert.equal(panel.editor().value, draftText)
  assert.equal(panel.editor().readOnly, true)
})

test('panel shows newer activity data without clearing a policy readback mismatch', async (t) => {
  const readback = { ok: true, revision: 5, policy: policy({ max_parallel: 2 }) }
  const panel = await startPanelSave(t, { readback })
  const draftText = panel.editor().value
  panel.click('Refresh to verify')
  await flushRequests()
  panel.activity.resolve(overview({ revision: 6, policy: policy({ max_parallel: 3 }) }))
  await flushRequests()
  assert.equal(panel.snapshot().overview.revision, 6)
  assert.equal(panel.snapshot().overview.activityAvailable, true)
  assert.equal(panel.editor().value, draftText)
  assert.equal(panel.editor().readOnly, true)
  assert.equal(panel.button('Discard draft').disabled, false)
  assert.match(panel.snapshot().message.text, /could not be verified.*revision 5/i)
})

test('panel retains verification when optional activity fails', async (t) => {
  const panel = await startPanelSave(t, {})
  panel.click('Refresh to verify')
  await flushRequests()
  panel.activity.reject(new Error('Activity offline'))
  await flushRequests()
  assert.equal(panel.snapshot().overview.activityAvailable, false)
  assert.equal(panel.snapshot().overview.activityError, 'Activity offline')
  assert.equal(panel.snapshot().baseRevision, 4)
  assert.equal(panel.editor().readOnly, false)
  assert.match(panel.snapshot().message.text, /verified at revision 4/i)
})

test('panel refreshes activity independently after an ambiguous save, adopting a newer server revision', async (t) => {
  const panel = await startPanelSave(t, { ambiguous: true })
  assert.equal(panel.editor().readOnly, false)
  assert.equal(panel.snapshot().baseRevision, 4)
  const newer = policy({ max_parallel: 2 })
  panel.activity.resolve(overview({ revision: 5, policy: newer }))
  await flushRequests()
  assert.equal(panel.snapshot().overview.revision, 5)
  assert.equal(panel.snapshot().overview.activityAvailable, true)
  assert.deepEqual(JSON.parse(panel.editor().value), newer)
  assert.equal(panel.editor().readOnly, false)
  assert.match(panel.snapshot().message.text, /verified at revision 4/i)
})

test('panel does not substitute a successful overview for failed policy readback', async (t) => {
  const panel = await startPanelSave(t, { readback: { ok: false, error: 'Policy readback offline' } })
  panel.click('Refresh to verify')
  await flushRequests()
  assert.equal(panel.button('Refresh to verify').disabled, false)
  assert.match(panel.snapshot().message.text, /Policy readback offline/)
  panel.activity.resolve(overview({ revision: 4, policy: panel.requested }))
  await flushRequests()
  assert.equal(panel.snapshot().overview.activityAvailable, true)
  assert.equal(panel.editor().readOnly, true)
  assert.equal(panel.button('Discard draft').disabled, true)
  assert.match(panel.snapshot().message.text, /Policy readback offline/)
})

test('panel keeps an unfinished numeric edit when newer activity arrives', async (t) => {
  const panel = await startPanelSave(t, { immediateReadback: true })
  panel.parallelInput().onChange({ target: { value: '' } })
  assert.equal(panel.parallelInput().value, '')
  panel.activity.resolve(overview({ revision: 5, policy: policy({ max_parallel: 2 }) }))
  await flushRequests()
  assert.equal(panel.snapshot().overview.revision, 5)
  assert.equal(panel.parallelInput().value, '', 'background activity must not replace the in-progress input')
  assert.equal(panel.snapshot().baseRevision, 4)
})

test('panel refresh preserves a numeric edit started before the response', async (t) => {
  const response = Promise.withResolvers()
  const unread = Promise.withResolvers()
  let calls = 0
  const panel = mountPanel({ rest: async (path) => {
    if (path === '/policy') return unread.promise
    assert.equal(path, '/overview')
    return ++calls === 1 ? overview() : response.promise
  } })
  t.after(panel.unmount)
  await flushRequests()
  panel.click('Refresh')
  panel.parallelInput().onChange({ target: { value: '' } })
  assert.equal(panel.parallelInput().value, '')
  response.resolve(overview({ revision: 4, policy: policy({ max_parallel: 2 }) }))
  await flushRequests()
  assert.equal(panel.snapshot().overview.revision, 4)
  assert.equal(panel.parallelInput().value, '')
  assert.equal(panel.snapshot().baseRevision, 3)
  assert.equal(panel.button('Discard draft').disabled, false)
  panel.click('Discard draft & load latest')
  assert.equal(panel.parallelInput().value, '2')
  assert.equal(panel.snapshot().baseRevision, 4)
  assert.equal(panel.button('Discard draft & load latest'), undefined)
})

test('panel keeps a directly verified save when its optional activity is stale', async (t) => {
  const panel = await startPanelSave(t, { immediateReadback: true })
  assert.equal(panel.snapshot().baseRevision, 4)
  panel.activity.resolve(overview())
  await flushRequests()
  assert.equal(panel.snapshot().baseRevision, 4)
  assert.equal(panel.snapshot().overview.revision, 4)
  assert.match(panel.snapshot().message.text, /verified at revision 4/i)
})

test('settingsStatus surfaces invalid numbers, unverified saves, and stale locks', () => {
  let state = loaded()
  assert.equal(mod.settingsStatus(state), 'Matches server')
  state = setDraftEnabled(state, true)
  assert.equal(mod.settingsStatus(state), 'Unsaved changes')
  const badNumber = mod.reducer(loaded(), action(A_TYPE.number, { key: 'max_parallel', text: '99' }))
  assert.equal(mod.settingsStatus(badNumber), 'Fix invalid numbers')
  const badJson = mod.reducer(loaded(), action(A_TYPE.json, { text: '{' }))
  assert.equal(mod.settingsStatus(badJson), 'Fix JSON errors')
  const saving = mod.reducer(state, action(A_TYPE.saveStart))
  assert.equal(mod.settingsStatus(saving), 'Saving…')
  const stale = mod.reducer(state, action(A_TYPE.loadOk, {
    overview: mod.normalizeOverview(overview({ revision: 4 })).overview,
  }))
  assert.equal(mod.settingsStatus(stale), 'Saving locked (stale)')
})

test('shared contract cases agree between desktop validation and the Python engine', () => {
  const fixture = JSON.parse(readFileSync(path.resolve(HERE, 'contract_cases.json'), 'utf8'))
  assert.ok(fixture.policy_cases.length >= 50)
  for (const item of fixture.policy_cases) {
    const problem = mod.policyProblem(item.policy)
    assert.equal(problem === null, item.valid, `${item.name}: ${problem}`)
  }
})

test('provider guard policies keep the switches independent and reject runtime status', () => {
  const legacy = policy()
  assert.equal(Object.hasOwn(mod.coercePolicy(legacy), 'provider_guard'), false)
  for (const [check_availability, limit_enabled] of [[false, false], [true, false], [false, true], [true, true]]) {
    const guard = { provider: 'custom:renamed-engine', check_availability, limit_enabled }
    assert.deepEqual(mod.coercePolicy({ ...legacy, provider_guard: guard }).provider_guard, { ...guard, limit: 1 })
    assert.deepEqual(mod.coercePolicy({ ...legacy, provider_guard: { ...guard, limit: 3 } }).provider_guard, { ...guard, limit: 3 })
    for (const invalid of [{ provider: 'http://127.0.0.1:8080/v1' }, { check_availability: 1 },
      { limit_enabled: 'true' }, { limit: 0 }, { limit: true }, { limit: 1000001 }, { status: 'offline' }]) {
      assert.equal(mod.coercePolicy({ ...legacy, provider_guard: { ...guard, ...invalid } }), null)
    }
  }
})

test('savePolicy verifies the requested policy against both response and readback', async () => {
  const requested = { ...policy(), enabled: true }
  let calls = 0
  const invalid = await mod.savePolicy({ rest: async () => { calls += 1; return {} } }, 3, { enabled: true })
  assert.equal(invalid.ok, false)
  assert.equal(calls, 0)
  const badRevision = await mod.savePolicy({ rest: async () => { calls += 1; return {} } }, -1, requested)
  assert.equal(badRevision.ok, false)
  assert.equal(calls, 0)

  const wrongEcho = { rest: async (pathName, opts) => {
    calls += 1
    if (pathName === '/policy' && opts?.method === 'PUT') return { ok: true, revision: 4, policy: policy() }
    assert.equal(pathName, '/policy')
    return { ok: true, revision: 4, policy: requested }
  } }
  const echoed = await mod.savePolicy(wrongEcho, 3, requested)
  assert.equal(echoed.ok, false)
  assert.equal(echoed.saved, true)
  assert.equal(echoed.verified, false)
  assert.match(echoed.error, /save response did not match/)
  assert.deepEqual(echoed.policy, requested)

  const unrecognizable = await mod.savePolicy({
    rest: async () => ({ ok: true, revision: 4, policy: { bad: true } }),
  }, 3, requested)
  assert.equal(unrecognizable.ok, false)
  assert.equal(unrecognizable.saved, false)
  assert.equal(unrecognizable.verified, false)
  assert.equal(unrecognizable.ambiguous, true)
  assert.deepEqual(unrecognizable.policy, requested)
  assert.equal(unrecognizable.overview, undefined)

  const wrongRevision = await mod.savePolicy({
    rest: async () => ({ ok: true, revision: 7, policy: requested }),
  }, 3, requested)
  assert.equal(wrongRevision.ok, false)
  assert.equal(wrongRevision.ambiguous, true)
})

test('the Effort pill wraps to the first advertised level and saves that level', async (t) => {
  let revision = 3
  let committed = policy()
  committed.aliases.fast.reasoning_effort = 'high'
  const writes = []
  const panel = mountPanel({ rest: async (path, options) => {
    if (path === '/overview') return overview({ revision, policy: committed, model_catalog: [
      { provider: 'custom:local', model: 'qwen-fast', reasoning: true, reasoning_efforts: ['low', 'medium', 'high'] },
    ] })
    assert.equal(path, '/policy')
    if (options?.method === 'PUT') {
      writes.push(options.body.policy.aliases.fast.reasoning_effort)
      committed = options.body.policy
      revision += 1
    }
    return { ok: true, revision, policy: committed }
  } })
  t.after(panel.unmount)
  await flushRequests()
  panel.click('fast effort: high')
  assert.equal(panel.find('button', 'fast effort: default'), undefined)
  assert.ok(panel.button('fast effort: low'))
  assert.equal(panel.snapshot().aliasSavePending, true)
  panel.runAutosave()
  await flushRequests()
  assert.deepEqual(writes, ['low'])
  assert.equal(panel.snapshot().overview.policy.aliases.fast.reasoning_effort, 'low')
  assert.equal(panel.snapshot().baseRevision, 4)
})

test('Settings explains how to make a route usable when the enabled policy has only held or disabled aliases', async (t) => {
  const base = policy({ enabled: true })
  const committed = { ...base, aliases: Object.fromEntries(Object.entries(base.aliases)
    .map(([name, alias]) => [name, { ...alias, availability: 'manual' }])) }
  const panel = mountPanel({ rest: async (path) => path === '/overview' ? overview({ policy: committed })
    : { ok: true, revision: 3, policy: committed } })
  t.after(panel.unmount)
  await flushRequests()
  const warning = () => panel.find('span', 'No alias is enabled. In Model aliases, click Status to enable at least one alias before delegating.')
  assert.ok(warning())
  panel.click('fast status: disabled')
  assert.equal(warning(), undefined)
})

test('alias table adds aliases and edits ratings, descriptions, and controls in the draft', async (t) => {
  let revision = 3, committed = policy()
  const calls = []
  const panel = mountPanel({ rest: async (path, options) => {
    const method = options?.method ?? 'GET'
    calls.push(`${method} ${path}`)
    if (path === '/overview') return overview({ revision, policy: committed })
    assert.equal(path, '/policy')
    if (method === 'PUT') {
      committed = options.body.policy
      revision += 1
      return { ok: true, revision, policy: committed }
    }
    return { ok: true, revision, policy: committed }
  } })
  t.after(panel.unmount)
  await flushRequests()
  const state = panel.snapshot()
  const aliases = () => panel.snapshot().draft.aliases
  assert.equal(panel.find('div', 'Model aliases').style.overflow, 'visible', 'alias region must never scroll')
  assert.equal(panel.find('table', 'Editable model aliases').style?.overflowX, undefined)
  assert.equal(panel.find('table', 'Editable model aliases').style.maxWidth, '100%')
  assert.equal(panel.find('button', 'New alias status: disabled').disabled, true)
  assert.equal(panel.find('button', 'New alias effort: —').disabled, true)

  assert.equal(panel.find('th', 'IQ').style.overflowWrap, 'normal')
  assert.equal(panel.find('th', 'IQ').style.whiteSpace, 'nowrap')
  assert.deepEqual(['Alias', 'Provider', 'Model', 'Context', 'IQ', 'Speed', 'Vision', 'Effort', 'Parallel', 'Status', 'Actions']
    .map((name) => Boolean(panel.find('th', name))), [true, true, true, true, true, true, true, true, true, true, true])
  assert.equal(Object.keys(state.draft.roles).length, 2, 'table edits keep legacy role data intact')

  panel.find('input', 'New alias ID').onChange({ target: { value: 'primary' } })
  assert.equal(panel.find('input', 'New alias provider').maxLength, 192)
  assert.equal(panel.find('input', 'fast model').maxLength, 192)
  panel.find('input', 'New alias provider').onChange({ target: { value: 'custom:local' } })
  panel.find('input', 'New alias model').onChange({ target: { value: 'fixture-model' } })
  panel.find('input', 'New alias IQ').onChange({ target: { value: '55' } })
  panel.find('input', 'New alias speed').onChange({ target: { value: '1000' } })
  panel.find('input', 'New alias vision').onChange({ target: { checked: true } })
  panel.click('Add alias')
  assert.match(panel.snapshot().aliasError, /Speed must be a whole number from 0 to 999/)
  assert.equal(aliases().primary, undefined)
  panel.find('input', 'New alias speed').onChange({ target: { value: '85' } })
  panel.click('Add alias')
  assert.equal(panel.snapshot().aliasError, '')
  assert.deepEqual(
    (({ provider, model, vision, intelligence, speed, description, enabled, availability, context_tokens, window_seconds }) =>
      ({ provider, model, vision, intelligence, speed, description, enabled, availability, context_tokens, window_seconds }))(aliases().primary),
    { provider: 'custom:local', model: 'fixture-model', vision: true, intelligence: 55, speed: 85,
      description: '', enabled: false, availability: 'configured', context_tokens: 32768, window_seconds: 86400 })
  assert.equal(panel.find('textarea', 'primary description').value, '')
  assert.equal(panel.find('span', 'IQ 55 · speed 85'), undefined, 'descriptions must not repeat the ratings')
  assert.equal(panel.find('button', 'fast effort: low').disabled, true, 'unknown metadata must preserve the saved value without offering a fallback ladder')
  assert.doesNotMatch(panel.find('input', 'primary IQ').title, /0[–-]100|\/100/)
  assert.doesNotMatch(panel.find('input', 'primary speed').title, /0[–-]100|\/100/)
  panel.click('Move primary up')
  assert.deepEqual(Object.keys(aliases()), ['fast', 'primary', 'smart'])
  panel.find('input', 'fast parallel').onChange({ target: { value: '7' } })
  panel.find('input', 'fast parallel').onBlur()
  assert.equal(aliases().fast.request_limit, 7)
  assert.equal(panel.find('button', 'Details for primary'), undefined)
  assert.equal(panel.find('input', 'Context tokens'), undefined)
  assert.equal(aliases().primary.context_tokens, 32768)
  assert.equal(aliases().primary.window_seconds, 86400)

  panel.find('textarea', 'primary description').onChange({ target: { value: '  Fast local edits.  ' } })
  panel.find('textarea', 'primary description').onBlur()
  assert.equal(aliases().primary.description, 'Fast local edits.')
  assert.equal(panel.find('textarea', 'primary description').value, 'Fast local edits.')

  panel.find('input', 'fast IQ').onChange({ target: { value: '33' } })
  panel.find('input', 'fast IQ').onBlur()
  assert.equal(aliases().fast.intelligence, 33)
  panel.find('input', 'fast speed').onChange({ target: { value: '1000' } })
  panel.find('input', 'fast speed').onBlur()
  assert.match(panel.snapshot().aliasError, /Speed must be a whole number from 0 to 999/)
  assert.equal(aliases().fast.speed, undefined)
  panel.find('input', 'fast speed').onChange({ target: { value: '88' } })
  panel.find('input', 'fast speed').onBlur()
  assert.equal(aliases().fast.speed, 88)
  assert.equal(panel.snapshot().aliasError, '')
  panel.find('input', 'fast IQ').onChange({ target: { value: '' } })
  panel.find('input', 'fast IQ').onBlur()
  assert.equal(aliases().fast.intelligence, undefined)
  assert.equal(panel.snapshot().aliasError, '')

  assert.equal(aliases().fast.reasoning_effort, 'low', 'unknown metadata must not rewrite an existing effort')
  panel.click('fast status: enabled')
  assert.equal(aliases().fast.enabled, false)
  assert.equal(aliases().fast.availability, 'configured')
  panel.click('fast status: disabled')
  assert.equal(aliases().fast.enabled, true)
  panel.find('input', 'fast vision').onChange({ target: { checked: true } })
  assert.equal(aliases().fast.vision, true)

  panel.find('input', 'fast provider').onChange({ target: { value: 'custom:local2' } })
  panel.find('input', 'fast model').onChange({ target: { value: 'qwen-other' } })
  assert.equal(panel.find('button', 'Set fast model'), undefined, 'model edits commit on blur without a table save button')
  panel.find('input', 'fast model').onBlur()
  assert.equal(aliases().fast.provider, 'custom:local2')
  assert.equal(aliases().fast.model, 'qwen-other')
  assert.equal(panel.find('button', 'Rename fast'), undefined, 'rename commits on blur without a table save button')
  panel.find('input', 'fast model').onChange({ target: { value: 'qwen-blur' } })
  panel.find('input', 'fast model').onBlur()
  assert.equal(aliases().fast.model, 'qwen-blur')
  panel.find('input', 'fast alias ID').onChange({ target: { value: 'quick' } })
  panel.find('input', 'fast alias ID').onBlur()
  assert.ok(aliases().quick)
  assert.equal(aliases().fast, undefined)

  const beforeSave = panel.snapshot().draft
  panel.runAutosave()
  await flushRequests()
  await flushRequests()
  assert.ok(calls.includes('PUT /policy'))
  assert.deepEqual(panel.snapshot().draft, beforeSave)
  assert.equal(panel.snapshot().dirty, false)
  assert.equal(committed.aliases.primary.description, 'Fast local edits.')
  assert.match(panel.snapshot().message.text, /verified at revision 4/i)
  panel.click('Remove primary')
  assert.equal(aliases().primary, undefined)
  assert.ok(panel.snapshot().dirty)
})

test('alias auto-save commits alias and role changes without committing other draft controls', () => {
  const committed = policy({ enabled: false, max_parallel: 4, max_brief_bytes: 12000 })
  const draft = policy({
    enabled: true, max_parallel: 2, max_brief_bytes: 9000,
    aliases: { fast: alias({ enabled: false, intelligence: 77, speed: 66 }), smart: alias({ model: 'qwen-smart', vision: true, availability: 'manual', reasoning_effort: null }) },
    roles: { scout: ['smart', 'fast'], coder: ['fast'] },
  })
  const merged = mod.aliasAutoPolicy(committed, draft)
  assert.deepEqual(merged.aliases, draft.aliases)
  assert.deepEqual(merged.roles, draft.roles)
  assert.equal(merged.enabled, false)
  assert.equal(merged.max_parallel, 4)
  assert.equal(merged.max_brief_bytes, 12000)
  const residual = mod.aliasResidualDraft(draft, merged)
  assert.deepEqual(residual.aliases, merged.aliases)
  assert.deepEqual(residual.roles, merged.roles)
  assert.equal(residual.enabled, true)
  assert.equal(residual.max_parallel, 2)
  assert.equal(residual.max_brief_bytes, 9000)
  let state = loaded()
  let edit = (type, payload) => { state = mod.reducer(state, action(type, payload)) }
  edit('alias/edit', { name: 'fast', field: 'enabled', value: false })
  assert.equal(state.aliasSavePending, true)
  assert.equal(state.aliasSaveSeq, 1)
  edit('alias/edit', { name: 'fast', field: 'speed', value: 88 })
  assert.equal(state.aliasSaveSeq, 2)
  const beforeInvalid = state.aliasSaveSeq
  edit('alias/edit', { name: 'fast', field: 'speed', value: 1000 })
  assert.equal(state.aliasSaveSeq, beforeInvalid)
  const sent = mod.aliasAutoPolicy(state.overview.policy, state.draft)
  const afterSave = mod.reducer(state, action('save/ok', {
    revision: 4, policy: sent, residualDraft: mod.aliasResidualDraft(state.draft, sent),
  }))
  assert.equal(afterSave.aliasSavePending, false)
  assert.equal(afterSave.baseRevision, 4)
  assert.equal(afterSave.draft.aliases.fast.speed, 88)
  assert.equal(afterSave.dirty, false)
  assert.equal(mod.canSave(afterSave), false)
})

test('context display uses at most three significant figures', () => {
  assert.equal(mod.contextDisplay(1024), '1.02K')
  assert.equal(mod.contextDisplay(32768), '32.8K')
  assert.equal(mod.contextDisplay(128000), '128K')
  assert.equal(mod.contextDisplay(131072), '131K')
  assert.equal(mod.contextDisplay(999499), '999K')
  assert.equal(mod.contextDisplay(999500), '1M')
  assert.equal(mod.contextDisplay(1048576), '1.05M')
  assert.equal(mod.contextDisplay(10000000), '10M')
  assert.equal(mod.contextDisplay(999), '—')
  assert.equal(mod.contextDisplay(null), '—')
})

test('catalog locks both vision values when the same-revision policy read arrives first', async (t) => {
  const committed = policy({ aliases: {
    smart: alias({ model: 'qwen-smart', vision: true, reasoning_effort: 'high' }),
    fast: alias({ model: 'qwen-fast', vision: false, reasoning_effort: 'low' }),
  } })
  const later = Promise.withResolvers()
  const calls = []
  const panel = mountPanel({ rest: async (path, opts) => {
    calls.push([path, opts?.method ?? 'GET'])
    return path === '/overview' ? later.promise : { ok: true, revision: 3, policy: committed }
  } })
  t.after(panel.unmount)
  await flushRequests()
  assert.equal(panel.find('input', 'fast vision').disabled, false)
  later.resolve(overview({ policy: committed, model_catalog: [
    { provider: 'custom:local', model: 'qwen-fast', context_tokens: 128000, vision: true },
    { provider: 'custom:local', model: 'qwen-smart', context_tokens: 32768, vision: false },
  ] }))
  await flushRequests()
  const vision = (name) => {
    const checkbox = panel.find('input', `${name} vision`)
    return [checkbox.checked, checkbox.disabled]
  }
  assert.deepEqual(vision('fast'), [true, true])
  assert.deepEqual(vision('smart'), [false, true])
  assert.deepEqual(Object.entries(panel.snapshot().overview.policy.aliases).map(([key, row]) => [key, row.vision, row.reasoning_effort]),
    [['smart', true, 'high'], ['fast', false, 'low']])
  assert.deepEqual(calls, [['/overview', 'GET'], ['/policy', 'GET']])
})

test('alias table follows the requested columns, widths, metadata locking and square actions', async (t) => {
  const catalog = [
    { provider: 'custom:local', model: 'qwen-fast', context_tokens: 128000, vision: true, reasoning: true,
      reasoning_efforts: ['none', 'low', 'high'] },
    { provider: 'custom:local', model: 'qwen-smart', context_tokens: 32768, vision: false, reasoning: false,
      reasoning_efforts: [] },
  ]
  const committed = policy()
  const panel = mountPanel({ rest: async (path) => path === '/overview'
    ? overview({ policy: committed, model_catalog: catalog }) : { ok: true, revision: 3, policy: committed } })
  t.after(panel.unmount)
  await flushRequests()
  assert.deepEqual(mod.ALIAS_COLUMNS, ['Alias', 'Provider', 'Model', 'Context', 'IQ', 'Speed', 'Parallel', 'Effort', 'Vision', 'Judge Only', 'Status', 'Actions'])
  const widths = mod.ALIAS_WIDTHS.map((value) => Number.parseFloat(value))
  assert.equal(widths.reduce((sum, value) => sum + Math.round(value * 100), 0), 10000)
  assert.equal(widths[2], 20.02, 'Model receives 30% more width than its former 15.4% share')
  assert.ok(Math.abs(widths[1] / 10.2 - 1.2) < 0.01, 'make Provider about 20% wider')
  assert.ok(widths[3] < 6.7 && widths[7] < 8.9 && widths[10] < 8.4, 'reclaim space from Context, Effort and Status')
  assert.equal(widths[4], widths[5], 'IQ and Speed have the same pitch')
  assert.equal(widths[5], widths[6], 'Speed and Parallel have the same pitch')
  assert.equal(panel.find('th', 'Judge Only').style.whiteSpace, 'nowrap')
  assert.ok(widths[2] > widths[1] && widths[1] > widths[0], 'Model must be wider than Provider, Provider wider than Alias')
  assert.equal(panel.find('td', 'fast context').style.padding, '3px 0', 'the read-only Context cell has no horizontal gutter')
  assert.equal(panel.find('td', 'fast context').children, '128K')
  assert.equal(panel.find('td', 'smart context').children, '32.8K')
  const fastVision = panel.find('input', 'fast vision')
  assert.equal(fastVision.checked, true)
  assert.equal(fastVision.disabled, true)
  const smartVision = panel.find('input', 'smart vision')
  assert.equal(smartVision.checked, false)
  assert.equal(smartVision.disabled, true)
  panel.click('fast effort: low')
  assert.equal(panel.find('button', 'fast effort: high').children, 'high')
  panel.click('fast effort: high')
  assert.equal(panel.find('button', 'fast effort: default'), undefined, 'do not insert an inherit option between advertised levels')
  assert.ok(panel.find('button', 'fast effort: none'))
  assert.equal(panel.find('button', 'fast effort: medium'), undefined)
  assert.equal(panel.find('button', 'smart effort: —').disabled, true)
  for (const [field, label] of [['intelligence', 'IQ'], ['speed', 'speed'], ['parallel', 'parallel']]) {
    const input = panel.find('input', `fast ${label}`)
    assert.equal(input.type, 'text')
    assert.equal(input.maxLength, 3)
    assert.equal(input.style.width, 'calc(100% - 2px)')
    assert.equal(input.style.maxWidth, '34px')
    assert.equal(input.style.minWidth, 0)
    assert.equal(input.style.textAlign, 'center')
  }
  for (const label of ['fast alias ID', 'fast provider', 'fast model', 'New alias ID', 'New alias provider', 'New alias model']) {
    const input = panel.find('input', label)
    assert.equal(input.style.width, '100%')
    assert.equal(String(input.style.flexShrink), '0')
    assert.equal(input.style.paddingInline, 'clamp(4px, 0.65vw, 8px)', 'keep text away from the input borders')
  }
  for (const label of ['Move fast up', 'Move fast down', 'Remove fast']) {
    const actionButton = panel.find('button', label)
    assert.equal(actionButton.style.width, 'min(20px, (100% - 4px) / 3)')
    assert.equal(actionButton.style.aspectRatio, '1')
    assert.equal(actionButton.style.padding, 0)
  }
  for (const [column, align] of Object.entries(mod.ALIAS_ALIGN)) {
    assert.equal(panel.find('th', column).style.textAlign, align)
  }
  const statusButton = panel.find('button', 'fast status: enabled')
  assert.equal(statusButton.children, 'enabled')
  assert.equal(statusButton.style.color, 'var(--success, #22c55e)')
  const headers = panel.find('th', 'Effort')
  assert.equal(headers.style.textAlign, 'center')
  assert.equal(statusButton.style.display, 'inline-flex')
  assert.equal(statusButton.style.width, 'auto')
  assert.equal(statusButton.style.backgroundColor, 'rgba(34, 197, 94, 0.16)', 'keep the enabled fill')
  assert.equal(panel.find('div', 'Model aliases').style.containerType, 'inline-size')
  assert.equal(statusButton.style.transform, undefined, 'Status stays centered in its own column after Parallel moves')
  assert.equal(panel.find('button', 'New alias status: disabled').style.transform, undefined)
  const effortButton = panel.find('button', 'fast effort: none')
  assert.equal(effortButton.style.backgroundColor, 'rgba(148, 163, 184, 0.08)', 'use the old disabled pill fill for Effort')
  assert.equal(effortButton.style.padding, '3px clamp(2px, 0.38vw, 5px)', 'Effort text has the same breathing room as Status')
  for (const style of ['padding', 'borderRadius', 'lineHeight', 'fontSize']) {
    assert.equal(statusButton.style[style], effortButton.style[style], `pill ${style} should match`)
  }
  panel.click('fast status: enabled')
  assert.equal(panel.find('button', 'fast status: disabled').children, 'disabled')
  assert.equal(panel.find('button', 'fast status: disabled').style.backgroundColor, 'transparent', 'use the old dark Effort fill for inactive Status')
  assert.equal(panel.find('button', 'fast status: disabled').style.color, 'var(--muted-foreground, #9ca3af)')
  panel.click('Move fast down')
  assert.deepEqual(Object.keys(panel.snapshot().draft.aliases), ['smart', 'fast'])
  panel.click('Move fast up')
  assert.deepEqual(Object.keys(panel.snapshot().draft.aliases), ['fast', 'smart'])
  panel.find('input', 'New alias provider').onChange({ target: { value: 'custom:local' } })
  panel.find('input', 'New alias model').onChange({ target: { value: 'qwen-smart' } })
  assert.equal(panel.find('td', 'New alias context').children, '32.8K')
  assert.equal(panel.find('input', 'New alias vision').checked, false)
  assert.equal(panel.find('input', 'New alias vision').disabled, true)
  panel.find('input', 'New alias model').onChange({ target: { value: 'qwen-fast' } })
  assert.equal(panel.find('button', 'New alias effort: low').children, 'low', 'prefer the first thinking level over none')
})

test('alias text fields keep one column width and expose a non-interactive full-value preview', async (t) => {
  const panel = mountPanel({ rest: async (path) => path === '/overview'
    ? overview() : { ok: true, revision: 3, policy: policy() } })
  t.after(panel.unmount)
  await flushRequests()
  const labels = [['fast alias ID', 'fast'], ['fast provider', 'custom:local'], ['fast model', 'qwen-fast']]
  for (const [label, value] of labels) {
    const input = panel.find('input', label)
    assert.equal(input.title, value)
    assert.equal(input.style.width, '100%')
    const preview = panel.find('span', `${label} full value`)
    assert.equal(preview.children, value)
    assert.equal(preview.style.pointerEvents, 'none')
    assert.equal(preview['aria-hidden'], true)
  }
  assert.equal(panel.find('input', 'New alias ID').title, undefined)
  panel.find('input', 'New alias ID').onChange({ target: { value: 'native-d31d026-fixture' } })
  assert.equal(panel.find('span', 'New alias ID full value').children, 'native-d31d026-fixture')
})

test('alias table saves a concrete advertised effort when changing to a model with fresh metadata', async (t) => {
  let revision = 3
  let committed = policy({ aliases: { fast: alias({ model: 'old-model' }) }, roles: { scout: ['fast'], coder: ['fast'] } })
  const catalog = []
  const metadataCalls = []
  const panel = mountPanel({ rest: async (path, options) => {
    const method = options?.method ?? 'GET'
    if (path === '/overview') return overview({ revision, policy: committed, model_catalog: catalog })
    if (path.startsWith('/model-catalog?')) {
      metadataCalls.push(path)
      const query = new URL(path, 'http://orchestra.invalid').searchParams
      assert.equal(query.get('provider'), 'custom:local')
      assert.equal(query.get('model'), 'qwen-new')
      const entry = { provider: 'custom:local', model: 'qwen-new', context_tokens: 64000, vision: false,
        reasoning: true, reasoning_efforts: ['high', 'max'] }
      catalog.push(entry)
      return { ok: true, ...entry }
    }
    assert.equal(path, '/policy')
    if (method === 'PUT') {
      committed = options.body.policy
      revision += 1
      return { ok: true, revision, policy: committed }
    }
    return { ok: true, revision, policy: committed }
  } })
  t.after(panel.unmount)
  await flushRequests()
  panel.find('input', 'fast model').onChange({ target: { value: 'qwen-new' } })
  panel.find('input', 'fast model').onBlur()
  await flushRequests()
  await flushRequests()
  assert.equal(metadataCalls.length, 1)
  assert.equal(panel.snapshot().draft.aliases.fast.context_tokens, 64000)
  assert.equal(panel.snapshot().draft.aliases.fast.vision, false)
  assert.equal(panel.find('button', 'fast effort: Auto'), undefined)
  panel.runAutosave()
  await flushRequests()
  await flushRequests()
  assert.equal(metadataCalls.length, 1, 'known metadata must be reused by the save preflight')
  assert.equal(panel.snapshot().baseRevision, 4)
  assert.match(panel.snapshot().message.text, /verified at revision 4/i)
  assert.equal(committed.aliases.fast.model, 'qwen-new')
  assert.equal(committed.aliases.fast.context_tokens, 64000)
  assert.equal(committed.aliases.fast.reasoning_effort, 'high')
  assert.ok(panel.find('button', 'fast effort: high'))
})

test('catalog refresh and an unrelated save preserve exact effort selections and alias order', async (t) => {
  const aliases = { smart: alias({ model: 'qwen-smart', reasoning_effort: 'high' }),
    fast: alias({ reasoning_effort: 'low' }), older: alias({ model: 'legacy', reasoning_effort: null }) }
  const expected = [['smart', 'high'], ['fast', 'low'], ['older', null]]
  let committed = policy({ aliases }), revision = 3, writes = 0
  const catalog = [
    { provider: 'custom:local', model: 'qwen-smart', reasoning: true, reasoning_efforts: ['low', 'high'] },
    { provider: 'custom:local', model: 'qwen-fast', reasoning: true, reasoning_efforts: ['medium', 'high'] },
    { provider: 'custom:local', model: 'legacy', reasoning: true, reasoning_efforts: ['low', 'high'] },
  ]
  const panel = mountPanel({ rest: async (path, options) => {
    if (path === '/overview') return overview({ revision, policy: committed, model_catalog: catalog })
    if (path === '/policy' && options?.method === 'PUT') {
      writes += 1
      committed = options.body.policy
      revision += 1
    }
    return { ok: true, revision, policy: committed }
  } })
  t.after(panel.unmount)
  await flushRequests()
  assert.equal(writes, 0)
  const efforts = (rows) => Object.entries(rows).map(([name, entry]) => [name, entry.reasoning_effort])
  assert.deepEqual(efforts(panel.snapshot().draft.aliases), expected)
  assert.ok(panel.find('button', 'older effort: Set'))
  assert.match(panel.button('fast effort: low').title, /not advertised/i)
  panel.find('input', 'smart IQ').onChange({ target: { value: '77' } })
  panel.find('input', 'smart IQ').onBlur()
  panel.runAutosave()
  await flushRequests()
  assert.equal(writes, 1)
  assert.deepEqual(efforts(committed.aliases), expected)
})

test('alias table moves, renames, and removes aliases while pruning legacy roles', () => {
  let state = loaded({ policy: policy({ roles: { scout: ['fast', 'smart'], coder: ['fast'] } }) })
  const edit = (type, payload) => { state = mod.reducer(state, action(type, payload)) }
  edit('alias/add', { name: 'reserve', alias: alias({ model: 'qwen-reserve', intelligence: 60, speed: 70, description: 'Backup.' }) })
  assert.deepEqual(Object.keys(state.draft.aliases), ['fast', 'smart', 'reserve'])
  edit('alias/move', { name: 'reserve', delta: -1 })
  assert.deepEqual(Object.keys(state.draft.aliases), ['fast', 'reserve', 'smart'])
  edit('alias/rename', { name: 'fast', to: 'smart' })
  assert.ok(Object.hasOwn(state.draft.aliases, 'fast'), 'duplicate rename must not change the draft')
  edit('alias/rename', { name: 'fast', to: 'quick' })
  assert.deepEqual(Object.keys(state.draft.aliases), ['quick', 'reserve', 'smart'])
  assert.deepEqual(state.draft.roles, { scout: ['quick', 'smart'], coder: ['quick'] })
  edit('alias/remove', { name: 'quick' })
  assert.deepEqual(Object.keys(state.draft.aliases), ['reserve', 'smart'])
  assert.deepEqual(state.draft.roles, { scout: ['smart'] })
  edit('alias/remove', { name: 'missing' })
  assert.deepEqual(Object.keys(state.draft.aliases), ['reserve', 'smart'])
  assert.deepEqual(JSON.parse(state.text), state.draft)
  assert.deepEqual(state.overview.policy.roles, { scout: ['fast', 'smart'], coder: ['fast'] })
})

test('renaming an alias retains saved judge bindings without saving draft judge changes', () => {
  const review = { mode: 'on_demand', primary_alias: 'fast', fallback_alias: 'smart', required_workflows: [] }
  let state = loaded({ policy: policy({ review }) })
  state = mod.reducer(state, action('draft/review', { field: 'primary_alias', value: null }))
  state = mod.reducer(state, action('draft/review', { field: 'mode', value: 'off' }))
  state = mod.reducer(state, action('alias/rename', { name: 'fast', to: 'quick' }))
  state = mod.reducer(state, action('alias/rename', { name: 'quick', to: 'beam' }))
  state = mod.reducer(state, action('alias/rename', { name: 'smart', to: 'alpha' }))
  const saved = mod.aliasAutoPolicy(state.overview.policy, state.draft, state.aliasReview)
  assert.deepEqual(saved.review, { ...review, primary_alias: 'beam', fallback_alias: 'alpha' })
  assert.equal(saved.aliases.beam.model, 'qwen-fast')
  assert.equal(saved.aliases.alpha.model, 'qwen-smart')
  assert.deepEqual(mod.aliasResidualDraft(state.draft, saved).review,
    { ...review, mode: 'off', primary_alias: null, fallback_alias: 'alpha' })
})

test('alias deletion waits for a saved judge selection to be changed explicitly', () => {
  const review = { mode: 'on_demand', primary_alias: 'fast', fallback_alias: null, required_workflows: [] }
  const state = loaded({ policy: policy({ review }) })
  const draft = mod.reducer(state, action('draft/review', { field: 'primary_alias', value: null }))
  const refused = mod.reducer(draft, action('alias/remove', { name: 'fast' }))
  assert.deepEqual(refused.draft, draft.draft)
  assert.equal(refused.aliasSavePending, false)
  assert.match(refused.aliasError, /Change the Workflow Judge selection.*wait for it to save/)
  const saved = loaded({ policy: draft.draft })
  const removed = mod.reducer(saved, action('alias/remove', { name: 'fast' }))
  assert.equal(removed.draft.aliases.fast, undefined)
  assert.equal(removed.aliasSavePending, true)
})

test('alias table rename keeps pending drafts and details; removal clears stale details', () => {
  let state = loaded({ policy: policy({ aliases: { fast: alias(), smart: alias({ model: 'qwen-smart' }) },
    roles: { scout: ['fast', 'smart'] } }) })
  const edit = (type, payload) => { state = mod.reducer(state, action(type, payload)) }
  edit('alias-draft/set', { name: 'fast', field: 'description', value: 'Pending description.' })
  edit('alias-draft/set', { name: 'fast', field: 'provider', value: 'custom:new' })
  edit('alias-editor/details', { name: 'fast' })
  assert.equal(state.aliasDetails, 'fast')
  edit('alias/rename', { name: 'fast', to: 'quick' })
  assert.equal(state.aliasDetails, 'quick')
  assert.deepEqual(Object.keys(state.aliasDrafts).sort(), ['quick:description', 'quick:provider'])
  assert.equal(state.aliasDrafts['quick:description'], 'Pending description.')
  assert.equal(state.aliasDrafts['quick:provider'], 'custom:new')
  edit('alias/remove', { name: 'quick' })
  assert.equal(state.aliasDetails, null)
  assert.deepEqual(state.aliasDrafts, {})
})

test('alias table surfaces duplicate model identities and accepts well-formed descriptions only', () => {
  let state = loaded()
  const edit = (type, payload) => { state = mod.reducer(state, action(type, payload)) }
  edit('alias/set-model', { name: 'fast', provider: 'custom:local', model: 'qwen-smart' })
  assert.match(state.aliasError, /Two aliases cannot name the same provider and model/)
  assert.equal(state.draft.aliases.fast.model, 'qwen-fast')
  edit('alias/add', { name: 'duplicate', alias: alias({ model: 'qwen-fast' }) })
  assert.match(state.aliasError, /Two aliases cannot name the same provider and model/)
  assert.equal(state.draft.aliases.duplicate, undefined)
  const badDescription = alias({ description: 'bad\ud800' })
  assert.match(mod.policyProblem(policy({ aliases: { fast: badDescription }, roles: {} })), /description/)
  assert.equal(mod.policyProblem(policy({ aliases: { fast: alias({ description: 'held text' }),
    smart: alias({ model: 'qwen-smart' }) }, roles: {} })), null)
})

test('alias table preserves pending row and add drafts across load and save, and hides legacy availability changes', () => {
  let state = loaded()
  const edit = (type, payload) => { state = mod.reducer(state, action(type, payload)) }
  edit('alias-draft/set', { name: 'fast', field: 'provider', value: 'custom:new' })
  edit('alias-draft/add', { field: 'name', value: 'pending' })
  const next = mod.normalizeOverview(overview({ revision: 4, policy: policy({ max_parallel: 3 }) }))
  state = mod.reducer(state, action('load/ok', { overview: next.overview }))
  assert.equal(state.aliasDrafts['fast:provider'], 'custom:new')
  assert.equal(state.aliasAdd.name, 'pending')
  state = mod.reducer(state, action('draft/number', { key: 'max_parallel', text: '2' }))
  const saved = mod.normalizeOverview(overview({ revision: 4, policy: policy({ max_parallel: 2 }) }))
  state = mod.reducer(state, action('save/ok', { overview: saved.overview }))
  assert.equal(state.aliasDrafts['fast:provider'], 'custom:new')
  assert.equal(state.aliasAdd.name, 'pending')
  const summary = mod.policyChangeSummary(policy(), policy({ aliases: {
    fast: alias({ availability: 'manual', request_limit: 3 }), smart: alias({ model: 'qwen-smart' }) }, roles: {} }))
  assert.ok(summary.aliases.some((line) => line.includes('Admission limit: 5 → 3')), summary.aliases.join('\n'))
  assert.doesNotMatch(summary.aliases.join('\n'), /Availability|held/)
})

test('Desktop alias policy validation accepts whole-number IQ and speed values from 0 to 999', () => {
  const check = (aliasChange) => mod.policyProblem(policy({ aliases: { fast: alias(aliasChange) }, roles: {} }))
  assert.equal(check({ description: 'Good.', intelligence: 0, speed: 999 }), null)
  assert.equal(check({ intelligence: 150, speed: 250 }), null)
  assert.match(check({ description: ' padded ' }), /description/)
  assert.match(check({ description: 'x'.repeat(401) }), /description/)
  assert.match(check({ intelligence: 1000 }), /0 to 999/)
  assert.match(check({ speed: true }), /0 to 999/)
  let state = loaded()
  const before = state.draft
  state = mod.reducer(state, action('alias/add', { name: 'bad', alias: alias({ model: 'bad-model', speed: 1000 }) }))
  assert.deepEqual(state.draft, before)
  assert.equal(mod.canSave(state), false)
})

test('alias reorder alone marks dirty, auto-saves, and survives server response and refresh', async (t) => {
  let revision = 3
  let committed = policy()
  const writes = []
  const panel = mountPanel({ rest: async (path, options) => {
    if (path === '/overview') return overview({ revision, policy: committed })
    if (path === '/provider-health') return { supported: true, revision, provider: null, status: 'unknown' }
    assert.equal(path, '/policy')
    if (options?.method === 'PUT') {
      assert.equal(options.body.revision, revision)
      writes.push(options.body.policy)
      committed = options.body.policy
      revision += 1
      return { ok: true, revision, policy: committed }
    }
    return { ok: true, revision, policy: committed }
  } }, { runAliasAutosave: true })
  t.after(panel.unmount)
  await flushRequests()
  panel.snapshot()
  await flushRequests()
  assert.equal(writes.length, 0)
  panel.click('Move fast down')
  let state = panel.snapshot()
  assert.deepEqual(Object.keys(state.draft.aliases), ['smart', 'fast'])
  assert.equal(state.dirty, true)
  assert.equal(state.aliasSavePending, true)
  assert.ok(state.aliasSaveSeq > 0)
  assert.equal(mod.canSave(state, true), true)
  await flushRequests()
  await flushRequests()
  assert.equal(writes.length, 1)
  assert.deepEqual(Object.keys(writes[0].aliases), ['smart', 'fast'])
  state = panel.snapshot()
  assert.equal(state.dirty, false)
  assert.equal(state.aliasSavePending, false)
  assert.equal(state.baseRevision, 4)
  assert.equal(state.overview.revision, 4)
  assert.deepEqual(Object.keys(state.overview.policy.aliases), ['smart', 'fast'])
  assert.match(state.message.text, /verified at revision 4/i)
  const refreshed = mod.normalizeOverview(overview({ revision: 4, policy: committed })).overview
  state = mod.reducer(state, action(A_TYPE.loadOk, { overview: refreshed }))
  assert.deepEqual(Object.keys(state.draft.aliases), ['smart', 'fast'])
  assert.equal(state.dirty, false)
})

test('alias order is significant only for aliases at dirty and save acknowledgement boundaries', async () => {
  const reordered = policy({ aliases: {
    smart: alias({ model: 'qwen-smart', vision: true, availability: 'manual', reasoning_effort: null }),
    fast: alias(),
  } })
  let state = loaded()
  const reorderedFields = { ...policy(), aliases: {
    fast: { window_seconds: 3600, request_limit: 5, availability: 'configured', provider: 'custom:local',
      model: 'qwen-fast', vision: false, context_tokens: 32768, reasoning_effort: 'low', enabled: true },
    smart: { reasoning_effort: null, availability: 'manual', vision: true, model: 'qwen-smart',
      context_tokens: 32768, provider: 'custom:local', window_seconds: 3600, request_limit: 5,
      enabled: true },
  } }
  state = mod.reducer(state, action(A_TYPE.json, { text: JSON.stringify(reorderedFields) }))
  assert.equal(state.dirty, false, 'non-alias object key order is not significant')
  state = mod.reducer(state, action(A_TYPE.json, { text: JSON.stringify(reordered) }))
  assert.equal(state.dirty, true)
  assert.equal(mod.canSave(state), true)

  const staleOrder = policy()
  const wrongEcho = { rest: async (path, opts) => path === '/policy' && opts?.method === 'PUT'
    ? { ok: true, revision: 4, policy: staleOrder }
    : { ok: true, revision: 4, policy: reordered } }
  const echoed = await mod.savePolicy(wrongEcho, 3, reordered)
  assert.equal(echoed.ok, false)
  assert.equal(echoed.saved, true)
  assert.equal(echoed.verified, false)
  assert.match(echoed.error, /save response did not match/)

  const staleReadback = { rest: async (path, opts) => path === '/policy' && opts?.method === 'PUT'
    ? { ok: true, revision: 4, policy: reordered }
    : { ok: true, revision: 4, policy: staleOrder } }
  const readback = await mod.savePolicy(staleReadback, 3, reordered)
  assert.equal(readback.ok, false)
  assert.match(readback.error, /different state/)

  const matching = { rest: async (path, opts) => path === '/policy' && opts?.method === 'PUT'
    ? { ok: true, revision: 4, policy: reordered }
    : { ok: true, revision: 4, policy: reordered } }
  const saved = await mod.savePolicy(matching, 3, reordered)
  assert.equal(saved.ok, true)
  assert.equal(saved.verified, true)
  assert.deepEqual(Object.keys(saved.policy.aliases), ['smart', 'fast'])
})

test('unverified save reconciliation treats alias order as part of the saved policy', () => {
  const reordered = policy({ aliases: {
    smart: alias({ model: 'qwen-smart', vision: true, availability: 'manual', reasoning_effort: null }),
    fast: alias(),
  } })
  let state = loaded()
  state = mod.reducer(state, action(A_TYPE.json, { text: JSON.stringify(reordered) }))
  state = mod.reducer(state, action(A_TYPE.saveStart))
  state = mod.reducer(state, action(A_TYPE.saveAmbiguous, { policy: reordered, error: 'Save outcome is unknown.' }))
  const staleOrder = mod.normalizeOverview(overview({ revision: 4, policy: policy() })).overview
  const notVerified = mod.reducer(state, action(A_TYPE.loadOk, { overview: staleOrder }))
  assert.equal(notVerified.savedUnverified, true)
  const matching = mod.normalizeOverview(overview({ revision: 4, policy: reordered })).overview
  const verified = mod.reducer(state, action(A_TYPE.loadOk, { overview: matching }))
  assert.equal(verified.savedUnverified, false)
  assert.equal(verified.dirty, false)
  assert.deepEqual(Object.keys(verified.draft.aliases), ['smart', 'fast'])
})

test('inactive provider guards accept server-valid providers while active guards keep canonical identity validation', () => {
  for (const provider of ['openrouter', 'custom:Local', 'custom:local', 'auto']) {
    const inactive = policy({ provider_guard: { provider, check_availability: false, limit_enabled: false, limit: 1 } })
    assert.equal(mod.policyProblem(inactive), null, provider)
    assert.equal(mod.coercePolicy(inactive)?.provider_guard?.provider, provider)
    const state = setDraftEnabled(loaded({ policy: inactive }), true)
    assert.equal(state.dirty, true, provider)
    assert.equal(mod.canSave(state), true, `${provider} inactive guard should not block save`)
  }
  assert.ok(mod.policyProblem(policy({ provider_guard: { provider: 'https://local.test', check_availability: false } })))
  const active = loaded({ policy: policy({ provider_guard: { provider: 'openrouter', check_availability: true, limit_enabled: false, limit: 1 } }) })
  const blocked = setDraftEnabled(active, true)
  assert.equal(blocked.dirty, true)
  assert.equal(mod.canSave(blocked), false)
  const canonical = loaded({ policy: policy({ provider_guard: { provider: 'custom:local', check_availability: true, limit_enabled: false, limit: 1 } }) })
  assert.equal(mod.canSave(setDraftEnabled(canonical, true)), true)
})

test('an inactive stored provider guard does not silently block an unrelated save on an unsupported host', async (t) => {
  let revision = 3
  let committed = policy({ provider_guard: { provider: 'openrouter', check_availability: false, limit_enabled: false, limit: 1 } })
  const writes = []
  const panel = mountPanel({ rest: async (path, options) => {
    if (path === '/overview') return overview({ revision, policy: committed })
    if (path === '/provider-health') return { supported: false, revision, provider: null, status: 'unknown' }
    assert.equal(path, '/policy')
    if (options?.method === 'PUT') {
      writes.push(options.body.policy)
      committed = options.body.policy
      revision += 1
      return { ok: true, revision, policy: committed }
    }
    return { ok: true, revision, policy: committed }
  } }, { runProviderHealth: true })
  t.after(panel.unmount)
  await flushRequests()
  panel.snapshot()
  await flushRequests()
  panel.briefInput().onChange({ target: { value: '14000' } })
  const state = panel.snapshot()
  assert.equal(state.dirty, true)
  assert.equal(mod.canSave(state), true)
  assert.equal(panel.button('Save policy').disabled, true)
  panel.briefInput().onBlur()
  panel.runAutosave()
  await flushRequests()
  await flushRequests()
  assert.equal(writes.length, 1)
  assert.deepEqual(writes[0].provider_guard, { provider: 'openrouter', check_availability: false, limit_enabled: false, limit: 1 })
  assert.equal(writes[0].max_brief_bytes, 14000)
})

test('provider guard change summaries normalize without provider values', () => {
  const events = [{ id: 12, at: 1766200000, kind: 'policy_saved', detail: { revision: 4, changes: {
    provider_guard: { provider_changed: true, check_availability: [false, true], limit_enabled: [false, true], limit: [1, 2] },
  } } }]
  const normalized = mod.normalizeOverview(overview({ events }))
  assert.equal(normalized.ok, true)
  assert.deepEqual(normalized.overview.events[0].policyChanges, [
    'Hermes provider: changed',
    'Check availability: off → on',
    'Limit distinct models: off → on',
    'Provider model limit: 1 → 2',
  ])
  const malformed = mod.normalizeOverview(overview({ events: [{ id: 13, at: 1766200000, kind: 'policy_saved', detail: { revision: 5, changes: {
    provider_guard: { provider_changed: 'yes', check_availability: [1, 2], limit_enabled: [true, true], limit: [0, 1.5], provider: 'secret-provider' },
  } } }] }))
  assert.equal(malformed.ok, true)
  assert.equal(malformed.overview.events[0].policyChanges, undefined)
})
test('Settings loads and saves Projects directory through GET and PUT plus readback', async (t) => {
  const root = 'C:\\Users\\orchestra-synthetic-user\\hermes workspace\\projects'
  const next = 'D:\\Orchestra Projects'
  let stored = root
  const calls = []
  const writes = []
  const panel = mountPanel({ rest: async (url, options) => {
    calls.push([url, options?.method ?? 'GET'])
    if (url === '/overview') return overview()
    if (url === '/policy') return { ok: true, revision: 3, policy: policy() }
    if (url === '/projects') {
      if (options?.method === 'PUT') {
        writes.push(options.body)
        stored = options.body.projects_directory
        return { ok: true, projects_directory: stored }
      }
      return { ok: true, projects_directory: stored }
    }
    if (url === '/provider-health') return { supported: true, revision: 3, provider: null, status: 'unknown' }
    throw new Error(`unexpected ${url}`)
  } }, { runProjects: true })
  t.after(panel.unmount)
  await flushRequests()
  panel.snapshot()
  await flushRequests()
  assert.deepEqual(calls.filter(([url]) => url === '/projects'), [['/projects', 'GET']])
  assert.deepEqual(writes, [], 'reading and rendering must not write')
  assert.equal(panel.find('input', 'Projects directory').value, root)
  panel.find('input', 'Projects directory').onChange({ target: { value: next } })
  panel.snapshot()
  panel.click('Save projects directory')
  await flushRequests()
  await flushRequests()
  panel.snapshot()
  assert.deepEqual(writes, [{ projects_directory: next }])
  assert.deepEqual(calls.filter(([url]) => url === '/projects'), [
    ['/projects', 'GET'], ['/projects', 'PUT'], ['/projects', 'GET'],
  ])
  assert.equal(panel.find('input', 'Projects directory').value, next)
  assert.ok(panel.find('p', 'Saved and verified.'))
})

test('projects directory reads GET /projects and confirms PUT with a GET readback', async () => {
  const root = 'C:\\Users\\orchestra-synthetic-user\\hermes workspace\\projects'
  const next = 'D:\\Orchestra Projects'
  assert.deepEqual(mod.normalizeProjectsReadback({ ok: true, projects_directory: root }), { ok: true, projects_directory: root })
  assert.deepEqual(mod.normalizeProjectsReadback({ ok: true, projects_directory: `${root}\\ ` }), { ok: true, projects_directory: `${root}\\ ` })
  for (const bad of [null, {}, { ok: true }, { ok: true, projects_directory: 7 }, { ok: true, projects_directory: '   ' },
    { ok: true, projects_directory: 'x'.repeat(4097) }]) {
    const normalized = mod.normalizeProjectsReadback(bad)
    assert.equal(normalized.ok, false, JSON.stringify(bad)?.slice(0, 80))
    assert.ok(normalized.error)
  }
  assert.match(mod.normalizeProjectsReadback({ ok: false, error: 'Unusable root.' }).error, /Unusable root\./)

  const calls = []
  let stored = root
  const ctx = { rest: async (url, options) => {
    calls.push(options === undefined ? [url] : [url, options])
    if (options?.method === 'PUT') {
      assert.deepEqual(options.body, { projects_directory: next })
      stored = options.body.projects_directory
      return { ok: true, projects_directory: stored }
    }
    return { ok: true, projects_directory: stored }
  } }
  assert.deepEqual(await mod.readProjects(ctx), { ok: true, projects_directory: root })
  assert.deepEqual(calls, [['/projects']])
  const saved = await mod.saveProjects(ctx, next)
  assert.deepEqual(saved, { ok: true, saved: true, directory: next })
  assert.deepEqual(calls.slice(1), [
    ['/projects', { method: 'PUT', body: { projects_directory: next } }],
    ['/projects'],
  ])
})

test('projects directory reports refused writes and unconfirmed readbacks without falling back', async () => {
  const root = 'C:\\Users\\orchestra-synthetic-user\\hermes workspace\\projects'
  const emptyCalls = []
  const empty = await mod.saveProjects({ rest: async (...args) => { emptyCalls.push(args); return {} } }, '   ')
  assert.equal(empty.ok, false)
  assert.ok(empty.error)
  assert.deepEqual(emptyCalls, [])

  const failedCalls = []
  const refused = await mod.saveProjects({ rest: async (url, options) => {
    failedCalls.push([url, options])
    throw new Error('400: {"detail":"Projects directory must be an absolute host path."}')
  } }, 'relative/path')
  assert.equal(refused.ok, false)
  assert.equal(refused.saved, false)
  assert.match(refused.error, /absolute host path/)
  assert.equal(failedCalls.length, 1, 'a refused write must not be read back as success')

  const rejectedCalls = []
  const rejected = await mod.saveProjects({ rest: async (url, options) => {
    rejectedCalls.push([url, options])
    return { ok: false, error: 'The directory is not writable.' }
  } }, root)
  assert.equal(rejected.ok, false)
  assert.equal(rejected.saved, false)
  assert.match(rejected.error, /not writable/)
  assert.equal(rejectedCalls.length, 1)

  let reads = 0
  const mismatched = await mod.saveProjects({ rest: async (url, options) => {
    if (options?.method === 'PUT') return { ok: true, projects_directory: root }
    reads += 1
    return { ok: true, projects_directory: 'D:\\Other Root' }
  } }, root)
  assert.equal(mismatched.ok, false)
  assert.equal(mismatched.saved, true)
  assert.match(mismatched.error, /readback/i)
  assert.equal(reads, 1)

  const unreadable = await mod.saveProjects({ rest: async (url, options) => {
    if (options?.method === 'PUT') return { ok: true, projects_directory: root }
    throw new Error('offline')
  } }, root)
  assert.equal(unreadable.ok, false)
  assert.equal(unreadable.saved, true)
  assert.match(unreadable.error, /readback/i)
  assert.match(unreadable.error, /offline/)
})

test('projects directory state prefills from the server and never fabricates a default', () => {
  const root = 'C:\\Users\\orchestra-synthetic-user\\hermes workspace\\projects'
  const next = 'D:\\Orchestra Projects'
  let state = mod.initialState()
  assert.deepEqual(state.projects, { directory: '', text: '', loaded: false, loading: false, saving: false, error: '', saved: false })
  state = mod.reducer(state, { type: 'projects/load-start' })
  assert.equal(state.projects.loading, true)
  state = mod.reducer(state, { type: 'projects/load-ok', directory: root })
  assert.equal(state.projects.directory, root)
  assert.equal(state.projects.text, root)
  assert.equal(state.projects.loaded, true)
  assert.equal(state.projects.loading, false)
  state = mod.reducer(state, { type: 'projects/edit', value: next })
  assert.equal(state.projects.text, next)
  assert.equal(state.projects.directory, root)
  state = mod.reducer(state, { type: 'projects/save-start' })
  assert.equal(state.projects.saving, true)
  assert.equal(mod.reducer(state, { type: 'projects/edit', value: 'ignored while saving' }).projects.text, next)
  state = mod.reducer(state, { type: 'projects/save-fail', error: 'Invalid root.' })
  assert.equal(state.projects.saving, false)
  assert.equal(state.projects.error, 'Invalid root.')
  assert.equal(state.projects.directory, root)
  assert.equal(state.projects.text, next)
  state = mod.reducer(state, { type: 'projects/save-ok', directory: next })
  assert.equal(state.projects.directory, next)
  assert.equal(state.projects.text, next)
  assert.equal(state.projects.saved, true)
  assert.equal(state.projects.error, '')
  assert.equal(mod.reducer(state, { type: 'projects/edit', value: root }).projects.saved, false)
  const failed = mod.reducer(mod.initialState(), { type: 'projects/load-fail', error: 'Unavailable.' })
  assert.equal(failed.projects.error, 'Unavailable.')
  assert.equal(failed.projects.loading, false)
  assert.equal(failed.projects.directory, '')
  assert.equal(failed.projects.text, '')
  assert.equal(failed.projects.loaded, false)
})
