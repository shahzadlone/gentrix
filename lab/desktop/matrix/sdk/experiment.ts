import assert from 'node:assert/strict';
import { SurfaceHost, binding, type View, type Resource } from './surface.ts';
import { Roam } from './roam.ts';
import { isRouteKey, readHostMessage, readPageMessage } from './spec/schemas.ts';
import { VERSION } from './spec/wire.ts';
import transcripts from './sessions.json';

async function gents() {
  const checks: string[] = [];
  const sessions = transcripts.map(([title, prompt, response], i) => ({
    resource: { place: 'studio', namespace: 'bay-4', installation: 'gents-fixture',
      sessionId: `fixture-${i}`, generation: 1 },
    title, prompt, response,
  }));
  const [first, second] = sessions;
  const view: View = { actor: 'local', device: 'laptop', view: 'left', origin: 'app://chat' };
  const target: Resource = first.resource;
  const allowed = new Set(['local', 'other', 'guest']);
  const index = new Map(sessions.map(s => [binding(s.resource), s]));
  let signal: AbortSignal | undefined;
  const host = new SurfaceHost((who, where) => {
    if (who.origin !== view.origin || !allowed.has(who.actor) || !index.has(binding(where))) return;
    return who.actor === 'guest' ? 'read' : 'draft';
  }, async (where, request) => {
    signal = request;
    const { title, prompt, response } = index.get(binding(where))!;
    return { sessionId: where.sessionId, title, prompt, response };
  });
  assert.throws(() => host.attach(view, target, 2), /incompatible/);
  for (const field of Object.keys(target)) {
    assert.throws(() => host.attach(view, { ...target, [field]: 'changed' }, 1), /forbidden/);
  }
  for (const field of ['origin', 'actor']) {
    assert.throws(() => host.attach({ ...view, [field]: 'changed' }, target, 1), /forbidden/);
  }
  checks.push('Version, actor, origin and all five resource identifiers checked');
  const left = host.attach(view, target, 1);
  const right = host.attach({ ...view, view: 'right' }, second.resource, 1);
  const a = await left.channel.read();
  const b = await right.channel.read();
  assert.deepEqual([a, b].map(({ data }) => [data.title, data.prompt, data.response]), transcripts);
  assert.equal(a.data.sessionId, target.sessionId);
  assert.equal(b.data.sessionId, second.resource.sessionId);
  assert.deepEqual(left.channel.describe().actions, ['session.read', 'draft.save']);
  checks.push('Two scoped projections from the shared Gents transcripts; no submit action');

  const text = 'a\u0308 • 你好\nline 2';
  const edit = { writer: left.claim(), operationId: 'edit-1', revision: 0, text };
  const peer = host.attach({ ...view, view: 'peer' }, target, 1);
  assert.throws(peer.claim, /busy/);
  assert.throws(() => peer.channel.save(edit), /stale_writer/);
  const other = { ...edit, writer: right.claim(), operationId: 'edit-2', text: 'other draft' };
  assert.equal(right.channel.save(other), 1);
  assert.equal(left.channel.save(edit), 1);
  assert.equal((await right.channel.read()).draft!.text, other.text);
  checks.push('One writer per binding, two independent drafts, no borrowed writer');

  const reader = host.attach({ ...view, view: 'read', actor: 'guest' }, target, 1);
  assert.deepEqual(reader.channel.describe().actions, ['session.read']);
  assert.equal((await reader.channel.read()).draft, undefined);
  assert.throws(reader.claim, /read_only/);
  assert.throws(() => reader.channel.save(edit), /read_only/);
  checks.push('Read grant cannot see drafts, acquire input or edit');
  assert.equal(left.channel.save(edit), 1);
  assert.throws(() => left.channel.save({ ...edit, text: 'changed' }), /operation_conflict/);
  assert.throws(() => left.channel.save({ ...edit, operationId: 'lost', text: 'conflict' }), /draft_conflict/);
  assert.throws(() => left.channel.save({ ...edit, revision: 1, operationId: 'long', text: '界'.repeat(2731) }), /too_large/);
  assert.throws(() => left.channel.save(Object.assign({ sessionId: 'fixture-1' }, edit)), /invalid/);
  assert.deepEqual((await left.channel.read()).draft, { text, revision: 1 });
  checks.push('Idempotent acknowledgement; operation, revision, selector and UTF-8 size conflicts');

  const late = left.channel.read();
  left.park();
  assert(signal!.aborted);
  await assert.rejects(late, /detached/);
  assert.throws(() => left.channel.save(edit), /detached/);
  const transfer = peer.claim();
  assert.throws(() => peer.channel.save(edit), /stale_writer/);
  assert.equal(peer.channel.save({ writer: transfer, operationId: 'edit-3', revision: 1, text: `${text}!` }), 2);
  peer.park();
  checks.push('Park cancels read, drops late reply and fences old writer on transfer');

  for (const owner of [{ actor: 'other' }, { device: 'phone' }]) {
    const distinct = host.attach({ ...view, ...owner }, target, 1);
    assert.equal((await distinct.channel.read()).draft!.text, '');
    distinct.park();
  }
  const resumed = host.attach(view, target, 1);
  assert.notEqual(resumed.claim(), edit.writer);
  assert.deepEqual((await resumed.channel.read()).draft, { text: `${text}!`, revision: 2 });
  const superseded = resumed.channel.read();
  const moved = host.attach(view, second.resource, 1);
  await assert.rejects(superseded, /detached/);
  assert.equal((await moved.channel.read()).draft!.text, other.text);
  checks.push('Exact Unicode resume, actor/device isolation and replacement of a pending view');

  const pending = moved.channel.read();
  allowed.delete(view.actor);
  await assert.rejects(pending, /revoked/);
  host.revoke(view.actor);
  assert.throws(() => right.channel.save(other), /detached/);
  assert.throws(() => host.attach(view, target, 1), /forbidden/);
  assert.equal((await reader.channel.read()).data.sessionId, target.sessionId);
  allowed.add(view.actor);
  assert.throws(() => moved.channel.describe(), /detached/);
  const fresh = host.attach(view, second.resource, 1);
  assert.notEqual(fresh.claim(), other.writer);
  assert.equal((await fresh.channel.read()).draft!.text, other.text);
  checks.push('Revoke across views, recheck on reply, reauthorize without reviving old grants');
  return { sessions: sessions.length, checks };
}

async function protocol() {
  const cases = await Bun.file('spec/fixture/conformance.json').json();
  assert.equal(cases.version, VERSION);
  for (const c of cases.pageMessages) assert.equal(readPageMessage(c.message).kind, c.expect, c.name);
  for (const c of cases.hostMessages) assert.equal(readHostMessage(c.message).kind, c.expect, c.name);
  for (const c of cases.routeKeys) assert.equal(isRouteKey(c.key), c.own);
  let traces = 0;
  for (const trace of cases.traces) {
    // Only the cross-origin core: no native app commit or signIn capability.
    if (trace.hosts !== 'any' ||
        trace.steps.some((s: { event: { message?: { kind: string } } }) => s.event.message?.kind === 'signedOut')) continue;
    const host = new Roam();
    for (const { event, sends, covered } of trace.steps) {
      const out = event.kind === 'page' ? host.take(event.message) : host.inset(20, false);
      assert.equal(host.covered, covered, trace.name);
      if (out) assert.equal(readHostMessage(out).kind, 'take', trace.name);
      assert.deepEqual(out ? [{ kind: out.kind, sequence: 'sequence' in out && out.sequence }] : [], sends, trace.name);
    }
    traces++;
  }
  assert.equal(traces, 9);
  const checks = [`${traces} upstream framed handshake traces including foreign, stale, pending and bye`];
  const host = new Roam();
  const hello = { kind: 'hello', appearance: 'system', version: VERSION };
  const reply = host.take(hello);
  assert(reply?.kind === 'hello');
  assert.deepEqual(reply.capabilities, ['route']);
  assert.equal(host.navigate('/session'), undefined);
  const changed = host.inset(44, true);
  assert(changed?.kind === 'hello');
  for (const sequence of [1, 3]) {
    host.take({ kind: 'ready', version: VERSION, sequence });
    assert(host.covered);
  }
  host.take({ kind: 'ready', version: VERSION, sequence: 2 });
  assert(!host.covered);
  for (const key of ['//outside.invalid', '/%2e%2e/a', '/bad\\path', '/bad#fragment']) {
    assert.equal(host.navigate(key), undefined);
    host.take({ kind: 'route', version: VERSION, key, title: 'route', entry: 'push' });
    assert.equal(host.route, undefined);
  }
  assert.equal(host.navigate('/' + 'é'.repeat(342)), undefined);
  for (const message of [
    { kind: 'signedOut', sequence: 2 }, { kind: 'drag', files: [{ file: 'a', name: 'x' }] },
    { kind: 'session.send' }, { kind: 'pointer', ask: 1, sequence: 2, control: null },
  ]) {
    assert.equal(host.take({ ...message, version: VERSION }), undefined);
    assert(!host.covered);
  }
  host.leave();
  assert.equal(host.inset(56, true), undefined);
  const resumed = host.take(hello);
  assert(resumed?.kind === 'hello' && resumed.values.insets.top === 56 && resumed.sequence === 3);
  checks.push('No early or future ready, unsafe routes, sign-in, file, pointer or session grants');
  return { revision: process.env.PI_REV, version: VERSION, pageMessages: cases.pageMessages.length,
    hostMessages: cases.hostMessages.length, routeKeys: cases.routeKeys.length, checks };
}

async function browser() {
  const { promise, resolve, reject } = Promise.withResolvers<string[]>();
  const hostname = '127.0.0.1';
  const app = Bun.serve({ hostname, port: 0, routes: {
    '/stand-in.html': new Response(Bun.file('spec/fixture/stand-in.html')),
    '/stand-in.js': new Response(Bun.file('spec/fixture/stand-in.js')),
  }});
  const page = `<body data-entry="${app.url}stand-in.html"><main style="position:relative"></main>
    <script type="module" src="/browser.js"></script>`;
  const host = Bun.serve({ hostname, port: 0, routes: {
    '/': new Response(page, { headers: { 'Content-Type': 'text/html' } }),
    '/browser.js': new Response(Bun.file('browser.js')),
    '/done': { POST: async request => {
      const { error, checks } = await request.json();
      if (error) reject(Error(error));
      else resolve(checks);
      return new Response(null, { status: 204 });
    } },
  }});
  const firefox = Bun.spawn(['firefox', '--headless', '--no-remote', '--profile', `${process.cwd()}/profile`, host.url.href],
    { stdout: 'ignore', stderr: 'inherit' });
  const timer = setTimeout(() => reject(Error('headless browser timeout')), 45000);
  try {
    const result = await Promise.race([promise, firefox.exited.then(code => { throw Error(`Firefox exited: ${code}`); })]);
    assert(result.length > 0);
    return result;
  } finally {
    clearTimeout(timer);
    firefox.kill();
    await firefox.exited;
    await host.stop(true);
    await app.stop(true);
  }
}

const pi = await protocol();
const fixture = await gents();
const version = Bun.spawnSync(['firefox', '--version']).stdout.toString().trim();
pi.checks.push(...await browser());
console.log(JSON.stringify({ bun: Bun.version, pi: { ...pi, browser: version }, gents: fixture }, null, 2));
