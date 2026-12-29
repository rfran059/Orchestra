"""Verify guarded Orchestra admission and worker lifetimes over loopback only."""
import argparse
from concurrent.futures import FIRST_COMPLETED, ThreadPoolExecutor, wait as wait_futures
from contextlib import ExitStack, closing
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
import logging
import os
from pathlib import Path
import socket
import sqlite3
import tempfile
from threading import Barrier, Condition, Event, Thread, local
from unittest.mock import patch
from uuid import uuid4

from engine.state import State
from scripts.bound_start_loopback_smoke import (
    CREDENTIAL_ENV, LOOPBACK, _disable_unrelated_network_probes,
)
from scripts.host_registration_smoke import copy_runtime_fixture

MODEL = 'Exact/Case'
OTHER = 'Other/Model'
THIRD = 'Third/Model'
QWEN = 'Qwen4'
NEMO = 'Nemo'
ALL_MODELS = (MODEL, OTHER, THIRD, QWEN, NEMO)
MARKER = 'PROVIDER_GUARD_LOOPBACK_OK'
DETACH = 'Hold the actual worker after the synthetic completion.'
HOLD = 'Hold this synthetic provider worker open until the fixture releases it.'


class _HoldGate:
    """Release held HTTP responses one at a time and wait for arrival."""

    def __init__(self):
        self._condition = Condition()
        self._events = []
        self._count = 0

    def before_reply(self, request):
        if HOLD not in json.dumps(request.get('messages', [])):
            return True
        with self._condition:
            event = Event()
            self._events.append(event)
            self._count += 1
            self._condition.notify_all()
        return event.wait(45)

    def wait(self, count, timeout=20):
        with self._condition:
            return self._condition.wait_for(lambda: self._count >= count, timeout)

    def release(self, count=1):
        for _ in range(count):
            with self._condition:
                if not self._events:
                    return
                event = self._events.pop(0)
            event.set()

    def release_all(self):
        with self._condition:
            events, self._events = self._events, []
        for event in events:
            event.set()


def _restrict_sockets(cleanup, ports, forbidden):
    private = local()
    socketpair, resolve = socket.socketpair, socket.getaddrinfo

    def private_pair(*args, **kwargs):
        private.pair = True  # Windows asyncio uses a private loopback socket pair.
        try:
            return socketpair(*args, **kwargs)
        finally:
            private.pair = False

    def check(host, port):
        if host != LOOPBACK or (str(port) not in ports and not getattr(private, 'pair', False)):
            forbidden.append('outside fixture')
            raise OSError('Only fixture loopback is allowed.')

    def guarded_resolve(host, port, *args, **kwargs):
        check(host, port)
        return resolve(host, port, *args, **kwargs)

    def guard_connect(connect):
        def guarded(sock, address):
            if not isinstance(address, tuple) or len(address) != 2:
                forbidden.append('outside fixture')
                raise OSError('Only fixture loopback is allowed.')
            check(*address)
            return connect(sock, address)
        return guarded

    cleanup.enter_context(patch.object(socket, 'socketpair', private_pair))
    cleanup.enter_context(patch.object(socket, 'getaddrinfo', guarded_resolve))
    for name in ('connect', 'connect_ex'):
        cleanup.enter_context(patch.object(socket.socket, name, guard_connect(getattr(socket.socket, name))))


def _exercise_slots():
    """Exercise refcounts, uncapped occupancy, hot lowering, races, and release."""
    from agent.subagents.orchestra_provider_slots import reserve_provider_slot

    selector = 'custom:slotfixture'
    a1, error = reserve_provider_slot(selector, 'ModelA', 1)
    a2, error2 = reserve_provider_slot(selector, 'ModelA', 1)
    assert a1 is not None and a2 is not None and error is None and error2 is None
    refused, error = reserve_provider_slot(selector, 'ModelB', 1)
    assert refused is None and 'distinct model' in error.lower(), (refused, error)
    a1()
    a1()  # Idempotent release cannot drop the second holder of ModelA.
    refused, error = reserve_provider_slot(selector, 'ModelB', 1)
    assert refused is None and 'distinct model' in error.lower(), (refused, error)
    a2()
    a2()
    b, error = reserve_provider_slot(selector, 'ModelB', 1)
    assert b is not None and error is None
    b()

    # Uncapped occupancy is counted when a cap is later configured or lowered.
    u1, e1 = reserve_provider_slot(selector, 'ModelC', None)
    u2, e2 = reserve_provider_slot(selector, 'ModelC', None)
    u3, e3 = reserve_provider_slot(selector, 'ModelC', 1)
    assert u1 and u2 and u3 and e1 is None and e2 is None and e3 is None
    refused, error = reserve_provider_slot(selector, 'ModelD', 1)
    assert refused is None and 'distinct model' in error.lower(), (refused, error)
    u4, error = reserve_provider_slot(selector, 'ModelE', None)
    assert u4 is not None and error is None
    refused, error = reserve_provider_slot(selector, 'ModelF', 1)
    assert refused is None and 'distinct model' in error.lower(), (refused, error)
    u4()
    u4()
    refused, error = reserve_provider_slot(selector, 'ModelF', 1)
    assert refused is None and 'distinct model' in error.lower(), (refused, error)
    u3()
    u2()
    u1()
    u1()
    f, error = reserve_provider_slot(selector, 'ModelF', 1)
    assert f is not None and error is None
    f()

    # A lock race admits exactly one distinct model at cap one.
    race = 'custom:racefixture'
    distinct_barrier = Barrier(8)

    def distinct_race(index):
        distinct_barrier.wait(10)
        return reserve_provider_slot(race, f'RaceModel{index}', 1)

    with ThreadPoolExecutor(max_workers=8) as pool:
        results = list(pool.map(distinct_race, range(8)))
    winners = [(release, error) for release, error in results if release is not None]
    assert len(winners) == 1 and all(error for release, error in results if release is None), results
    assert all('distinct model' in error.lower() for release, error in results if release is None)
    winners[0][0]()
    winners[0][0]()

    # Concurrent same-model leases all hold and conserve the refcount.
    same_barrier = Barrier(8)

    def same_race(_index):
        same_barrier.wait(10)
        return reserve_provider_slot(race, 'RaceSame', 1)

    with ThreadPoolExecutor(max_workers=8) as pool:
        same_results = list(pool.map(same_race, range(8)))
    assert all(release is not None and error is None for release, error in same_results), same_results
    other, error = reserve_provider_slot(race, 'RaceOther', 1)
    assert other is None and 'distinct model' in error.lower(), (other, error)
    for release, _error in same_results:
        release()
        release()
    other, error = reserve_provider_slot(race, 'RaceOther', 1)
    assert other is not None and error is None
    other()


def _exercise(home, isolation):
    credential = uuid4().hex
    wire, forbidden = [], []
    entered, release = Event(), Event()
    status, inventory, resident = 200, [MODEL, OTHER], True
    resident_model, status_models, before_post = MODEL, [MODEL, OTHER], None
    on_inventory = None
    primary, neighbor, basalt, dead = ('custom:' + name for name in ('guardedfixture', 'neighborfixture', 'renamed-resident', 'deadfixture'))
    basalt_direct, multi = 'custom:basalt', 'custom:multimodel'
    selectors = (primary, neighbor, basalt, dead, basalt_direct, multi)
    aliases = {
        'primary': {'provider': primary, 'model': MODEL, 'request_limit': 20},
        'primaryother': {'provider': primary, 'model': OTHER, 'request_limit': 20},
        'neighbor': {'provider': neighbor, 'model': MODEL, 'request_limit': 20},
        'basalt': {'provider': basalt, 'model': MODEL, 'request_limit': 20},
        'basaltother': {'provider': basalt, 'model': OTHER, 'request_limit': 20},
        'dead': {'provider': dead, 'model': MODEL, 'request_limit': 20},
        'multia': {'provider': multi, 'model': MODEL, 'request_limit': 20},
        'multib': {'provider': multi, 'model': OTHER, 'request_limit': 20},
        'multic': {'provider': multi, 'model': THIRD, 'request_limit': 20},
        'qwen4': {'provider': basalt_direct, 'model': QWEN, 'parallel': 4, 'request_limit': 20},
        'nemo': {'provider': basalt_direct, 'model': NEMO, 'request_limit': 20},
    }
    store = State(home / 'plugin-data/orchestra/state.sqlite3', provider_guard=True)
    store.upgrade_admission_storage()
    store.upgrade_bound_start_storage()
    store.upgrade_bound_outcome_storage()
    for session in ('guard-root', 'guard-other'):
        assert store.session_controls.read(session) == {'orchestration': False, 'gates': True, 'routing': True}
        store.session_controls.set(session, 'orchestration', True)
    revision = 0

    def identify(selector):
        return {'status': 'named', 'selector': selector} if selector in selectors else None

    def save(selector=None, *, check=False, limit=None):
        nonlocal revision
        policy = {'enabled': True, 'aliases': aliases}
        if selector:
            policy['provider_guard'] = {'provider': selector, 'check_availability': check,
                                        'limit_enabled': limit is not None, 'limit': limit or 1}
        revision, _ = store.save_policy(revision, policy, identify=identify)

    def accounting():
        with closing(sqlite3.connect(store.path.as_uri() + '?mode=ro', uri=True)) as conn:
            receipts = conn.execute('SELECT model FROM bound_start_receipts ORDER BY rowid').fetchall()
        usage = {row['alias']: row['used'] for row in store.overview(identify=identify)['active']}
        return receipts, usage

    class Handler(BaseHTTPRequestHandler):
        def reply(self, code, body, media='application/json'):
            self.send_response(code)
            self.send_header('Content-Type', media)
            self.send_header('Content-Length', str(len(body)))
            self.end_headers()
            self.wfile.write(body)

        def do_GET(self):
            authenticated = self.headers.get('Authorization') == 'Bearer ' + credential
            wire.append(('GET', self.path, authenticated))
            if not authenticated:
                self.reply(401, b'{}')
            elif self.path == '/v1/models':
                if on_inventory:
                    on_inventory()
                self.reply(status, json.dumps({'data': [{'id': m} for m in inventory]}).encode())
            elif self.path == '/v1/status':
                data = {'service': 'basalt', 'model': resident_model, 'paused': not resident,
                        'activity': {'in_flight': 0},
                        'models': [{'id': m, 'status': {'value': 'loaded'}} for m in status_models]}
                self.reply(200, json.dumps(data).encode())
            else:
                self.reply(404, b'{}')

        def do_POST(self):
            self.connection.settimeout(60)
            size = int(self.headers.get('Content-Length', 0))
            if not 0 < size <= 262144:
                return self.reply(400, b'{}')
            request = json.loads(self.rfile.read(size))
            model = request.get('model')
            authenticated = self.headers.get('Authorization') == 'Bearer ' + credential
            wire.append(('POST', self.path, authenticated, model))
            if not authenticated or self.path != '/v1/chat/completions' or model not in ALL_MODELS:
                return self.reply(400, b'{}')
            if before_post is not None and not before_post(request):
                return self.reply(408, b'{}')
            chunks = [{'delta': {'role': 'assistant', 'content': MARKER}, 'finish_reason': None},
                      {'delta': {}, 'finish_reason': 'stop'}]
            body = ''.join('data: ' + json.dumps({'id': 'guard-fixture', 'object': 'chat.completion.chunk',
                                                  'created': 1, 'model': model,
                                                  'choices': [{'index': 0, **part}]}) + '\n\n' for part in chunks)
            self.reply(200, (body + 'data: [DONE]\n\n').encode(), 'text/event-stream')

        def log_message(self, *_args):
            pass

    with ExitStack() as cleanup:
        server = cleanup.enter_context(ThreadingHTTPServer((LOOPBACK, 0), Handler))
        engine = cleanup.enter_context(ThreadingHTTPServer((LOOPBACK, 0), Handler))
        dead_socket = cleanup.enter_context(socket.socket())
        dead_socket.bind((LOOPBACK, 0))
        offline_port = dead_socket.getsockname()[1]
        port = server.server_port
        for endpoint in (server, engine):
            thread = Thread(target=endpoint.serve_forever, kwargs={'poll_interval': .02}, daemon=True)
            thread.start()
            cleanup.callback(thread.join, 5)
            cleanup.callback(endpoint.shutdown)
        _restrict_sockets(cleanup, {str(port), str(offline_port), str(engine.server_port)}, forbidden)
        _disable_unrelated_network_probes(cleanup)
        os.environ[CREDENTIAL_ENV] = credential
        cleanup.callback(os.environ.pop, CREDENTIAL_ENV, None)
        config = (f'plugins:\n  enabled: [orchestra]\n  isolation: {isolation}\n'
                  'delegation:\n  backend: orchestra\n  max_concurrent_children: 5\n  max_spawn_depth: 3\n'
                  '  backends:\n    orchestra:\n      admission_protocol: bound-start-v1\n'
                  '      observe_bound_child_outcomes: true\n'
                  f"      resident_engines:\n        'http://{LOOPBACK}:{engine.server_port}': basalt\nproviders:\n")
        for selector in selectors:
            endpoint_port = {dead: offline_port, basalt: engine.server_port, basalt_direct: engine.server_port}.get(selector, port)
            config += (f'  {selector.split(":", 1)[1]}:\n    base_url: http://{LOOPBACK}:{endpoint_port}/v1\n'
                       f'    key_env: {CREDENTIAL_ENV}\n')
        (home / 'config.yaml').write_text(config, encoding='utf-8')
        from agent.deadline import poll_until
        from agent.subagents import spawn
        from agent.subagents.child_run import _ChildRun
        from hermes_cli.plugins import discover_plugins, get_plugin_manager
        from run_agent import AIAgent

        _exercise_slots()

        discover_plugins()
        host = get_plugin_manager()._running_plugin_host()
        if host is not None:
            cleanup.callback(host.shutdown)
        if isolation == 'host':
            assert host is not None and host.pid != os.getpid()
        else:
            assert host is None

        def parent(session):
            agent = AIAgent(model=MODEL, api_key=credential, base_url=f'http://{LOOPBACK}:{port}/v1',
                            provider='custom', api_mode='chat_completions', max_iterations=5, platform='cli',
                            enabled_toolsets=[], quiet_mode=True, skip_context_files=True, skip_memory=True,
                            skip_background_review=True, session_id=session)
            agent.requested_provider = neighbor
            cleanup.callback(agent.close)
            return agent

        root, other = parent('guard-root'), parent('guard-other')

        def delegate(alias, caller=root, goal='Return only the fixture marker.'):
            result = json.loads(spawn.delegate_task(parent_agent=caller, tasks=[{'goal': goal, 'alias': alias}]))
            return result['results'][0] if 'results' in result else result

        models, basalt_status = ('GET', '/v1/models', True), ('GET', '/v1/status', True)
        post = ('POST', '/v1/chat/completions', True, MODEL)

        def refuse(alias, text, requests=(), *, caller=root):
            before, offset = accounting(), len(wire)
            result = delegate(alias, caller)
            assert text in result.get('error', '').lower(), result
            assert wire[offset:] == list(requests) and accounting() == before, (wire[offset:], accounting(), before)

        def complete(alias, requests, *, caller=root):
            offset = len(wire)
            result = delegate(alias, caller)
            assert result.get('summary') == MARKER, result
            assert wire[offset:] == list(requests), wire[offset:]

        def wait_first(futures, timeout=20):
            done, _ = wait_futures(futures, timeout=timeout, return_when=FIRST_COMPLETED)
            assert done, 'No held worker exited'
            return done

        def wait_all(futures, timeout=20):
            done, pending = wait_futures(futures, timeout=timeout)
            assert not pending, 'Held worker did not exit'
            for future in done:
                assert future.result()['summary'] == MARKER, future.result()
            return done

        save(primary, check=True)
        status = 503
        refuse('primary', 'unknown', [models])
        status, inventory = 200, [MODEL.lower()]
        refuse('primary', 'exact model', [models])
        inventory = [MODEL, OTHER]
        complete('primary', [models, post])
        save(dead, check=True)
        refuse('dead', 'offline')

        # The listing response races a real revision change: commit refuses the stale proposal.
        save(primary, check=True, limit=1)
        on_inventory = lambda: save(primary, limit=1)
        before, offset = accounting(), len(wire)
        stale = delegate('primary')
        assert stale.get('error') and wire[offset:] == [models] and accounting() == before, stale
        on_inventory = None
        complete('primary', [post])
        with patch.object(spawn, '_build_child_preserving_parent_tools', side_effect=ValueError('fixture construction refusal')):
            refuse('primary', 'fixture construction refusal')
        complete('primary', [post])

        # The parent leaves while an originally unguarded worker is still unwinding.
        save()
        conversation, wait = AIAgent.run_conversation, _ChildRun.wait_liveness_aware

        def tail(agent, *args, **kwargs):
            result = conversation(agent, *args, **kwargs)
            if DETACH in str(kwargs.get('user_message', '')):
                entered.set()
                assert release.wait(25)
            return result

        def abandon(run, settled, timeout):
            if run.goal == DETACH:
                assert entered.wait(12)
            else:
                return wait(run, settled, timeout)

        with patch.object(AIAgent, 'run_conversation', tail), patch.object(_ChildRun, 'wait_liveness_aware', abandon):
            try:
                assert delegate('primary', goal=DETACH)['status'] == 'timeout'
                save(primary, limit=1)
                refuse('primaryother', 'distinct model', caller=other)
                complete('primary', [post], caller=other)  # Same model: distinct-model cap does not count workers.
                complete('neighbor', [post], caller=other)  # Same endpoint and model, different selector.
                save(primary, limit=2)
                complete('primaryother', [('POST', '/v1/chat/completions', True, OTHER)], caller=other)
                save(primary, limit=1)
                refuse('primaryother', 'distinct model', caller=other)
            finally:
                release.set()

            def reenter():
                result = delegate('primaryother', other)
                if result.get('summary') == MARKER:
                    return True
                assert 'distinct model' in result.get('error', '').lower(), result
                return False
            offset = len(wire)
            assert poll_until(reenter, 8, .1)
            assert wire[offset:] == [('POST', '/v1/chat/completions', True, OTHER)], wire[offset:]

        save(basalt, check=True, limit=1)
        complete('basalt', [models, basalt_status, post])
        resident = False
        refuse('basalt', 'paused', [models, basalt_status])
        resident = True
        complete('basaltother', [models, basalt_status, ('POST', '/v1/chat/completions', True, OTHER)])
        complete('basalt', [models, basalt_status, post])
        save(basalt, limit=1)
        resident = False
        refuse('basalt', 'paused', [basalt_status])

        # A synthetic multi-model provider with a cap above one admits two exact models,
        # refuses a third until one exits, and does not depend on resident-engine identity.
        inventory[:] = [MODEL, OTHER, THIRD]
        save(multi, check=True, limit=2)
        gate = _HoldGate()
        before_post = gate.before_reply
        offset = len(wire)
        before = accounting()
        with ThreadPoolExecutor(max_workers=2) as workers:
            futures = [workers.submit(delegate, 'multia', root, HOLD),
                       workers.submit(delegate, 'multib', root, HOLD)]
            try:
                assert gate.wait(2), 'Two distinct models were not admitted together'
                admitted = wire[offset:]
                assert sorted((row[0], row[-1] if row[0] == 'POST' else None) for row in admitted) == [
                    ('GET', None), ('GET', None), ('POST', MODEL), ('POST', OTHER)], admitted
                receipts, usage = accounting()
                assert [row[0] for row in receipts[len(before[0]):]] in ([MODEL, OTHER], [OTHER, MODEL]), receipts
                assert usage.get('multia') == 1 and usage.get('multib') == 1, usage
                refuse('multic', 'distinct model', [models], caller=root)
                gate.release(1)
                assert wait_first(futures), 'One held multi-model worker did not exit'
                complete('multic', [models, ('POST', '/v1/chat/completions', True, THIRD)], caller=root)
            finally:
                gate.release_all()
                before_post = None
            wait_all(futures)

        # Four same-model Qwen workers fit the distinct-model cap, the fifth alias worker
        # is refused by alias capacity, and Nemo is refused until the last Qwen exits.
        inventory[:] = [QWEN, NEMO]
        resident_model, status_models = QWEN, [QWEN, NEMO]
        resident = True
        save(basalt_direct, check=True, limit=1)
        gate = _HoldGate()
        before_post = gate.before_reply
        offset = len(wire)
        before_receipts, before_usage = accounting()
        with ThreadPoolExecutor(max_workers=4) as workers:
            qwen_futures = [workers.submit(delegate, 'qwen4', root, HOLD) for _ in range(4)]
            try:
                assert gate.wait(4), 'Four Qwen4 workers were not admitted together'
                admitted = wire[offset:]
                assert admitted.count(models) == 4 and admitted.count(basalt_status) == 4, admitted
                assert admitted.count(('POST', '/v1/chat/completions', True, QWEN)) == 4, admitted
                receipts, usage = accounting()
                assert [row[0] for row in receipts[len(before_receipts):]] == [QWEN] * 4, receipts
                assert usage.get('qwen4', 0) == before_usage.get('qwen4', 0) + 4, usage
                refuse('qwen4', 'alias', caller=root)
                refuse('nemo', 'distinct model', [models], caller=root)
                save(basalt_direct, check=True, limit=2)
                refuse('nemo', 'another model', [models], caller=root)
                save(basalt_direct, check=True, limit=1)
                refuse('nemo', 'distinct model', [models], caller=root)
                gate.release(1)
                assert wait_first(qwen_futures), 'One Qwen4 worker did not exit'
                refuse('nemo', 'distinct model', [models], caller=root)
            finally:
                gate.release_all()
                before_post = None
            wait_all(qwen_futures)
        complete('nemo', [models, basalt_status, ('POST', '/v1/chat/completions', True, NEMO)], caller=root)
        assert not forbidden, forbidden
    print(f'PASS {isolation}: distinct-model leases, refcount/race/hot-lowering/idempotent release, '
          'readiness states, independent selector caps, timeout retention, alias capacity, '
          '4-Qwen Basalt refusal/release, generic multi-model cap above one')


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--isolation', choices=('in_process', 'host'), required=True)
    args = parser.parse_args()
    if (not __debug__ or os.environ.get('ORCHESTRA_HOST_SMOKE') != '1' or CREDENTIAL_ENV in os.environ
            or Path(os.environ.get('HERMES_HOME', '')).resolve() != Path(tempfile.gettempdir()).resolve()):
        parser.error('Use scripts/verify.py with an isolated --host-source checkout.')
    # The outer fixture cleans up after this process releases its SQLite and log handles.
    home = Path(tempfile.mkdtemp(prefix='orchestra-provider-guard-')).resolve()
    os.environ['HERMES_HOME'] = str(home)
    copy_runtime_fixture(home)
    os.chdir(home)
    try:
        _exercise(home, args.isolation)
    finally:
        logging.shutdown()


if __name__ == '__main__':
    main()
