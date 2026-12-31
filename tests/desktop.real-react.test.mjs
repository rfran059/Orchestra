// React server-render checks. CI requires the locked checkout fixture.
import test from 'node:test'
import assert from 'node:assert/strict'
import { registerHooks } from 'node:module'
import { existsSync, readFileSync } from 'node:fs'
import path from 'node:path'
import { fileURLToPath, pathToFileURL } from 'node:url'

const HERE = path.dirname(fileURLToPath(import.meta.url))
const ROOT = path.resolve(HERE, '..')
const SOURCE_PATH = process.env.ORCHESTRA_TIMELINE_PLUGIN ?? path.resolve(ROOT, 'desktop/plugin.js')

function fromRoot(nodeModules) {
  const react = path.join(nodeModules, 'react')
  const reactDom = path.join(nodeModules, 'react-dom')
  const candidate = {
    react: path.join(react, 'index.js'),
    jsx: path.join(react, 'jsx-runtime.js'),
    server: path.join(reactDom, 'server.node.js'),
  }
  return Object.values(candidate).every((file) => existsSync(file)) ? candidate : null
}

const reactRoot = process.env.ORCHESTRA_REACT_ROOT
const FOUND = reactRoot === '' ? null : fromRoot(path.resolve(reactRoot ?? path.join(HERE, 'react', 'node_modules')))
if (!FOUND && (process.env.ORCHESTRA_REQUIRE_REACT === '1' || process.env.ORCHESTRA_REACT_ROOT !== undefined)) {
  throw new Error('React test dependency missing: install the checkout test dependencies or set ORCHESTRA_REACT_ROOT correctly')
}
if (FOUND) {
  const paths = Object.fromEntries(Object.entries(FOUND).map(([key, file]) => [key, pathToFileURL(file).href]))
  const pluginUrl = pathToFileURL(SOURCE_PATH).href
  registerHooks({
    resolve(specifier, context, nextResolve) {
      if (specifier === '@hermes/plugin-sdk') return { url: 'orchestra-real:sdk', shortCircuit: true }
      if (specifier === 'react') return { url: paths.react, shortCircuit: true }
      if (specifier === 'react/jsx-runtime') return { url: paths.jsx, shortCircuit: true }
      return nextResolve(specifier, context)
    },
    load(url, context, nextLoad) {
      if (url === 'orchestra-real:sdk') {
        return { format: 'module', source: "export const ROUTES_AREA = 'routes'\nexport const SIDEBAR_NAV_AREA = 'sidebar.nav'\n", shortCircuit: true }
      }
      return nextLoad(url, context)
    },
  })

  const mod = await import(pluginUrl)
  const reactNamespace = await import(paths.react)
  const React = reactNamespace.default || reactNamespace
  const serverNamespace = await import(paths.server)
  const renderToStaticMarkup = serverNamespace.renderToStaticMarkup || serverNamespace.default?.renderToStaticMarkup

  test('route preview renders a refusal and a proposed fallback at the same revision', async () => {
    const reply = {
      ok: true, revision: 7, as_of: 1700000000, required_context_tokens: 32_000,
      admission_mode: 'literal', runtime_availability: 'not_checked',
      current: { selected: null, reason: 'no_eligible_route', candidates: [
        { alias: 'fast', status: 'ineligible', reason: 'vision_required' },
      ] },
      proposed: { selected: { alias: 'smart', provider: 'custom:local', model: 'qwen-smart', reasoning_effort: null },
        reason: 'fallback', candidates: [
          { alias: 'fast', status: 'ineligible', reason: 'vision_required' },
          { alias: 'smart', status: 'selected', reason: null },
          { alias: 'reserve', status: 'eligible', reason: null },
        ] },
    }
    const requests = []
    const scenario = { brief_bytes: 500, vision_required: true, agent_role: 'scout', min_context_tokens: 0, index: 0 }
    const body = { scenario, draft: { revision: 7, policy: policy() } }
    const ctx = { rest: async (url, options) => { requests.push({ url, ...options }); return reply } }
    const result = await mod.readRoutePreview(ctx, 7, body)
    assert.equal(result.ok, true)
    assert.deepEqual(requests, [{ url: '/route-preview', method: 'POST', body }])
    const stale = await mod.readRoutePreview({ rest: async () => reply }, 8, body)
    assert.equal(stale.ok, false)
    const html = render(React.createElement(mod.RoutePreviewResult, { preview: result.preview, scenario }))
    for (const label of ['Current policy', 'Unsaved draft', 'No eligible route', 'Task requires vision',
      'qwen-smart', 'Fallback selected', 'Eligible, lower priority', 'revision 7', 'Availability not checked']) {
      assert.ok(html.includes(label), label)
    }
    assert.ok(html.includes('Download route preview JSON'))
    const recordHref = html.match(/href="data:application\/json;charset=utf-8,([^"]+)"/)[1]
    const record = JSON.parse(decodeURIComponent(recordHref))
    assert.equal(record.schema, 'orchestra.route-preview.v1')
    assert.equal(record.revision, 7)
    assert.deepEqual(record.scenario, scenario)
    assert.deepEqual(record.current, { selected: null, reason: 'no_eligible_route',
      candidates: [{ alias: 'fast', status: 'ineligible', reason: 'vision_required' }] })
    assert.deepEqual(record.proposed.candidates.map(({ alias, status }) => [alias, status]),
      [['fast', 'ineligible'], ['smart', 'selected'], ['reserve', 'eligible']])
    assert.equal(record.proposed.reason, 'fallback')
    assert.equal(record.policy, undefined)
    assert.equal(record.draft, undefined)
    assert.equal(record.admission_mode, undefined)
    assert.equal(requests.length, 1, 'exporting must not request another preview')
    assert.ok(html.includes('Decision changed: the draft no longer refuses this task'), html)
    assert.ok(html.indexOf('Decision changed:') < html.indexOf('Current policy'), 'decision change precedes both decisions')
    const unchangedHtml = render(React.createElement(mod.RoutePreviewResult, { preview: { ...result.preview, proposed: result.preview.current } }))
    assert.ok(unchangedHtml.includes('Decision unchanged: still refused.'), unchangedHtml)
    const { proposed, ...savedReply } = reply
    const saved = await mod.readRoutePreview({ rest: async () => savedReply }, 7, { scenario })
    assert.equal(saved.ok, true)
    const currentOnly = render(React.createElement(mod.RoutePreviewResult, { preview: saved.preview, scenario }))
    assert.ok(!currentOnly.includes('Decision'), 'no delta line without a draft proposal')
    assert.equal(Object.hasOwn(JSON.parse(decodeURIComponent(currentOnly.match(/href="data:application\/json;charset=utf-8,([^"]+)"/)[1])), 'proposed'), false)
    const admitted = { selected: { alias: 'fast', provider: 'custom:local', model: 'qwen-fast', reasoning_effort: 'low' },
      reason: 'configured', candidates: [{ alias: 'fast', status: 'selected', reason: null }] }
    const newlyRefused = render(React.createElement(mod.RoutePreviewResult, { preview: { ...result.preview, current: admitted, proposed: result.preview.current } }))
    assert.ok(newlyRefused.includes('Decision changed: the draft newly refuses this task'), newlyRefused)
    const settings = render(React.createElement(mod.RouteSimulator, { ctx, revision: 7, currentPolicy: policy() }))
    for (const label of ['Preview route', 'Role', 'Alias pin', 'Brief bytes', 'Context floor (tokens)', 'Requires vision']) {
      assert.ok(settings.includes(label), label)
    }
  })

  test('Timeline filters exact workflow runs and exports only displayed audit rows', () => {
    const run = 'd'.repeat(32), other = 'e'.repeat(32)
    const events = [
      { id: 8, at: 1700000000, kind: 'workflow', detail: { id: run, workflow: 'feature', state: 'review', action: 'request_review', artifact: 'b'.repeat(64) } },
      { id: 7, at: 1700000000, kind: 'workflow', detail: { id: other, workflow: 'feature', state: 'review', action: 'request_review' } },
      { id: 6, at: 1700000000, kind: 'route_admitted', detail: { role: 'scout', revision: 7, alias: 'fast', reason: 'configured' } },
    ]
    const view = mod.normalizeOverview(overview({ events })).overview
    const html = render(React.createElement(mod.TimelineView, { overview: view, filter: 'all',
      criteria: { kind: 'workflow', run } }))
    assert.match(html, /Showing 1 of 3 events/)
    assert.match(html, /Event details/)
    const href = html.match(/href="data:application\/json;charset=utf-8,([^\"]+)/)[1]
    const record = JSON.parse(decodeURIComponent(href))
    assert.equal(record.schema, 'orchestra.activity.v1')
    assert.deepEqual(record.events.map((event) => [event.id, event.workflow.runId]), [[8, run]])
    assert.equal(record.snapshot.loaded, 3)
    assert.doesNotMatch(JSON.stringify(record), new RegExp(`${other}|${'b'.repeat(64)}`))
    const byRevision = render(React.createElement(mod.TimelineView, { overview: view, filter: 'all', criteria: { revision: '7' } }))
    assert.match(byRevision, /Showing 1 of 3 events/)
    assert.doesNotMatch(byRevision.split('<ol', 2)[1], /Workflow activity/)
    const all = render(React.createElement(mod.TimelineView, { overview: view, filter: 'routes' }))
    assert.match(all, /No recorded link to a worker outcome/)
    const refreshing = render(React.createElement(mod.TimelineView, { overview: view, filter: 'all', refreshing: true }))
    assert.doesNotMatch(refreshing, /Download activity JSON/)
  })

  function alias(overrides = {}) {
    return {
      provider: 'custom:local', model: 'qwen-fast', vision: false, context_tokens: 32768, reasoning_effort: 'low',
      enabled: true, availability: 'configured', request_limit: 5, window_seconds: 3600, ...overrides,
    }
  }

  function policy(overrides = {}) {
    return {
      enabled: true, max_parallel: 4, max_brief_bytes: 12000,
      aliases: { fast: alias(), smart: alias({ model: 'qwen-smart', vision: true, availability: 'manual', reasoning_effort: null }) },
      roles: { scout: ['fast', 'smart'], coder: ['fast'] },
      ...overrides,
    }
  }

  const featureChecks = ['requirements_defined', 'implementation_complete', 'tests_added', 'tests_pass']

  function overview(overrides = {}) {
    return {
      ok: true, revision: 3, policy: policy(),
      active: [{ alias: 'fast', used: 2, limit: 5 }],
      events: [{ id: 9, at: 1766200000, kind: 'route_admitted', detail: { role: 'scout', reason: 'configured' } }],
      runs: [{
        id: 'a'.repeat(32), version: 2, revision: 3, workflow: 'feature', state: 'ready', policy_stale: false,
        blocked_from: null, artifact: 'b'.repeat(64),
        evidence: {
          artifact: 'b'.repeat(64), revision: 3,
          checks: Object.fromEntries(featureChecks.map(id => [id, { outcome: 'pass', actor: 'operator' }])),
          approval: { actor: 'operator', artifact: 'b'.repeat(64), revision: 3, decision: 'approved' },
        },
      }],
      workflows: [{ id: 'feature', title: 'Feature', checks: featureChecks.slice() }],
      ...overrides,
    }
  }

  function loadedState() {
    const normalized = mod.normalizeOverview(overview())
    assert.equal(normalized.ok, true)
    return mod.reducer(mod.initialState(), { type: 'load/ok', overview: normalized.overview })
  }

  function render(element) {
    return renderToStaticMarkup(element)
  }

  function readHandoff(html) {
    const link = html.match(/href="data:application\/json;charset=utf-8,([^"]+)"/)
    assert.ok(link, 'expected a downloadable JSON record')
    return JSON.parse(decodeURIComponent(link[1]))
  }

  test('migration review renders saved and proposed role chains in separate table cells', () => {
    const imported = policy({ enabled: false, roles: { scout: ['smart', 'fast'] } })
    let state = mod.reducer(loadedState(), { type: 'migration/text', text: JSON.stringify(imported) })
    state = mod.reducer(state, { type: 'migration/review' })
    const html = render(React.createElement(mod.SettingsView, { state, dispatch() {} }))
    const table = html.match(/<table aria-label="Role chain changes"[^>]*>.*?<\/table>/)?.[0]
    assert.ok(table)
    assert.match(table, /<th scope="col"[^>]*>Saved chain<\/th><th scope="col"[^>]*>Proposed chain<\/th>/)
    assert.match(table, /<th scope="row"[^>]*>scout<\/th><td[^>]*>fast → smart<\/td><td[^>]*>smart → fast<\/td>/)
    assert.match(table, /<th scope="row"[^>]*>coder<\/th><td[^>]*>fast<\/td><td[^>]*>Not routed<\/td>/)
  })

  test('workflow detail renders the full approved artifact and historical readiness with real React', async () => {
    const run = { ...overview().runs[0], version: 8, policy_stale: true, allowed_actions: ['archive'] }
    const result = await mod.readWorkflowRun({ rest: async (url) => {
      assert.equal(url, `/workflow-runs/${run.id}`)
      return { ok: true, run }
    } }, run.id)
    assert.equal(result.ok, true)
    const html = render(React.createElement(mod.WorkflowRunDetail, {
      detail: { id: run.id, result }, close: () => {}, reload: () => {},
    }))
    assert.match(html, new RegExp(run.id))
    assert.match(html, new RegExp(run.artifact))
    assert.match(html, /Version 8/)
    assert.match(html, /Previously approved under policy r3/)
    assert.match(html, /Policy changed; this run cannot advance\./)
    assert.match(html, /Tests pass: .*Passed · Operator/)
    assert.match(html, /Available operator actions: Archive/)
  })

  test('session completion is not operator approval or verified checks', async () => {
    const run = { ...overview().runs[0], state: 'complete', version: 4, allowed_actions: ['archive'] }
    run.evidence.approval = null
    run.evidence.checks = Object.fromEntries(featureChecks.map(id => [id, { outcome: 'not_verified', actor: null }]))
    const read = () => mod.readWorkflowRun({ rest: async () => ({ ok: true, run }) }, run.id)
    const result = await read()
    assert.equal(result.ok, true, result.error)
    const markup = render(React.createElement(mod.WorkflowRunDetail, {
      detail: { id: run.id, result }, policyRevision: 3, operatorActions: {},
    }))
    assert.match(markup, /Session reported completion under policy r3\. This is not approval\./)
    assert.match(markup, /Required checks · 0\/4 passed/)
    assert.doesNotMatch(markup, /Ready for operator approval|>Approve<|Confirm approval/)
    const handoff = readHandoff(markup)
    assert.equal(handoff.state, 'complete')
    assert.equal(handoff.operator_approved, false)
    assert.equal(handoff.next_action, null)
    run.evidence.approval = { actor: 'operator', artifact: run.artifact, revision: 3, decision: 'approved' }
    assert.equal((await read()).ok, false)
  })

  test('routine verification without failed checks directs the handoff back to Hermes chat', async () => {
    const ready = overview().runs[0]
    const run = { ...ready, state: 'verifying', version: 3, allowed_actions: ['record_check'], evidence: {
      ...ready.evidence, approval: null, checks: Object.fromEntries(Object.keys(ready.evidence.checks)
        .map((key) => [key, { outcome: 'not_verified', actor: null }])),
    } }
    const result = await mod.readWorkflowRun({ rest: async () => ({ ok: true, run }) }, run.id)
    assert.equal(result.ok, true, result.error)
    const markup = render(React.createElement(mod.WorkflowRunDetail, { detail: { id: run.id, result } }))
    assert.match(markup, /Next action from the handoff: Continue in the owning Hermes session\./)
    assert.doesNotMatch(markup, /must pass before review|Next action from the handoff: Record/)
    assert.deepEqual(readHandoff(markup).next_action, { action: 'continue_in_session', role: 'workflow_owner' })
  })

  test('a native stop verdict never tells the session to resume the run', async () => {
    const run = { ...overview().runs[0], state: 'blocked', blocked_from: 'verifying', version: 4, allowed_actions: ['archive'] }
    run.evidence.approval = null
    run.evidence.judge_verdict = {
      decision: 'stop', report_digest: 'c'.repeat(64), artifact: run.artifact, revision: run.revision,
      reviewed_version: 3, recorded_by: 'workflow_judge',
      judge: { source: 'primary', alias: 'reviewer', provider: 'custom:fixture', model: 'test-model', reasoning_effort: null },
    }
    const result = await mod.readWorkflowRun({ rest: async () => ({ ok: true, run }) }, run.id)
    assert.equal(result.ok, true, result.error)
    const markup = render(React.createElement(mod.WorkflowRunDetail, { detail: { id: run.id, result } }))
    assert.match(markup, /The Workflow Judge stopped this run\. It cannot resume\./)
    assert.doesNotMatch(markup, /Resume it before it can advance/)
    assert.deepEqual(readHandoff(markup).next_action, { action: 'archive', role: 'operator' })
  })

  test('receipt preview separates reported and checkout status and counts attention once per row', async () => {
    const run = { ...overview().runs[0], state: 'verifying', version: 4, allowed_actions: ['record_check'] }
    const result = await mod.readWorkflowRun({ rest: async () => ({ ok: true, run, operator_writes: true }) }, run.id)
    assert.equal(result.ok, true)
    const report = (records) => mod.readCheckReceiptPreview(JSON.stringify({ schema: 'orchestra.check-evidence-preview.v1',
      status: 'previewed', reason: null, records: records.map(([kind, verdict, checkout], index) => ({
        position: index + 1, kind, reported_verdict: verdict, reported_exit_code: verdict === 'pass' ? 0 : 1,
        checkout_status: checkout, checkout_reason: 'DO_NOT_RENDER_REASON',
      })) }))
    const markup = (receiptPreview) => render(React.createElement(mod.WorkflowRunDetail, {
      detail: { id: run.id, result, receiptPreview }, operatorActions: { previewReceipts() {} },
    }))
    const html = markup(report([['test', 'pass', 'stale'], ['build', 'fail', 'unverified'],
      ['lint', 'pass', 'not_requested'], ['test', 'pass', 'matches']]))
    assert.match(html, /<input type="file"[^>]+aria-label="Evidence preview file"/)
    assert.match(html, /3 of 4 receipts need review/)
    assert.match(html, /<table[^>]+aria-label="Reported check receipts"/)
    assert.match(html, /scope="col"[^>]*>Reported outcome<\/th>/)
    assert.match(html, /scope="col"[^>]*>Checkout comparison<\/th>/)
    assert.match(html, /scope="row"[^>]*>1 · Test<\/th>[\s\S]*?>Passed<\/td>[\s\S]*?>Stale<\/td>/)
    assert.match(html, /scope="row"[^>]*>4 · Test<\/th>[\s\S]*?>Passed<\/td>[\s\S]*?>Matches<\/td>/)
    assert.doesNotMatch(html, /DO_NOT_RENDER_REASON/)
    assert.match(markup(report([['test', 'pass', 'matches']])), /No issues flagged in this preview/)
    assert.match(markup(report([['test', 'pass', 'stale']])), /1 receipt needs review/)
  })

  test('receipt preview presents the file picker as a button rather than plain text', async () => {
    const run = { ...overview().runs[0], state: 'verifying', version: 4, allowed_actions: ['record_check'] }
    const result = await mod.readWorkflowRun({ rest: async () => ({ ok: true, run, operator_writes: true }) }, run.id)
    const html = render(React.createElement(mod.WorkflowRunDetail, {
      detail: { id: run.id, result }, operatorActions: { previewReceipts() {} },
    }))
    assert.match(html, /<button type="button"[^>]*>Choose JSON report<\/button><input type="file"[^>]*hidden=""/)
    assert.match(html, /<input type="file"[^>]*aria-label="Evidence preview file"/)
  })

  test('a run opened from the queue renders its details inside the Workflow queue section', async () => {
    const run = { ...overview().runs[0], state: 'verifying', version: 4, allowed_actions: ['record_check'] }
    const result = await mod.readWorkflowRun({ rest: async () => ({ ok: true, run, operator_writes: true }) }, run.id)
    const view = mod.normalizeOverview(overview({ runs: [] })).overview
    const queue = {
      filters: { state: 'verifying', workflow: 'feature', run_id: run.id }, cursor: null, pending: false, error: null,
      page: { runs: [{ id: run.id, workflow: 'feature', state: 'verifying', version: 4, revision: 3, blocked_from: null,
        policy_stale: false, needs_operator: ['pending_checks'] }], next_cursor: null },
    }
    const renderOverview = (openedRun) => render(React.createElement(mod.OverviewView, {
      overview: view, workflowDetail: { id: run.id, result }, workflowQueue: { queue, openedRun },
    }))
    const fromQueue = renderOverview(true)
    const detailAt = fromQueue.indexOf('id="orchestra-workflow-details"')
    assert.match(fromQueue, /Queue needs/)
    assert.match(fromQueue, /1 matching runs on this page · 1 flagged/)
    assert.match(fromQueue, /Evidence flags/)
    assert.match(fromQueue, /Checks not all passed/)
    assert.doesNotMatch(fromQueue, /need operator/i)
    assert.ok(detailAt > fromQueue.indexOf('Workflow queue'), 'queue-opened details must follow the queue heading')
    assert.ok(detailAt < fromQueue.indexOf('Recent activity'), 'queue-opened details must stay inside the queue')
    assert.equal(fromQueue.split('id="orchestra-workflow-details"').length - 1, 1)
    const fromCatalog = renderOverview(false)
    assert.ok(fromCatalog.indexOf('id="orchestra-workflow-details"') < fromCatalog.indexOf('Workflow queue'),
      'catalog-opened details keep their catalog placement')
  })

  test('single-assignment rehearsal renders named, non-submitting move controls', () => {
    const html = render(React.createElement(mod.BatchRouteRehearsal, {
      ctx: {}, revision: 7, currentPolicy: { roles: { scout: ['fast'] } }, locked: false, generation: 1,
    }))
    assert.match(html, /<button type="button" aria-label="Move assignment 1 up" disabled=""[^>]*>Move up<\/button>/)
    assert.match(html, /<button type="button" aria-label="Move assignment 1 down" disabled=""[^>]*>Move down<\/button>/)
    assert.match(html, /<button type="submit"[^>]*>Preview batch<\/button>/)
  })

  test('batch order controls stay grouped on a nonwrapping row below the assignment fields', () => {
    const html = render(React.createElement(mod.BatchRouteRehearsal, {
      ctx: {}, revision: 7, currentPolicy: { roles: { scout: ['fast'] } }, locked: false, generation: 1,
    }))
    const group = html.match(/<div role="group" aria-label="Assignment 1 order controls"[^>]*>[\s\S]*?<\/div>/)
    assert.ok(group, 'expected an Assignment 1 order-controls group')
    assert.match(group[0], /style="[^"]*display:flex[^"]*flex-wrap:nowrap[^"]*"/)
    const labels = [...group[0].matchAll(/aria-label="([^"]+)"/g)].map((match) => match[1])
      .filter((label) => label !== 'Assignment 1 order controls')
    assert.deepEqual(labels, ['Move assignment 1 up', 'Move assignment 1 down', 'Remove assignment 1'])
    for (const label of labels) {
      assert.match(group[0], new RegExp(`aria-label="${label}"[^>]*style="[^"]*white-space:nowrap`))
    }
    const vision = html.indexOf('aria-label="Assignment 1 requires vision"')
    assert.ok(vision > 0 && vision < html.indexOf('role="group" aria-label="Assignment 1 order controls"'),
      'order controls must follow the assignment fields')
  })

  test('native choice lists use the same opaque surface and text as their triggers', async () => {
    const run = { ...overview().runs[0], state: 'verifying', version: 4, allowed_actions: ['record_check'] }
    const result = await mod.readWorkflowRun({ rest: async () => ({ ok: true, run, operator_writes: true }) }, run.id)
    assert.equal(result.ok, true)
    const html = render(React.createElement(mod.WorkflowRunDetail, {
      detail: { id: run.id, result }, policyRevision: 3, knownRunVersion: 4, recordCheck: () => {},
    }))
    const selects = html.match(/<select\b[^>]*>[\s\S]*?<\/select>/g) ?? []
    assert.equal(selects.length, 2)
    const surface = 'background-color:var(--background, #111);color:var(--foreground, #e5e7eb)'
    const assertSurface = (markup, minimum) => {
      const choices = markup.match(/<select\b[^>]*>[\s\S]*?<\/select>/g) ?? []
      assert.ok(choices.length >= minimum, `expected at least ${minimum} choice lists`)
      for (const select of choices) {
        assert.ok(select.includes(surface), 'select surface must be opaque and themed')
        const options = select.match(/<option\b[^>]*>/g) ?? []
        assert.ok(options.length >= 1, 'expected options for the select')
        for (const option of options) assert.ok(option.includes(surface), 'option surface must be opaque and themed')
      }
    }
    assertSurface(html, 2)
    const timeline = render(React.createElement(mod.TimelineView, { overview: mod.normalizeOverview(overview()).overview }))
    assertSurface(timeline, 5)
    const simulator = render(React.createElement(mod.RouteSimulator, { revision: 3, currentPolicy: policy(), draft: policy({ max_parallel: 5 }) }))
    assertSurface(simulator, 3)
    const state = { ...loadedState(), text: JSON.stringify(policy(), null, 2), parallelText: '4', briefText: '12000' }
    const settings = render(React.createElement(mod.SettingsView, { state, dispatch: () => {}, saveNow: () => {}, refreshNow: () => {} }))
    const aliasTable = settings.match(/<table[^>]*aria-label="Editable model aliases"[\s\S]*?<\/table>/)?.[0]
    assert.ok(aliasTable, 'Settings contains the editable alias table')
    assert.equal((aliasTable.match(/<select\b/g) ?? []).length, 0, 'alias effort cycles with a button')
    assert.match(aliasTable, /<input[^>]*type="checkbox"[^>]*aria-label="fast judge only"/)
    assertSurface(settings, 3)
    assert.equal((settings.match(/<select\b/g) ?? []).length, 3, 'mode and two judge choices, with no main-model dropdown')
    assert.match(settings, /aria-label="Workflow Judge model"/)
    assert.match(settings, /aria-label="Fallback judge model"/)
    assert.match(settings, /Separate from Hermes \/goal/)
  })

  test('workflow history shows artifact replacements and labels a partial audit window', async () => {
    const run = { ...overview().runs[0], version: 8, allowed_actions: ['archive'] }
    const previous = '1'.repeat(64)
    const history = { partial: true, entries: [
      { id: 9, at: 1766200002, action: 'approve', state: 'ready', version: 8, artifact: null },
      { id: 4, at: 1766200001, action: 'revise', state: 'building', version: 5, artifact: run.artifact },
      { id: 2, at: 1766200000, action: 'start', state: 'building', version: 2, artifact: previous },
    ] }
    const read = (input) => mod.readWorkflowRun({ rest: async () => ({ ok: true, run, history: input }) }, run.id)
    const markup = (result) => render(React.createElement(mod.WorkflowRunDetail, { detail: { id: run.id, result } }))
    const html = markup(await read(history))
    assert.match(html, /Run history/)
    assert.match(html, /Earlier history is not available/)
    assert.match(html, new RegExp(`Approved.*v8.*Revised.*v5.*${run.artifact}.*Started.*v2.*${previous}`))
    const malformed = markup(await read({ ...history, entries: [{ ...history.entries[0], artifact: '<script>' }] }))
    assert.match(malformed, /Run history is unavailable/)
    assert.match(malformed, /Approved under policy r3/)
    assert.doesNotMatch(malformed, /script/)
  })

  test('workflow handoff downloads the exact loaded snapshot and keeps stale evidence historical', async () => {
    const ready = overview().runs[0]
    const path = `/workflow-runs/${ready.id}`
    const run = { ...ready, state: 'verifying', version: 7, allowed_actions: ['record_check'],
      evidence: { ...ready.evidence, approval: null, checks: { ...ready.evidence.checks,
        tests_added: { outcome: 'not_verified', actor: null }, tests_pass: { outcome: 'fail', actor: 'operator' } } } }
    const requests = []
    const read = (snapshot, operatorWrites = false) => mod.readWorkflowRun({ rest: async (url, options) => {
      requests.push([url, options])
      return { ok: true, run: snapshot, operator_writes: operatorWrites, history: { entries: [], partial: true },
        profile: 'not-for-export', owner: 'not-for-export' }
    } }, ready.id)
    const markup = (result, extra = {}, policyRevision = 3, knownRunVersion = 7) => render(React.createElement(mod.WorkflowRunDetail, {
      detail: { id: ready.id, result, ...extra }, policyRevision, knownRunVersion,
    }))
    const current = await read(run)
    const html = markup(current)
    assert.ok(html.includes(`download="orchestra-workflow-${ready.id}-v7.json"`))
    assert.deepEqual(readHandoff(html), {
      schema: 'orchestra.workflow-handoff.v1', run_id: ready.id, workflow: 'feature', state: 'verifying',
      run_version: 7, policy_revision: 3, policy_stale: false, artifact: ready.artifact,
      checks: [
        { id: 'requirements_defined', outcome: 'pass', actor: 'operator' },
        { id: 'implementation_complete', outcome: 'pass', actor: 'operator' },
        { id: 'tests_added', outcome: 'not_verified', actor: null },
        { id: 'tests_pass', outcome: 'fail', actor: 'operator' },
      ],
      operator_approved: false, next_action: { action: 'record_check', role: 'operator', check: 'tests_pass' },
    })
    assert.ok(html.includes('Next action from the handoff: Record a required check (Tests pass)'))
    assert.ok(html.includes('requires a Desktop connection with owner access'))
    const nonOwnerForm = render(React.createElement(mod.WorkflowRunDetail, {
      detail: { id: ready.id, result: current }, policyRevision: 3, knownRunVersion: 7, recordCheck: () => {},
    }))
    assert.doesNotMatch(nonOwnerForm, /Record workflow check/, 'nonowners must not be offered an operator write')
    const owner = await read(run, true)
    const ownerForm = render(React.createElement(mod.WorkflowRunDetail, {
      detail: { id: ready.id, result: owner }, policyRevision: 3, knownRunVersion: 7, recordCheck: () => {},
    }))
    assert.match(ownerForm, /Record workflow check/)
    assert.match(ownerForm, /Record a required check \(Tests pass\) — operator\./)
    const stale = await read({ ...ready, policy_stale: true, allowed_actions: ['archive'] })
    const stalledHtml = markup(stale, {}, 4, ready.version)
    assert.ok(stalledHtml.includes('Next action from the handoff: Create a new run because the policy changed — workflow owner.'))
    const blockedRun = await read({ ...run, state: 'blocked', allowed_actions: [] })
    assert.ok(markup(blockedRun).includes('Next action from the handoff: Resume the blocked run — workflow owner.'))
    const historical = readHandoff(stalledHtml)
    assert.equal(historical.policy_stale, true)
    assert.equal(historical.operator_approved, true)
    assert.deepEqual(historical.next_action, { action: 'create', role: 'workflow_owner' })
    const approved = await read({ ...ready, allowed_actions: ['archive'] })
    assert.equal(readHandoff(markup(approved, {}, 3, ready.version)).next_action, null)
    assert.doesNotMatch(markup(approved, {}, 3, ready.version), /Next action from the handoff:/)
    assert.doesNotMatch(markup(current, {}, 3, 8), /download="orchestra-workflow-/)
    assert.doesNotMatch(markup(current, {}, 4), /download="orchestra-workflow-/)
    assert.doesNotMatch(markup(current, { unconfirmed: true }), /download="orchestra-workflow-/)
    assert.doesNotMatch(markup(current, { writing: true }), /download="orchestra-workflow-/)
    for (const hidden of [markup(current, {}, 3, 8), markup(current, {}, 4), markup(current, { unconfirmed: true }),
      markup(current, { writing: true })]) {
      assert.doesNotMatch(hidden, /Next action from the handoff:/, 'stale or unconfirmed snapshots hide the next action')
    }
    assert.deepEqual(requests, [[path, undefined], [path, undefined], [path, undefined], [path, undefined], [path, undefined]])
  })

  if (process.env.ORCHESTRA_TIMELINE_SNAPSHOT) {
    test('real React renders a host audit snapshot', async () => {
      const data = JSON.parse(readFileSync(process.env.ORCHESTRA_TIMELINE_SNAPSHOT, 'utf8'))
      if (process.env.ORCHESTRA_TIMELINE_SCENARIO === 'workflow') {
        const approved = data.approved.runs[0]
        const snapshot = (name, revision) => {
          const result = mod.normalizeOverview(data[name])
          assert.equal(result.ok, true)
          assert.equal(result.overview.revision, revision)
          assert.notEqual(result.overview.activityAvailable, false)
          return result.overview
        }
        const renderOverview = (view) => render(React.createElement(mod.OverviewView, { overview: view }))
        const runRow = (view) => {
          const markup = renderOverview(view)
          const rows = [...markup.matchAll(/<tr>[\s\S]*?<\/tr>/g)].map(([row]) => row)
            .filter((row) => row.includes('Run ID:'))
          assert.equal(rows.length, 1)
          const [row] = rows
          assert.ok(row.includes(`>${approved.id}<`))
          assert.ok(row.includes(`title="${approved.artifact}"`))
          assert.ok(row.includes(`>${approved.artifact.slice(0, 12)}…<`))
          assert.ok(row.includes(`>v${approved.version}<`))
          assert.match(row, />4\/4 passed<.*>Workflow evidence: policy r0</)
          const checks = [...row.matchAll(/<li>([\s\S]*?)<\/li>/g)].map(([, check]) => check)
          const labels = ['Requirements defined', 'Implementation complete', 'Tests added', 'Tests pass']
          assert.equal(checks.length, labels.length)
          for (const [index, label] of labels.entries()) {
            assert.match(checks[index], new RegExp(`>${label}: </span><span[^>]*>Passed · Operator<`))
          }
          return row
        }
        const current = runRow(snapshot('approved', 0))
        const stage = data.policy_rehearsal
        assert.ok(stage, 'missing authenticated policy rehearsal')
        const restCalls = [[['/route-preview', { method: 'POST', body: stage.request }], stage.preview],
          [['/policy', { method: 'PUT', body: stage.request.draft }], stage.saved],
          [['/policy', undefined], stage.readback], [['/overview', undefined], stage.activity]]
        const ctx = { rest: async (...args) => {
          assert.ok(restCalls.length, `unexpected fixture request: ${args[0]}`)
          const [expected, response] = restCalls.shift()
          assert.deepEqual([args[0], args[1]], expected)
          return response
        } }
        const route = await mod.readRoutePreview(ctx, 0, stage.request)
        assert.ok(route.ok, route.error)
        const routeHtml = render(React.createElement(mod.RoutePreviewResult, { preview: route.preview }))
        assert.match(routeHtml, /Current policy[\s\S]*Unsaved draft/)
        assert.equal((routeHtml.match(/Routing policy is disabled/g) ?? []).length, 2)
        const saved = await mod.savePolicy(ctx, 0, stage.request.draft.policy)
        assert.ok(saved.ok, saved.error)
        assert.equal(saved.revision, 1)
        const activity = await mod.readOverview(ctx)
        assert.ok(activity.ok, activity.error)
        const audit = render(React.createElement(mod.TimelineView, { overview: activity.overview, filter: 'policy' }))
        assert.match(audit.split('<ol', 2)[1], /Policy saved[\s\S]*Policy r1/)
        assert.equal(restCalls.length, 0)
        assert.match(current, />approved<[\s\S]*>ready</)
        assert.doesNotMatch(current, /historically ready|stale policy/)
        const review = await mod.readWorkflowRun({ rest: async () => data.review_detail }, approved.id)
        assert.equal(review.ok, true, review.error)
        const confirmation = render(React.createElement(mod.WorkflowRunDetail, {
          detail: { id: approved.id, result: review, confirmAction: 'approve' }, policyRevision: 0, operatorActions: {},
        }))
        assert.ok(confirmation.includes(`>${approved.artifact}<`))
        assert.match(confirmation, /Ready for operator approval\./)
        assert.match(confirmation, /Judge verdict: Pass/)
        assert.match(confirmation, /Cancel approval[\s\S]*Confirm approval/)
        const result = await mod.readWorkflowRun({ rest: async () => data.approved_detail }, approved.id)
        assert.equal(result.ok, true, result.error)
        const detail = render(React.createElement(mod.WorkflowRunDetail, { detail: { id: approved.id, result } }))
        assert.ok(detail.includes(`>${approved.artifact}<`))
        assert.match(detail, /Approved under policy r0\./)
        assert.match(detail, /Required checks · 4\/4 passed/)
        assert.match(detail, /Available operator actions: Archive/)
        assert.match(detail, /Run history.*Approved.*Revised.*Created/)
        assert.deepEqual(readHandoff(detail), {
          schema: 'orchestra.workflow-handoff.v1', run_id: approved.id, workflow: 'feature', state: 'ready',
          run_version: approved.version, policy_revision: 0, policy_stale: false, artifact: approved.artifact,
          checks: featureChecks.map(id => ({ id, outcome: 'pass', actor: 'operator' })),
          operator_approved: true, next_action: null,
          judge_verdict: data.approved_detail.run.evidence.judge_verdict,
        })
        const routine = data.session_completion.run
        const sessionResult = await mod.readWorkflowRun({ rest: async () => data.session_completion }, routine.id)
        assert.equal(sessionResult.ok, true, sessionResult.error)
        const sessionDetail = render(React.createElement(mod.WorkflowRunDetail, {
          detail: { id: routine.id, result: sessionResult }, policyRevision: routine.revision,
        }))
        assert.match(sessionDetail, /Session reported completion under policy r0\. This is not approval\./)
        assert.match(sessionDetail, /Required checks · 0\/4 passed/)
        const sessionHandoff = readHandoff(sessionDetail)
        assert.equal(sessionHandoff.artifact, routine.artifact)
        assert.equal(sessionHandoff.operator_approved, false)
        assert.equal(sessionHandoff.next_action, null)
        const original = data.approved_detail.history.entries.at(-1).artifact
        assert.ok(detail.includes(`>${original}<`))
        const before = await mod.readWorkflowRun({ rest: async () => data.before_revision }, approved.id)
        const after = await mod.readWorkflowRun({ rest: async () => data.after_revision }, approved.id)
        assert.ok(before.ok && after.ok)
        const comparison = render(React.createElement(mod.WorkflowRunDetail, {
          detail: { id: approved.id, result: after, previous: before.run }, policyRevision: 0,
        }))
        assert.match(comparison, /Changes since last read/)
        assert.match(comparison, /Tests pass: Failed \(Operator\) → Not verified · Reset/)
        assert.equal((comparison.match(/ · Reset/g) ?? []).length, 1)
        assert.ok(comparison.includes(`>${before.run.artifact}<`))
        assert.ok(comparison.includes(`>${after.run.artifact}<`))
        const receipt = render(React.createElement(mod.WorkflowRunDetail, {
          detail: { id: approved.id, receipt: data.archive_receipt }, policyRevision: 1,
          openRunTimeline: () => {},
        }))
        assert.match(receipt, /Archive receipt/)
        assert.match(receipt, /<button[^>]*>View run in Timeline<\/button>/)
        assert.match(receipt, /Policy r0 · Previous state: ready · Stale policy/)
        assert.ok(receipt.includes(`>${approved.artifact}<`))
        assert.doesNotMatch(receipt, /Loading workflow run|Ready for operator approval/)
        const historical = runRow(snapshot('historical', 1))
        assert.match(historical, /Previously approved under policy r0[\s\S]*historically ready/)
        assert.doesNotMatch(historical, />approved<|>ready</)
        const archived = snapshot('archived', 1)
        assert.match(renderOverview(archived), /Workflow runs \(0\)[\s\S]*No workflow runs in this profile/)
        assert.doesNotMatch(renderOverview(archived), /Run ID:/)
        const timeline = (filter) => render(React.createElement(mod.TimelineView, { overview: archived, filter }))
        const workflowTimeline = timeline('workflows')
        const entries = [...workflowTimeline.matchAll(/<li [^>]*>[\s\S]*?<\/li>/g)].map(([row]) => row)
        assert.equal(entries.filter((entry) => />Workflow activity<.*>feature · ready · Archived</.test(entry)).length, 1)
        assert.doesNotMatch(workflowTimeline.split('<ol', 2)[1], /Policy saved/)
        assert.match(timeline('all').split('<ol', 2)[1], />Policy saved<[\s\S]*>Policy r1</)
        const scoped = mod.reducer(mod.initialState(), { type: 'timeline/open-run', id: approved.id })
        const runTimeline = render(React.createElement(mod.TimelineView, {
          overview: archived, filter: scoped.timelineFilter, criteria: scoped.timelineCriteria,
        }))
        const href = runTimeline.match(/href="data:application\/json;charset=utf-8,([^"]+)"/)[1]
        const activityExport = JSON.parse(decodeURIComponent(href))
        assert.equal(activityExport.filters.run, approved.id)
        assert.equal(activityExport.events.filter((event) => event.workflow?.action === 'archive').length, 1)
        assert.ok(activityExport.events.every((event) => event.workflow?.runId === approved.id))
        return
      }
      const view = mod.normalizeOverview(data).overview
      const timeline = (filter) => render(React.createElement(mod.TimelineView, { overview: view, filter, onFilter: () => {} }))
      const routesMarkup = timeline('routes')
      const routes = routesMarkup.split('<ol', 2)[1]
      if (process.env.ORCHESTRA_TIMELINE_SCENARIO === 'loopback-outcomes') {
        assert.match(routesMarkup, /Showing 4 of 5 events/)
        const filterOutcome = (childOutcome) => render(React.createElement(mod.TimelineView, {
          overview: view, filter: 'routes', criteria: { childOutcome },
        }))
        const complete = filterOutcome('completed')
        assert.match(complete, /Showing 1 of 5 events/)
        assert.match(complete, /Alias: loopback · Policy r1[\s\S]*Worker outcome: Completed/)
        assert.doesNotMatch(complete.split('<ol', 2)[1], /Alias: fallback|>Route refused</)
        const neverStarted = filterOutcome('never_started')
        assert.match(neverStarted, /Showing 1 of 5 events/)
        assert.match(neverStarted, /Alias: fallback · Policy r1[\s\S]*Worker outcome: Never started/)
        assert.doesNotMatch(neverStarted.split('<ol', 2)[1], /Alias: loopback|>Route refused</)
        assert.match(filterOutcome('unknown'), /Showing 0 of 5 events/)
        return
      }
      if (process.env.ORCHESTRA_TIMELINE_SCENARIO === 'loopback') {
        assert.equal(view.revision, 1)
        assert.match(routesMarkup, /Showing 3 of 4 events/)
        const labels = [...routes.matchAll(/>(Route refused|Route admitted)</g)].map(match => match[1])
        const reasons = [...routes.matchAll(/>(No eligible route|Rolling admission limit reached|Bound start recorded)</g)].map(match => match[1])
        assert.deepEqual(labels, ['Route refused', 'Route refused', 'Route admitted'])
        assert.deepEqual(reasons, ['No eligible route', 'Rolling admission limit reached', 'Bound start recorded'])
        assert.equal((routes.match(/This event records a routing refusal, not a child outcome\./g) ?? []).length, 2)
        assert.equal((routes.match(/This event records an admission, not a child outcome or provider response\./g) ?? []).length, 1)
        assert.match(routes, /No recorded link to a worker outcome/)
        assert.equal([...routes.matchAll(/loopback: Rolling admission limit reached/g)].length, 2)
        assert.match(routes, /Alias: loopback · Policy r1/)
        assert.doesNotMatch(routes, /Policy saved|Workflow activity/)
        assert.match(timeline('policy'), /Policy saved[\s\S]*Policy r1/)
        return
      }
      if (view.revision === 1) {
        assert.match(routesMarkup, /Showing 3 of 5 events/)
      } else {
        assert.equal(view.revision, 2)
        const events = data.events ?? []
        const routeEvents = events.filter((event) => ['route_admitted', 'route_refused'].includes(event.kind)).length
        assert.match(routesMarkup, new RegExp(`Showing ${routeEvents} of ${events.length} events`))
        assert.match(routes, /Role: model · Alias: two · Policy r2/)
        assert.match(routes, /Route refused[\s\S]*No eligible route[\s\S]*one: Rolling admission limit reached[\s\S]*two: Rolling admission limit reached/)
        assert.match(routes, /Route admitted[\s\S]*Alias: two · Policy r2[\s\S]*Used a configured alias/)
        assert.match(routes, /Route admitted[\s\S]*Alias: one · Policy r2[\s\S]*Used a configured alias/)
        assert.match(timeline('policy'), /Policy saved[\s\S]*Policy r2[\s\S]*Policy saved[\s\S]*Policy r1/)
      }
      assert.match(routes, /Route refused[\s\S]*No eligible route[\s\S]*text: Task requires vision/)
      assert.match(routes, /Route admitted[\s\S]*Alias: vision · Policy r1[\s\S]*Used a fallback alias/)
      assert.match(routes, /Route admitted[\s\S]*Alias: text · Policy r1[\s\S]*Used a configured alias/)
      assert.doesNotMatch(routes, /Policy saved|Workflow activity/)
      assert.match(timeline('policy'), /Policy saved[\s\S]*Policy r1/)
      assert.match(timeline('workflows'), /Workflow activity[\s\S]*feature · planned · Created/)
      const markup = render(React.createElement(mod.OverviewView, { overview: view }))
      assert.match(markup, /0\/4 passed[\s\S]*Workflow evidence: policy r0[\s\S]*Requirements defined[\s\S]*Not verified[\s\S]*Tests pass/)
      if (process.env.ORCHESTRA_TIMELINE_SCENARIO === 'registration') {
        const { page, overview } = data.workflow_queue
        const id = page.runs[0].id
        const filters = { state: 'planned', workflow: 'feature', run_id: id }
        const queue = await mod.readWorkflowQueue({ rest: async () => page }, filters)
        assert.ok(queue.ok, queue.error)
        const capacity = mod.normalizeOverview({ ...overview, runs: [] })
        assert.ok(capacity.ok, capacity.error)
        const { reopensAt } = capacity.overview.active.find(({ alias }) => alias === 'text')
        assert.ok(reopensAt > capacity.overview.admissionsAsOf)
        const overviewMarkup = render(React.createElement(mod.OverviewView, {
          overview: capacity.overview, workflowQueue: { queue: { filters, page: queue.page } },
        }))
        assert.ok(overviewMarkup.includes(`aria-label="View queued run ${id}"`))
        assert.doesNotMatch(overviewMarkup, /Workflow run details|a{64}/)
        assert.match(overviewMarkup, /Headroom reopens/)
        assert.match(overviewMarkup, /assumes no new tasks and is not a provider availability check/)
      }
    })
  }

  test('workflow evidence separates failed and pending checks without exposing raw records', () => {
    const data = overview()
    const [run] = data.runs
    run.state = 'blocked'
    run.evidence.approval = null
    run.evidence.checks.requirements_defined = { outcome: 'fail', actor: 'operator' }
    run.evidence.checks.tests_pass = { outcome: 'not_verified', actor: null }
    run.owner = 'hidden-run-owner'
    const view = mod.normalizeOverview(data).overview
    const markup = render(React.createElement(mod.OverviewView, { overview: view }))
    assert.match(markup, /2\/4 passed[\s\S]*Workflow evidence: policy r3/)
    assert.match(markup, /Requirements defined[\s\S]*Failed · Operator[\s\S]*Tests pass[\s\S]*Not verified/)
    assert.doesNotMatch(markup, /hidden-run-owner/)
  })

  test('otherwise identical workflow rows disclose their exact run IDs even when evidence is unavailable', () => {
    const data = overview()
    const [first] = data.runs
    const second = { ...structuredClone(first), id: 'c'.repeat(32) }
    first.evidence.revision = second.evidence.revision = 2
    data.runs.push(second)
    const view = mod.normalizeOverview(data).overview
    const markup = render(React.createElement(mod.OverviewView, { overview: view }))
    const rows = [...markup.matchAll(/<tr>[\s\S]*?<\/tr>/g)].map(([row]) => row)
      .filter((row) => row.includes('Evidence unavailable'))
    assert.equal(rows.length, 2)
    for (const [index, run] of [first, second].entries()) {
      assert.match(rows[index], new RegExp(`Run ID:[\\s\\S]*>${run.id}<`))
      assert.ok(!rows[index].includes(data.runs[1 - index].id))
    }
  })

  test('workflow approval is historical after the server policy changes', () => {
    const data = overview({ revision: 4 })
    const markup = render(React.createElement(mod.OverviewView, { overview: mod.normalizeOverview(data).overview }))
    assert.match(markup, /stale policy/)
    assert.match(markup, /Previously approved under policy r3/)
    assert.doesNotMatch(markup, />approved<|>ready</)
  })

  test('unreadable check evidence is not displayed as zero checks or a verified approval', () => {
    const data = overview()
    data.runs[0].evidence.revision = 2
    const markup = render(React.createElement(mod.OverviewView, { overview: mod.normalizeOverview(data).overview }))
    assert.match(markup, /Evidence unavailable/)
    assert.doesNotMatch(markup, /[0-9]+\/[0-9]+ passed|>approved<|>ready</)
  })

  test('an incomplete workflow cannot become approved when the catalog omits the same check', () => {
    const data = overview()
    data.workflows[0].checks.pop()
    delete data.runs[0].evidence.checks.tests_pass
    const markup = render(React.createElement(mod.OverviewView, { overview: mod.normalizeOverview(data).overview }))
    assert.match(markup, /Evidence unavailable/)
    assert.doesNotMatch(markup, /[0-9]+\/[0-9]+ passed|>approved<|>ready</)
  })

  for (const section of ['evidence', 'cell', 'approval']) {
    test(`an unrecognized ${section} field cannot produce a readiness verdict`, () => {
      const data = overview()
      const { evidence } = data.runs[0]
      const target = section === 'evidence' ? evidence : section === 'cell' ? evidence.checks.tests_pass : evidence.approval
      target.unknown = 'not part of the workflow contract'
      const markup = render(React.createElement(mod.OverviewView, { overview: mod.normalizeOverview(data).overview }))
      assert.match(markup, /readiness unverified/, section)
      assert.doesNotMatch(markup, />approved<|>ready</, section)
    })
  }

  test('real React renders revision-bound audit entries, filtered without losing the actual fallback explanation', () => {
    const view = mod.normalizeOverview(overview({ events: [
      { id: 10, at: 1766200002, kind: 'route_refused', detail: { role: 'coder', revision: 3, reason: 'policy_disabled' } },
      { id: 9, at: 1766200001, kind: 'route_admitted', detail: {
        role: 'scout', alias: 'old-alias', revision: 2, reason: 'fallback',
        skipped: [{ alias: 'other', reason: 'admission_limit' }], provider: 'not-for-display',
      } },
      { id: 8, at: 1766200000, kind: 'policy_saved', detail: { revision: 2, unexpected: 'private-note' } },
      { id: 7, at: 1766199999, kind: 'workflow', detail: { workflow: 'feature', state: 'review', action: 'request_review', unexpected: 'private-note' } },
    ] })).overview
    const markup = render(React.createElement(mod.TimelineView, { overview: view, filter: 'routes', onFilter: () => {} }))
    assert.match(markup, /Showing 2 of 4 events/)
    assert.match(markup, /Route refused[\s\S]*Routing policy is disabled[\s\S]*Route admitted/)
    assert.match(markup, /scout[\s\S]*old-alias[\s\S]*r2/)
    assert.match(markup, /Used a fallback alias/)
    assert.match(markup, /Skipped aliases[\s\S]*other[\s\S]*Rolling admission limit reached/)
    assert.match(markup, /do not prove provider execution or spend/)
    assert.doesNotMatch(markup, /not-for-display/)
    assert.doesNotMatch(markup.split('<ol', 2)[1], /Policy saved|Workflow activity/)
    const policies = render(React.createElement(mod.TimelineView, { overview: view, filter: 'policy' }))
    const workflows = render(React.createElement(mod.TimelineView, { overview: view, filter: 'workflows' }))
    assert.match(policies, /Policy saved[\s\S]*Policy r2/)
    assert.match(workflows, /Workflow activity[\s\S]*feature[\s\S]*review[\s\S]*Review requested/)
    assert.doesNotMatch(policies + workflows, /private-note/)
  })

  test('Timeline distinguishes observed worker outcomes, missing evidence, and uninstrumented admissions', () => {
    const states = ['completed', 'failed', 'interrupted', 'never_started', 'unknown', 'unrecognized-evidence', '__proto__', undefined]
    const admitted = (state, index) => ({ id: 20 - index, kind: 'route_admitted', detail: { reason: 'bound_start', child_outcome: state } })
    const events = [...states.map(admitted), { id: 1, kind: 'route_refused', detail: { child_outcome: 'completed' } }]
    const view = mod.normalizeOverview(overview({ events })).overview
    const markup = render(React.createElement(mod.TimelineView, { overview: view, filter: 'routes' }))
    assert.match(markup, /Worker outcome: Completed/)
    assert.match(markup, /Worker outcome: Failed/)
    assert.match(markup, /Worker outcome: Interrupted/)
    assert.match(markup, /Worker outcome: Never started/)
    assert.match(markup, /Worker outcome: Unknown/)
    assert.equal((markup.match(/Worker outcome:/g) ?? []).length, 5)
    assert.match(markup, /No recorded link to a worker outcome/)
    assert.doesNotMatch(markup, /unrecognized-evidence|__proto__/)
  })

  test('Timeline filters exact child outcomes and downloads only matching sanitized events', () => {
    const attempt = 'c'.repeat(32)
    const bound = (id, child_outcome, revision = 7) => ({ id, kind: 'route_admitted', attempt_id: attempt,
      detail: { reason: 'bound_start', revision, child_outcome, attempt_id: attempt } })
    const view = mod.normalizeOverview(overview({ events: [
      bound(11, 'completed'), bound(10, 'failed'), bound(9, 'interrupted'), bound(8, 'never_started'),
      bound(7, 'unknown'), bound(6, 'unknown', 6), bound(5, undefined), bound(4, 'bogus'),
      { id: 3, kind: 'route_admitted', detail: { reason: 'configured', child_outcome: 'unknown' } },
      { id: 2, kind: 'route_refused', detail: { child_outcome: 'unknown' } },
      { id: 1, kind: 'policy_saved', detail: { revision: 7, child_outcome: 'unknown' } },
    ] })).overview
    const timeline = (filter, criteria) => render(React.createElement(mod.TimelineView, { overview: view, filter, criteria }))
    const download = (html) => JSON.parse(decodeURIComponent(html.match(/href="data:application\/json;charset=utf-8,([^"]+)/)[1]))
    const cases = [['completed', 'Completed', 11], ['failed', 'Failed', 10], ['interrupted', 'Interrupted', 9],
      ['never_started', 'Never started', 8], ['unknown', 'Unknown', 7]]
    const unfiltered = timeline('all', {})
    const selector = unfiltered.match(/<select[^>]*aria-label="Filter child outcome"[^>]*>(.*?)<\/select>/)?.[1]
    assert.deepEqual([...selector?.matchAll(/<option value="([^"]*)"[^>]*>/g) ?? []].map(([, value]) => value),
      ['', ...cases.map(([value]) => value)])
    const all = download(unfiltered)
    assert.deepEqual(all.events.map((event) => event.route?.childOutcome),
      ['completed', 'failed', 'interrupted', 'never_started', 'unknown', 'unknown', undefined, undefined, undefined, undefined, undefined])
    assert.equal(Object.hasOwn(all.events.find((event) => event.id === 5).route, 'childOutcome'), false)
    assert.doesNotMatch(JSON.stringify(all), new RegExp(`${attempt}|attempt[_-]?id|bogus`, 'i'))
    assert.doesNotMatch(unfiltered, new RegExp(attempt))
    for (const [childOutcome, label, id] of cases) {
      const criteria = { childOutcome, kind: 'route_admitted', revision: '7' }
      const html = timeline('routes', criteria)
      assert.match(html, /Showing 1 of 11 events/)
      assert.match(html, new RegExp(`Worker outcome: ${label}`))
      const record = download(html)
      assert.deepEqual(record.filters, { category: 'routes', ...criteria, run: '' })
      assert.equal(record.snapshot.displayed, 1)
      assert.deepEqual(record.events.map((event) => [event.id, event.route.childOutcome]), [[id, childOutcome]])
      assert.doesNotMatch(JSON.stringify(record), new RegExp(`${attempt}|attempt[_-]?id`, 'i'))
    }
    assert.deepEqual(download(timeline('all', { childOutcome: 'unknown' })).events.map((event) => event.id), [7, 6])
    assert.deepEqual(download(timeline('policy', { childOutcome: 'unknown' })).events, [])
    assert.deepEqual(download(timeline('all', { childOutcome: '__proto__' })), all)
  })

  test('real React does not fill in an incomplete routing record or expose unexpected fields', () => {
    const view = mod.normalizeOverview(overview({ events: [
      { id: 4, at: 1766200000, kind: 'route_admitted', detail: {
        role: 'scout', alias: '«redacted:sk-…»', reason: 'invalid reason text', skipped: [{ alias: 'https://example.invalid/', reason: 'inactive' }],
      } },
    ] })).overview
    const markup = render(React.createElement(mod.TimelineView, { overview: view, filter: 'all' }))
    assert.match(markup, /Route admitted/)
    assert.match(markup, /No reason recorded/)
    assert.doesNotMatch(markup, /synthetic123|example\.invalid|Skipped aliases|qwen-fast|invalid reason text/)
  })

  test('real React keeps the audit snapshot bounded and does not call malformed activity empty', () => {
    const events = Array.from({ length: 31 }, (_, index) => ({ id: 31 - index, kind: 'policy_saved', detail: { revision: 31 - index } }))
    const view = mod.normalizeOverview(overview({ events })).overview
    const markup = render(React.createElement(mod.TimelineView, { overview: view, filter: 'all' }))
    assert.match(markup, /Showing 30 of 30 events/)
    assert.match(markup, /Policy r31[\s\S]*Policy r2<\/p>/)
    assert.doesNotMatch(markup, /Policy r1<\/p>/)
    const malformed = mod.normalizeOverview(overview({ events: [null] })).overview
    const failed = render(React.createElement(mod.TimelineView, { overview: malformed, filter: 'all' }))
    assert.match(failed, /Timeline unavailable/)
    assert.doesNotMatch(failed, /Showing 0|No audit events/)
  })

  test('real React shows accepted tasks with or without a limit and does not invent a zero count', () => {
    for (const [limit, active, display, detail] of [
      [5, [{ alias: 'task-run', used: 4, limit: 5 }], '4 / 5', '4 admitted · 1 remaining · rolling 3,600s'],
      [5, [{ alias: 'task-run', used: 0, limit: 5 }], '0 / 5', '0 admitted · 5 remaining · rolling 3,600s'],
      [0, [{ alias: 'task-run', used: 4, limit: 0 }], '4', '4 admitted · no admission ceiling · rolling 3,600s'],
      [5, [{ alias: 'task-run', used: -1, limit: 5 }], '—', 'Admission count unavailable'],
      [5, [], '—', 'Admission count unavailable'],
    ]) {
      const configured = policy({ aliases: { 'task-run': alias({ request_limit: limit }) }, roles: { scout: ['task-run'] } })
      const { ok, overview: view } = mod.normalizeOverview(overview({ policy: configured, active }))
      assert.equal(ok, true)
      const markup = render(React.createElement(mod.OverviewView, { overview: view }))
      assert.ok(markup.includes(`title="${detail}">${display}</span></td>`), `expected accepted count ${display}: ${detail}`)
    }
  })

  test('real React marks activity unavailable instead of rendering empty activity', () => {
    const requested = policy({ enabled: true })
    const view = mod.policyOnlyOverview(4, requested, 'Stored audit event is invalid.')
    assert.ok(view)
    const errors = []
    const original = console.error
    console.error = (...args) => errors.push(args.map(String).join(' '))
    try {
      const overviewMarkup = render(React.createElement(mod.OverviewView, { overview: view }))
      assert.match(overviewMarkup, /Activity unavailable/)
      assert.match(overviewMarkup, /Stored audit event is invalid\./)
      assert.match(overviewMarkup, />Orchestra checks<\/h2>/)
      assert.match(overviewMarkup, /qwen-fast/)
      assert.doesNotMatch(overviewMarkup, /No workflow runs in this profile\./)
      assert.doesNotMatch(overviewMarkup, /No policy or routing activity recorded yet\./)
      assert.doesNotMatch(overviewMarkup, /Workflow catalog is not loaded yet\./)
      assert.doesNotMatch(overviewMarkup, /No roles configured\./)
      const state = mod.reducer(mod.initialState(), { type: 'load/ok', overview: view })
      assert.equal(state.overview.activityAvailable, false)
      const settingsMarkup = render(React.createElement(mod.SettingsView, {
        state, dispatch: () => {}, saveNow: () => {}, refreshNow: () => {},
      }))
      assert.match(settingsMarkup, /Matches server/)
      assert.equal(errors.length, 0, errors.join('\n'))
    } finally {
      console.error = original
    }
  })

  test('Max parallel displays the Hermes session limit without a policy input', () => {
    const delegation = { max_concurrent_children: 27, session_slots: true }
    const loaded = mod.normalizeOverview(overview({ delegation }))
    assert.equal(loaded.ok, true, loaded.error)
    assert.deepEqual(loaded.overview.delegation, delegation)
    const state = mod.reducer(mod.initialState(), { type: 'load/ok', overview: loaded.overview })
    const view = render(React.createElement(mod.OverviewView, { overview: state.overview }))
    assert.match(view, />Max parallel<[^>]*><[^>]*>27</)
    const settings = render(React.createElement(mod.SettingsView, { state }))
    assert.match(settings, /<output[^>]*aria-label="Max parallel"[^>]*>27<\/output>/)
    assert.doesNotMatch(settings, /<input[^>]*aria-describedby="orchestra-task-cap-help"/)
    assert.match(settings, /Hermes delegation settings/)
    assert.equal(mod.reducer(state, { type: 'draft/number', key: 'max_parallel', text: '3' }), state)
    const next = mod.normalizePolicyReadback({ ok: true, policy: policy(), revision: 4,
      delegation: { max_concurrent_children: 28, session_slots: true } })
    const policyOnly = mod.policyOnlyOverview(next.revision, next.policy, undefined, null, next.delegation)
    const refreshed = mod.reducer(state, { type: 'snapshot/ok', overview: policyOnly })
    assert.equal(refreshed.overview.delegation.max_concurrent_children, 28)
    assert.equal(refreshed.overview.policy.max_parallel, 4)
    const newCapacity = mod.policyOnlyOverview(3, state.overview.policy, undefined, null, next.delegation)
    const unchangedPolicy = mod.reducer(state, { type: 'snapshot/ok', overview: newCapacity })
    assert.equal(unchangedPolicy.overview.delegation.max_concurrent_children, 28)
    assert.equal(unchangedPolicy.overview.activityAvailable, true)
  })

  test('provider guard controls are independent of each other and of the Hermes session cap', () => {
    const delegation = { max_concurrent_children: 27, session_slots: true }
    const loaded = mod.normalizeOverview(overview({ delegation }))
    let state = mod.reducer(mod.initialState(), { type: 'load/ok', overview: loaded.overview })
    const settings = () => render(React.createElement(mod.SettingsView, { state }))
    const set = (field, value) => { state = mod.reducer(state, { type: 'draft/provider-guard', field, value }) }
    const health = (supported) => {
      state = mod.reducer(state, { type: 'provider-health/result', observation: { supported, revision: null, provider: null, status: 'unknown' } })
    }
    health(false)
    assert.match(settings(), /Provider guard is not supported/)
    assert.match(settings(), /<h2[^>]*>Local Provider Guard<\/h2>/)
    assert.doesNotMatch(settings(), /aria-label="(?:Check availability|Limit distinct models)"/)
    health(true)
    const field = (label) => settings().match(new RegExp(`<input[^>]*aria-label="${label}"[^>]*>`))?.[0]
    assert.match(field('Hermes provider'), /width:min\(100%, 8rem\)/)
    const row = settings().match(/<div style="[^"]*display:flex;[^"]*flex-wrap:wrap[^"]*" role="group" aria-label="Provider limits">([^]*?)<\/div>/)?.[1]
    assert.ok(row, 'the provider limits share a responsive row')
    for (const label of ['Check availability', 'Limit distinct models', 'Provider model limit']) {
      assert.ok(row.includes(`aria-label="${label}"`))
    }
    assert.match(field('Provider model limit'), /value="1"/)
    assert.match(settings(), /<output[^>]*aria-label="Max parallel"[^>]*>27<\/output>/)
    assert.equal(state.dirty, false)
    assert.equal(Object.hasOwn(state.draft, 'provider_guard'), false)
    set('provider', 'custom:my-local')
    for (const [check, limit] of [[false, false], [true, false], [false, true], [true, true]]) {
      set('check_availability', check)
      set('limit_enabled', limit)
      assert.equal(field('Check availability').includes('checked=""'), check)
      assert.equal(field('Limit distinct models').includes('checked=""'), limit)
      assert.equal(field('Provider model limit').includes('disabled=""'), !limit)
    }
    for (const invalid of ['', '0', '-1', '1.5', '1e3', '1000001']) {
      set('limit', invalid)
      assert.match(settings(), /Provider model limit must be a whole number/)
      assert.equal(mod.canSave(state), false)
    }
    set('limit', '8')
    assert.deepEqual(state.draft.provider_guard, { provider: 'custom:my-local', check_availability: true, limit_enabled: true, limit: 8 })
    assert.equal(mod.canSave(state), true)
    set('provider', 'https://local.test')
    assert.match(settings(), /canonical Hermes provider/)
    assert.equal(mod.canSave(state), false)
  })

  test('confirmed Offline is gray and disabled only on matching rows, and recovery restores both states', () => {
    const configured = policy({ provider_guard: { provider: 'custom:local', check_availability: true }, aliases: {
      fast: alias(), smart: alias({ model: 'qwen-smart', enabled: false }), other: alias({ provider: 'custom:other' }),
    } })
    const loaded = mod.normalizeOverview(overview({ policy: configured }))
    let state = mod.reducer(mod.initialState(), { type: 'load/ok', overview: loaded.overview })
    const observation = { supported: true, revision: 3, provider: 'custom:local', status: 'offline' }
    const health = (value) => { state = mod.reducer(state, { type: 'provider-health/result', observation: value }) }
    const settings = () => render(React.createElement(mod.SettingsView, { state }))
    const view = () => render(React.createElement(mod.OverviewView, { overview: state.overview, providerHealth: state.providerHealth }))
    const status = (name, label) => settings().match(new RegExp(`<button[^>]*aria-label="${name} status: ${label}"[^>]*>`))?.[0]
    const baseline = () => {
      assert.ok(status('fast', 'enabled'))
      assert.ok(status('smart', 'disabled'))
      assert.doesNotMatch(view(), />Offline</)
    }
    for (const override of [{ revision: 2 }, { revision: 4 }, { provider: 'custom:other' }, { provider: null }, { status: 'unknown' }]) {
      health({ ...observation, ...override })
      baseline()
    }
    health(observation)
    for (const name of ['fast', 'smart']) {
      const button = status(name, 'Offline')
      assert.match(button, /disabled=""/)
      assert.match(button, /color:var\(--muted-foreground, #9ca3af\)/)
    }
    assert.ok(status('other', 'enabled'))
    assert.match(view(), />Offline</)
    assert.equal(state.dirty, false)
    assert.equal(state.draft.aliases.fast.enabled, true)
    assert.equal(state.draft.aliases.smart.enabled, false)
    const verified = state
    state = mod.reducer(state, { type: 'save/unverified', revision: 4, error: 'No readback' })
    baseline()
    state = verified
    health({ ...observation, status: 'online' })
    baseline()
    assert.equal(state.overview.revision, 3)
  })

  test('a current backend without the slot overlay does not present a timed quota as worker slots', () => {
    const loaded = mod.normalizeOverview(overview({ delegation: { max_concurrent_children: 19, session_slots: false } }))
    assert.equal(loaded.ok, true, loaded.error)
    const state = mod.reducer(mod.initialState(), { type: 'load/ok', overview: loaded.overview })
    const settings = render(React.createElement(mod.SettingsView, { state }))
    assert.match(settings, /<output[^>]*aria-label="Max parallel"[^>]*>19<\/output>/)
    const field = settings.match(/<input[^>]*aria-label="fast parallel"[^>]*>/)?.[0]
    assert.match(field, /disabled=""/)
    assert.match(field, /value="—"/)
    assert.match(field, /requires? a Hermes host with session slots/)
    assert.equal(state.overview.policy.aliases.fast.request_limit, 5)
  })

  test('a legacy backend without delegation readback keeps its per-call cap', () => {
    const state = loadedState()
    const view = render(React.createElement(mod.OverviewView, { overview: state.overview }))
    assert.match(view, />Max parallel</)
    const settings = (s) => render(React.createElement(mod.SettingsView, { state: s }))
    const clean = settings(state)
    assert.match(clean, />Max parallel<\/span><input[^>]*aria-describedby="orchestra-task-cap-help"/)
    assert.match(clean, /id="orchestra-task-cap-help"[^>]*>Caps how many assignments Orchestra can route per call\. Hermes controls how many subagents run at once\./)
    const draft = mod.reducer(state, { type: 'draft/number', key: 'max_parallel', text: '3' })
    const edited = settings(draft)
    assert.match(edited, /aria-describedby="orchestra-task-cap-help orchestra-committed-max-parallel"/)
    assert.match(edited, /id="orchestra-committed-max-parallel"[^>]*>Saved: 4 \(revision 3\)</)
    const invalid = mod.reducer(state, { type: 'draft/number', key: 'max_parallel', text: '13' })
    assert.match(settings(invalid), />Max parallel must be a whole number from 1 to 12\.</)
  })

  test('workflow catalog distinguishes Required, On demand, and Off from exact saved policy', () => {
    const artifact = { id: 'artifact', title: 'Artifact review', checks: [
      'review_scope_defined', 'artifact_identified', 'requirements_checked', 'disposition_recorded',
    ] }
    for (const mode of ['required', 'on_demand', 'off']) {
      const fixture = overview()
      fixture.workflows = [...fixture.workflows, artifact]
      fixture.policy.review = { mode, primary_alias: null, fallback_alias: null, required_workflows: ['artifact'] }
      fixture.workflow_engine_passed = false
      fixture.routing_check = { status: 'simulated', sampled: 2, selected: 1 }
      const { overview: view } = mod.normalizeOverview(fixture)
      const markup = render(React.createElement(mod.OverviewView, { overview: view }))
      assert.match(markup, /Local smoke failed/)
      assert.match(markup, /1\/2 sampled aliases accepted/)
      const table = markup.match(/<table[^>]*aria-label="Workflow catalog"[\s\S]*?<\/table>/)?.[0]
      const rows = [...table.matchAll(/<tr[\s\S]*?<\/tr>/g)].map(match => match[0])
      assert.match(rows.find(row => row.includes('Artifact review')), new RegExp(`>${{ required: 'Required', on_demand: 'On demand', off: 'Off' }[mode]}<`))
      assert.match(rows.find(row => row.includes('Feature')), new RegExp(`>${mode === 'off' ? 'Off' : 'On demand'}<`))
    }
  })

  test('policy change audit and tracked child outcomes render with bounded evidence', () => {
    const outcomes = [
      { alias: 'fast', tracked: 3, pending: 1, completed: 1, failed: 1, interrupted: 0, never_started: 0 },
      { alias: 'smart', tracked: 2, pending: 1, completed: 0, failed: 0, interrupted: 0, never_started: 0 },
      { alias: 'Bad Name', tracked: 1, pending: 1, completed: 0, failed: 0, interrupted: 0, never_started: 0 },
    ]
    const events = [
      { id: 12, at: 1766200000, kind: 'policy_saved', detail: { revision: 4, changes: {
        enabled: [false, true], max_parallel: [4, 5],
        aliases: { added: ['primary'], added_total: 1, removed: ['beta'], removed_total: 1,
          changed: [{ name: 'fast', fields: ['intelligence', 'speed', 'unknown_field'] }], changed_total: 1 },
        roles: { scout: { from: ['fast'], to: ['fast', 'primary'] } },
        alias_order: { from: ['fast', 'smart'], to: ['smart', 'fast'], total: 2 },
      } } },
      { id: 11, at: 1766190000, kind: 'policy_saved', detail: { revision: 3 } },
    ]
    const normalized = mod.normalizeOverview(overview({ outcomes, events }))
    assert.equal(normalized.ok, true)
    assert.deepEqual(normalized.overview.outcomes.map(({ alias }) => alias), ['fast'])
    assert.equal(mod.outcomeAllowance(normalized.overview.outcomes[0]), '3 tracked · 1 completed · 1 failed · 1 pending')
    assert.equal(mod.outcomeAllowance(undefined), 'No tracked outcome')
    const over = render(React.createElement(mod.OverviewView, { overview: normalized.overview }))
    const table = over.match(/<table[^>]*aria-label="Alias activity"[\s\S]*?<\/table>/)?.[0]
    assert.ok(table)
    assert.deepEqual([...table.matchAll(/<th[^>]*>([^<]+)<\/th>/g)].map(match => match[1]),
      ['Alias', 'Provider / model', 'Status', 'Accepted', 'Outcomes'])
    assert.match(table, /<td[^>]*white-space:nowrap[^>]*>/)
    assert.match(table, /title="2 admitted · 3 remaining · rolling 3,600s"[^>]*>2 \/ 5</)
    assert.match(table, /title="3 tracked · 1 completed · 1 failed · 1 pending"[^>]*>1 done · 1 failed · 1 pending</)
    assert.match(table, /title="No tracked outcome"[^>]*>—</)
    assert.match(over, /Accepted counts tasks Orchestra allowed/)
    const audit = render(React.createElement(mod.TimelineView, { overview: normalized.overview }))
    assert.match(audit, /Policy changes \(7\)/)
    for (const line of ['Legacy routing field: off → on', 'Max parallel: 4 → 5', 'Added primary', 'Removed beta',
      'Changed fast: IQ, Speed', 'Role scout: fast → fast → primary',
      'Alias order: fast, smart → smart, fast']) assert.ok(audit.includes(line), line)
    assert.match(audit, /Policy r4/)
    assert.doesNotMatch(audit, /unknown_field|Policy changes \(0\)/)
    const settingsState = mod.reducer(mod.initialState(), { type: 'load/ok', overview: normalized.overview })
    const errors = []
    const originalError = console.error
    let settings
    try {
      console.error = (...args) => errors.push(args.map(String).join(' '))
      settings = render(React.createElement(mod.SettingsView, { state: settingsState, dispatch() {} }))
    } finally {
      console.error = originalError
    }
    assert.deepEqual(errors, [], 'saved revisions should render without React warnings')
    assert.match(settings, /Saved policy changes \(2\)/)
    assert.ok(settings.indexOf('Saved policy changes') > settings.indexOf('Review and save') && settings.indexOf('Saved policy changes') > settings.indexOf('</table>'),
      'saved policy changes must sit below the alias table near the bottom of Settings')
    assert.match(settings, /Policy r4[\s\S]*Legacy routing field: off → on[\s\S]*Max parallel: 4 → 5/)
    assert.match(settings, /Policy r3[\s\S]*No change details retained\./)
    assert.doesNotMatch(settings, /unknown_field/)
  })

  test('provider guard summary and active guard errors render visibly without provider values', () => {
    const events = [{ id: 12, at: 1766200000, kind: 'policy_saved', detail: { revision: 4, changes: {
      provider_guard: { provider_changed: true, check_availability: [false, true], limit_enabled: [false, true], limit: [1, 2] },
    } } }]
    const summarized = mod.normalizeOverview(overview({ events }))
    assert.equal(summarized.ok, true)
    const timeline = render(React.createElement(mod.TimelineView, { overview: summarized.overview }))
    for (const line of ['Hermes provider: changed', 'Check availability: off → on',
      'Limit distinct models: off → on', 'Provider model limit: 1 → 2']) {
      assert.ok(timeline.includes(line), line)
    }
    const summaryState = mod.reducer(mod.initialState(), { type: 'load/ok', overview: summarized.overview })
    const summarySettings = render(React.createElement(mod.SettingsView, {
      state: summaryState, dispatch() {}, saveNow() {}, refreshNow() {},
    }))
    assert.ok(summarySettings.includes('Provider model limit: 1 → 2'))

    const inactive = policy({ enabled: false, provider_guard: {
      provider: 'openrouter', check_availability: false, limit_enabled: false, limit: 1,
    } })
    const loaded = mod.normalizeOverview(overview({ policy: inactive }))
    assert.equal(loaded.ok, true)
    let state = mod.reducer(mod.initialState(), { type: 'load/ok', overview: loaded.overview })
    state = mod.reducer(state, { type: 'provider-health/result', observation: {
      supported: false, revision: null, provider: null, status: 'unknown',
    } })
    state = mod.reducer(state, { type: 'draft/json', text: mod.dumpPolicy({ ...state.draft, enabled: true }) })
    assert.equal(mod.canSave(state), true)
    let html = render(React.createElement(mod.SettingsView, {
      state, dispatch() {}, saveNow() {}, refreshNow() {},
    }))
    assert.match(html, /Provider guard is not supported/)
    assert.match(html, /<button(?![^>]*\bdisabled=)[^>]*>Save policy<\/button>/)

    const active = mod.reducer(state, { type: 'draft/json', text: JSON.stringify({
      ...state.overview.policy, enabled: true,
      provider_guard: { provider: 'openrouter', check_availability: true, limit_enabled: false, limit: 1 },
    }) })
    assert.equal(active.dirty, true)
    assert.equal(mod.canSave(active), false)
    html = render(React.createElement(mod.SettingsView, {
      state: active, dispatch() {}, saveNow() {}, refreshNow() {},
    }))
    assert.match(html, /Provider guard is not supported/)
    assert.match(html, /An active provider guard requires a canonical Hermes provider ID/)
    assert.match(html, /Saving is blocked until this is fixed\./)
    assert.match(html, /<button[^>]*disabled=""[^>]*>Save policy<\/button>/)

    const supported = mod.reducer(active, { type: 'provider-health/result', observation: {
      supported: true, revision: null, provider: null, status: 'unknown',
    } })
    html = render(React.createElement(mod.SettingsView, {
      state: supported, dispatch() {}, saveNow() {}, refreshNow() {},
    }))
    assert.match(html, /aria-label="Hermes provider"/)
    assert.match(html, /An active provider guard requires a canonical Hermes provider ID/)
    assert.match(html, /Saving is blocked until this is fixed\./)
  })

  test('Settings replaces the live routing checkbox with a per-chat command hint', () => {
    const before = loadedState()
    const html = render(React.createElement(mod.SettingsView, {
      state: before, dispatch: () => {}, saveNow: () => {}, refreshNow: () => {},
    }))
    for (const command of ['/orchestra routing on', '/orchestra routing off',
      '/orchestra routing status', '/orchestra routing reset']) {
      assert.ok(html.includes(command), command)
    }
    assert.match(html, /Chat routing is on by default; the structured workflow is off\./)
    assert.match(html, /\/orchestra routing reset returns it to on\./)
    assert.match(html, /off pauses new Orchestra delegations without switching backends or stopping running workers/)
    assert.doesNotMatch(html, /Routing enabled/)
    const ignored = mod.reducer(before, { type: 'draft/enabled', value: false })
    assert.equal(ignored.draft.enabled, true, 'the live routing setter is removed with the checkbox')
    assert.equal(ignored.dirty, false)

    const legacySummary = mod.policyChangeSummary(policy({ enabled: false }), policy({ enabled: true }))
    assert.ok(legacySummary.controls.includes('Legacy routing field: off → on'))
    assert.ok(!legacySummary.controls.some((line) => line.startsWith('Routing enabled')))
    const saved = mod.normalizeOverview(overview({ events: [{ id: 12, at: 1766200000, kind: 'policy_saved',
      detail: { revision: 4, changes: { enabled: [false, true] } } }] }))
    assert.equal(saved.ok, true)
    assert.deepEqual(saved.overview.events[0].policyChanges, ['Legacy routing field: off → on'])

    const edited = mod.reducer(before, { type: 'draft/number', key: 'max_brief_bytes', text: '13000' })
    assert.equal(edited.dirty, true)
    assert.equal(mod.canSave(edited), true)
    const editedHtml = render(React.createElement(mod.SettingsView, {
      state: edited, dispatch: () => {}, saveNow: () => {}, refreshNow: () => {},
    }))
    assert.match(editedHtml, /<button[^>]*\bdisabled=[^>]*>Save policy<\/button>/)

    const simulator = render(React.createElement(mod.RouteSimulator, {
      revision: 3, currentPolicy: policy({ enabled: false }),
    }))
    assert.match(simulator, /aria-label="Simulate routing enabled"/)
    assert.match(simulator, /Simulate routing enabled \(preview only\)/)
  })

  test('real React renders OverviewView, SettingsView, and OrchestraPanel without warnings', () => {
    const errors = []
    const original = console.error
    console.error = (...args) => errors.push(args.map(String).join(' '))
    try {
      const view = mod.normalizeOverview(overview()).overview
      const overviewMarkup = render(React.createElement(mod.OverviewView, { overview: view }))
      assert.doesNotMatch(overviewMarkup, />Model catalog<|Legacy routing field/)
      assert.match(overviewMarkup, />Orchestra checks<\/h2>/)
      assert.match(overviewMarkup, /No live worker or Judge call is made/)
      assert.match(overviewMarkup, /IQ .*? · Speed /)
      assert.match(overviewMarkup, />Alias activity<\/h2>/)
      assert.match(overviewMarkup, /qwen-fast/)
      assert.match(overviewMarkup, /approved/)
      assert.match(overviewMarkup, /4\/4 passed/)

      const loaded = loadedState()
      const dirty = mod.reducer(loaded, { type: 'draft/json', text: mod.dumpPolicy({ ...loaded.draft, enabled: false }) })
      const noop = () => {}
      const settingsMarkup = render(React.createElement(mod.SettingsView, {
        state: dirty, dispatch: noop, saveNow: noop, refreshNow: noop,
      }))
      assert.match(settingsMarkup, /Model aliases/)
      assert.match(settingsMarkup, /Alias descriptions/)
      assert.doesNotMatch(settingsMarkup, /Edits save automatically when you finish changing a value/)
      const aliasTable = settingsMarkup.match(/<table aria-label="Editable model aliases"[\s\S]*?<\/table>/)?.[0]
      assert.ok(aliasTable)
      const fastRow = aliasTable.match(/<tr data-orchestra-alias="fast">[\s\S]*?<\/tr>/)?.[0]
      assert.ok(fastRow)
      assert.match(fastRow, /aria-label="fast alias ID"/)
      assert.match(fastRow, /aria-label="fast provider"/)
      assert.match(fastRow, /aria-label="fast model"/)
      assert.match(settingsMarkup, /@container \(max-width: 560px\).*input:focus \+ \.orchestra-alias-preview \{ display: block \}/s)
      for (const [label, value] of [['fast alias ID', 'fast'], ['fast provider', 'custom:local'], ['fast model', 'qwen-fast']]) {
        const input = fastRow.match(new RegExp(`<input[^>]*aria-label="${label}"[^>]*>`))?.[0]
        assert.match(input ?? '', new RegExp(`title="${value}"`))
        assert.match(input ?? '', /width:100%/)
        assert.match(fastRow, new RegExp(`<span[^>]*class="orchestra-alias-preview"[^>]*aria-label="${label} full value"[^>]*pointer-events:none[^>]*>${value}</span>`))
      }
      assert.match(fastRow, /aria-label="fast IQ"/)
      assert.match(fastRow, /aria-label="fast speed"/)
      assert.match(fastRow, /<button[^>]*aria-label="fast status: enabled"[^>]*>enabled<\/button>/)
      assert.match(fastRow, /aria-label="fast context"/)
      assert.doesNotMatch(fastRow, /availability|Details for fast/)
      assert.match(fastRow, /aria-label="fast effort: low"[^>]*disabled=""/)
      assert.match(fastRow, /aria-label="Move fast up"[^>]*disabled=""/)
      assert.match(fastRow, /aria-label="Move fast down"/)
      assert.match(fastRow, /aria-label="Remove fast"/)
      assert.match(fastRow, /aria-label="fast parallel"/)
      assert.ok(settingsMarkup.indexOf('Alias descriptions') > settingsMarkup.indexOf('</table>'),
        'alias descriptions must follow the alias table')
      assert.doesNotMatch(aliasTable, /overflow-x\s*:\s*auto/i)
      assert.match(settingsMarkup, /aria-label="fast description"/)
      const descriptionSection = settingsMarkup.slice(settingsMarkup.indexOf('aria-label="Alias descriptions"'), settingsMarkup.indexOf('Review and save'))
      assert.doesNotMatch(descriptionSection, /IQ \d|speed \d|border-top:/)
      assert.match(descriptionSection, /text-align:right[^>]*>Tell the main model when to use each alias\./)
      assert.equal((descriptionSection.match(/grid-template-columns:clamp\(78px, 18%, 140px\) minmax\(0, 1fr\)/g) || []).length, 2)
      assert.match(aliasTable, /<tfoot><tr>[\s\S]*aria-label="New alias ID"[\s\S]*aria-label="Add alias"/)
      assert.doesNotMatch(settingsMarkup, /Role chains|Add alias to scout/)
      assert.match(settingsMarkup, /Full policy JSON/)
      assert.match(settingsMarkup, /Unsaved changes/)
      assert.match(settingsMarkup, /Save policy/)
      assert.match(settingsMarkup, /aria-label="Full policy JSON"/)

      const saving = mod.reducer(dirty, { type: 'save/start' })
      const savingMarkup = render(React.createElement(mod.SettingsView, {
        state: saving, dispatch: noop, saveNow: noop, refreshNow: noop,
      }))
      assert.match(savingMarkup, /Saving…/)
      assert.match(savingMarkup, /<textarea[^>]*readOnly=""/)
      const checkboxes = savingMarkup.match(/<input[^>]*type="checkbox"[^>]*>/g)
      assert.ok(checkboxes.length >= 3)
      assert.ok(checkboxes.every((input) => input.includes('disabled=""')))
      assert.match(savingMarkup, /<input[^>]*aria-label="fast provider"[^>]*disabled=""/)

      const unverified = mod.reducer(saving, {
        type: 'save/unverified', revision: 4, policy: policy({ enabled: false }), overview: null, error: 'readback failed',
      })
      const unverifiedMarkup = render(React.createElement(mod.SettingsView, {
        state: unverified, dispatch: noop, saveNow: noop, refreshNow: noop,
      }))
      assert.match(unverifiedMarkup, /Refresh to verify/)
      assert.match(unverifiedMarkup, /Verification required/)
      assert.match(unverifiedMarkup, /<textarea[^>]*readOnly=""/)
      assert.match(unverifiedMarkup, /<button[^>]*disabled=""[^>]*>Discard draft<\/button>/)

      const mismatch = mod.reducer(unverified, { type: 'load/ok', overview: view })
      const mismatchMarkup = render(React.createElement(mod.SettingsView, {
        state: mismatch, dispatch: noop, saveNow: noop, refreshNow: noop,
      }))
      assert.match(mismatchMarkup, /Your draft was kept/)
      assert.match(mismatchMarkup, /<textarea[^>]*readOnly=""[^>]*>[\s\S]*?&quot;enabled&quot;: false/)
      assert.match(mismatchMarkup, /<button(?![^>]*\bdisabled=)[^>]*>Discard draft<\/button>/)
      assert.match(mismatchMarkup, /<button[^>]*disabled=""[^>]*>Save policy<\/button>/)

      const panelMarkup = render(React.createElement(mod.OrchestraPanel, { ctx: { rest: async () => ({}) } }))
      assert.match(panelMarkup, /<h1[^>]*>Orchestra<\/h1>/)
      assert.match(panelMarkup, /role="tablist"/)
      assert.match(panelMarkup, /id="orchestra-panel-overview"/)
      assert.match(panelMarkup, /id="orchestra-panel-settings"/)
      assert.match(panelMarkup, /Loading Orchestra policy and activity/)
      assert.equal(errors.length, 0, errors.join('\n'))
    } finally {
      console.error = original
    }
  })

  test('Settings renders one reusable Projects directory control with the exact effective directory', (t) => {
    const warnings = t.mock.method(console, 'error', () => {})
    const root = 'C:\\Users\\orchestra-synthetic-user\\hermes workspace\\projects'
    const next = 'D:\\Orchestra Projects'
    const noop = () => {}
    const renderSettings = (state) => render(React.createElement(mod.SettingsView, {
      state, dispatch: noop, saveNow: noop, refreshNow: noop, saveProjectsNow: noop,
    }))
    let state = mod.reducer(loadedState(), { type: 'projects/load-start' })
    const loadingHtml = renderSettings(state)
    assert.match(loadingHtml, /Projects directory/)
    assert.match(loadingHtml, /<input[^>]*aria-label="Projects directory"[^>]*disabled=""/)
    assert.match(loadingHtml, /placeholder="Absolute path on the Hermes host"/)
    state = mod.reducer(state, { type: 'projects/load-ok', directory: root })
    const html = renderSettings(state)
    assert.match(html, /<h2[^>]*>Projects directory<\/h2>/)
    assert.equal((html.match(/aria-label="Projects directory"/g) || []).length, 1, 'one shared field renders once')
    const input = html.match(/<input[^>]*aria-label="Projects directory"[^>]*>/)?.[0]
    assert.ok(input)
    assert.ok(input.includes(`value="${root}"`), 'the field is prefilled from GET /projects')
    assert.match(input, /spellCheck="false"/)
    assert.match(input, /autoComplete="off"/)
    assert.match(html, /only applies to new projects/i)
    assert.match(html, /existing projects/i)
    assert.match(html, /chat workspaces/i)
    assert.match(html, /independent of routing/i)
    const effective = html.slice(html.indexOf('Effective directory'))
    assert.ok(effective.includes(root), 'shows the exact effective directory')
    assert.match(html, /<button[^>]*disabled=""[^>]*>Save projects directory<\/button>/)

    const edited = mod.reducer(state, { type: 'projects/edit', value: next })
    const editedHtml = renderSettings(edited)
    const editedInput = editedHtml.match(/<input[^>]*aria-label="Projects directory"[^>]*>/)?.[0]
    assert.ok(editedInput.includes(`value="${next}"`))
    assert.match(editedHtml, /<button(?![^>]*\bdisabled=)[^>]*>Save projects directory<\/button>/)
    const editedEffective = editedHtml.slice(editedHtml.indexOf('Effective directory'))
    assert.ok(editedEffective.includes(root), 'an unsaved draft does not replace the effective directory')

    const saving = mod.reducer(edited, { type: 'projects/save-start' })
    const savingHtml = renderSettings(saving)
    assert.match(savingHtml, /<input[^>]*aria-label="Projects directory"[^>]*disabled=""/)
    assert.match(savingHtml, /<button[^>]*disabled=""[^>]*>Saving…<\/button>/)

    const failed = mod.reducer(saving, { type: 'projects/save-fail', error: 'Projects directory must be an absolute host path.' })
    const failedHtml = renderSettings(failed)
    assert.match(failedHtml, /role="alert"[^>]*>Projects directory must be an absolute host path\./)
    const failedEffective = failedHtml.slice(failedHtml.indexOf('Effective directory'))
    assert.ok(failedEffective.includes(root), 'a refused save reports the error without changing the effective directory')

    const saved = mod.reducer(failed, { type: 'projects/save-ok', directory: next })
    const savedHtml = renderSettings(saved)
    const savedInput = savedHtml.match(/<input[^>]*aria-label="Projects directory"[^>]*>/)?.[0]
    assert.ok(savedInput.includes(`value="${next}"`))
    assert.match(savedHtml, /Saved and verified/)
    assert.match(savedHtml, /<button[^>]*disabled=""[^>]*>Save projects directory<\/button>/)

    const unloaded = mod.reducer(mod.initialState(), { type: 'projects/load-fail', error: 'Projects directory unavailable.' })
    const unloadedHtml = renderSettings(unloaded)
    assert.match(unloadedHtml, /Projects directory unavailable\./)
    assert.doesNotMatch(unloadedHtml, /Effective directory/)
    assert.ok(!unloadedHtml.includes(root), 'a failed read must not fabricate a default directory')

    const firstRun = mod.reducer(mod.initialState(), { type: 'load/ok', overview:
      mod.normalizeOverview(overview({ policy: policy({ aliases: {}, roles: {} }) })).overview })
    const firstRunHtml = renderSettings(mod.reducer(firstRun, { type: 'projects/load-ok', directory: root }))
    const firstRunInput = firstRunHtml.match(/<input[^>]*aria-label="Projects directory"[^>]*>/)?.[0]
    assert.ok(firstRunInput && firstRunInput.includes(`value="${root}"`), 'first-run setup exposes the same control')
    assert.equal((firstRunHtml.match(/aria-label="Projects directory"/g) || []).length, 1)
    assert.equal(warnings.mock.callCount(), 0, warnings.mock.calls.map((call) => call.arguments[0]).join('\n'))
  })
} else {
  test('real React renders OverviewView, SettingsView, and OrchestraPanel without warnings',
    { skip: 'React unavailable; run npm ci --prefix tests/react --ignore-scripts' }, () => {})
}