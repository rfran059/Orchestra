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
const SOURCE_PATH = path.resolve(HERE, '../desktop/plugin.js')
const SOURCE = readFileSync(SOURCE_PATH, 'utf8')
const PLUGIN_URL = pathToFileURL(SOURCE_PATH).href

const STUBS = {
  'orchestra-test:sdk': "export const ROUTES_AREA = 'routes'\nexport const SIDEBAR_NAV_AREA = 'sidebar.nav'\n",
  'orchestra-test:react': 'export function useEffect() {}\nexport function useReducer(fn, value, init) { return [init ? init(value) : value, () => {}] }\nexport function useRef(value) { return { current: value } }\n',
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
const A = Object.fromEntries(['load/start', 'load/ok', 'load/fail', 'tab/set', 'draft/enabled', 'draft/number',
  'draft/alias', 'draft/json', 'draft/format', 'draft/discard', 'save/start', 'save/ok', 'save/unverified', 'save/fail']
  .map((name) => [name.replace('load', 'LOAD').replace('draft', 'DRAFT').replace('save', 'SAVE').replace(/\/(\w)/, (_, c) => '/' + c.toUpperCase()).replace('/', '_'), name]))
const action = (type, payload = {}) => ({ type, ...payload })
const A_TYPE = { loadStart: 'load/start', loadOk: 'load/ok', loadFail: 'load/fail', tab: 'tab/set', enabled: 'draft/enabled',
  number: 'draft/number', alias: 'draft/alias', json: 'draft/json', format: 'draft/format', discard: 'draft/discard',
  saveStart: 'save/start', saveOk: 'save/ok', saveUnverified: 'save/unverified', saveFail: 'save/fail' }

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
      id: 'a'.repeat(32), version: 2, workflow: 'feature', state: 'verifying', policy_stale: false, blocked_from: null,
      artifact: 'b'.repeat(64),
      evidence: { artifact: 'b'.repeat(64), revision: 3, checks: { a: { outcome: 'pass', actor: 'operator' }, b: { outcome: 'not_verified', actor: null } }, approval: null },
    }],
    workflows: [{ id: 'feature', title: 'Feature', checks: ['requirements_defined', 'tests_pass'] }],
    ...overrides,
  }
}

function loaded(overrides = {}) {
  const normalized = mod.normalizeOverview(overview(overrides))
  assert.equal(normalized.ok, true, normalized.error)
  return mod.reducer(mod.initialState(), action(A_TYPE.loadOk, { overview: normalized.overview }))
}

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
  assert.equal(view.runs[0].total, 2)
  assert.equal(view.runs[0].artifact, 'b'.repeat(64))
  assert.match(view.events[0].detail, /<img src=x/)
  assert.ok(view.events[0].detail.length <= 260)
  assert.deepEqual(view.workflows[0].checks, ['requirements_defined', 'tests_pass'])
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

  state = mod.reducer(state, action(A_TYPE.enabled, { value: true }))
  assert.equal(state.draft.enabled, true)
  assert.equal(state.dirty, true)
  assert.equal(mod.canSave(state), true)
  assert.match(state.text, /"enabled": true/)

  state = mod.reducer(state, action(A_TYPE.json, { text: mod.dumpPolicy(policy()) }))
  assert.equal(state.dirty, false)
  assert.equal(mod.canSave(state), false)

  state = mod.reducer(state, action(A_TYPE.enabled, { value: true }))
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
  assert.match(mod.numberProblem(emptyText), /max_parallel/)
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
  let state = mod.reducer(loaded(), action(A_TYPE.enabled, { value: true }))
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
  assert.equal(unverified.baseRevision, 4)
  assert.equal(unverified.overview.revision, 5)
  assert.equal(unverified.dirty, true)
  assert.equal(mod.isStale(unverified), true)

  const failed = mod.reducer(state, action(A_TYPE.saveFail, { error: 'Policy changed' }))
  assert.equal(failed.saving, false)
  assert.equal(failed.message.text, 'Policy changed')
  assert.equal(failed.dirty, true)
})

test('savePolicy PUTs exact revision + policy and only accepts matching readback', async () => {
  const calls = []
  const nextPolicy = { ...policy(), enabled: true }
  const after = overview({ revision: 4, policy: nextPolicy })
  const ctx = { rest: async (pathName, opts) => {
    calls.push({ pathName, opts })
    if (pathName === '/policy') return { ok: true, revision: 4, policy: nextPolicy }
    assert.equal(pathName, '/overview')
    return after
  } }
  const result = await mod.savePolicy(ctx, 3, nextPolicy)
  assert.equal(result.ok, true)
  assert.equal(result.verified, true)
  assert.equal(result.revision, 4)
  assert.deepEqual(calls.map((call) => call.pathName), ['/policy', '/overview'])
  assert.equal(calls[0].opts.method, 'PUT')
  assert.deepEqual(calls[0].opts.body, { revision: 3, policy: nextPolicy })

  const same = overview({ revision: 4, policy: nextPolicy })
  const unchanged = { rest: async (pathName) => pathName === '/policy' ? { ok: true, revision: 4, policy: nextPolicy } : same }
  const noOp = await mod.savePolicy(unchanged, 4, nextPolicy)
  assert.equal(noOp.ok, true)
  assert.equal(noOp.revision, 4)
})

test('savePolicy reports unverified readback and never retries or rebases', async () => {
  const nextPolicy = { ...policy(), enabled: true }
  let calls = 0
  const ctx = { rest: async (pathName) => {
    calls += 1
    return pathName === '/policy' ? { ok: true, revision: 4, policy: nextPolicy }
      : overview({ revision: 5, policy: policy({ max_parallel: 2 }) })
  } }
  const result = await mod.savePolicy(ctx, 3, nextPolicy)
  assert.equal(result.ok, false)
  assert.equal(result.saved, true)
  assert.equal(result.verified, false)
  assert.equal(result.overview.revision, 5)
  assert.match(result.error, /Not verified/)
  assert.equal(calls, 2)

  const readError = { rest: async (pathName) => {
    if (pathName === '/policy') return { ok: true, revision: 4, policy: nextPolicy }
    throw new Error('backend offline')
  } }
  const partial = await mod.savePolicy(readError, 3, nextPolicy)
  assert.equal(partial.saved, true)
  assert.equal(partial.verified, false)
  assert.match(partial.error, /backend offline/)

  const refused = async () => { throw new Error('Policy changed; refresh and reapply your changes.') }
  let attempts = 0
  const fail = await mod.savePolicy({ rest: async () => { attempts += 1; return refused() } }, 3, nextPolicy)
  assert.equal(fail.ok, false)
  assert.equal(fail.saved, false)
  assert.match(fail.error, /Policy changed/)
  assert.equal(attempts, 1)

  const malformed = await mod.savePolicy({ rest: async () => ({ ok: false, error: 'bad shape' }) }, 3, nextPolicy)
  assert.equal(malformed.ok, false)
  assert.equal(malformed.saved, false)
})

test('readOverview returns bounded errors instead of throwing', async () => {
  const errored = await mod.readOverview({ rest: async () => { throw new Error('offline ' + 'x'.repeat(400)) } })
  assert.equal(errored.ok, false)
  assert.ok(errored.error.length <= 240)
  const ok = await mod.readOverview({ rest: async () => overview() })
  assert.equal(ok.ok, true)
  assert.equal(ok.overview.revision, 3)
})