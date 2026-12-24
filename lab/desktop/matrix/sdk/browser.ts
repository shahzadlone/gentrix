import { FramedRoam } from './roam.ts';

async function exercise() {
  const entry = document.body.dataset.entry!;
  const origin = new URL(entry).origin;
  const slot = document.querySelector('main')!;
  const app = new FramedRoam(entry);
  const checks: string[] = [];
  let state: { covered: boolean; route?: string } = { covered: true };
  let notify: (() => void) | undefined;
  let sequence = 0;
  // Observe actual ready numbers from the committed upstream fixture.
  addEventListener('message', event => {
    if (event.isTrusted && event.origin === origin && event.data?.message?.kind === 'ready') {
      sequence = event.data.message.sequence;
    }
  });
  const changed = (next: typeof state) => {
    state = next;
    notify?.();
  };
  const until = async (condition: () => boolean, name: string) => {
    if (!condition()) {
      const { promise, resolve, reject } = Promise.withResolvers<void>();
      const timeout = setTimeout(() => reject(Error(`Waiting for ${name}: ${JSON.stringify(state)}`)), 5000);
      notify = () => {
        if (!condition()) return;
        clearTimeout(timeout);
        notify = undefined;
        resolve();
      };
      await promise;
    }
    checks.push(name);
  };
  const visit = app.mount(slot, changed);
  const frame = slot.querySelector('iframe')!;
  const source = frame.contentWindow!;
  // Create the test events before cross-origin navigation: Firefox won't let
  // MessageEvent's constructor wrap another origin's WindowProxy afterwards.
  const data = { channel: 'pi-host', message: { version: 1, kind: 'bye' } };
  const invalid = [
    { source, origin: location.origin, data }, { source: window, origin, data },
    { source, origin, data: { ...data, extra: 1 } }, { source, origin, data: { ...data, channel: 'other' } },
  ].map(init => new MessageEvent('message', init));
  const late = new MessageEvent('message', { source, origin, data });
  const cover = slot.querySelector('div')!;
  if (!frame.inert || cover.hidden) throw Error('input before hello');
  await until(() => !state.covered && state.route === '/stand-in.html' && sequence === 1,
    'Cross-origin Pi fixture: hello, initial route and painted ready');
  if (frame.inert || !cover.hidden) throw Error('input still blocked');

  for (const event of invalid) dispatchEvent(event);
  if (state.covered) throw Error('unbound departure accepted');
  checks.push('Wrong origin, source, channel and extra envelope fields rejected');
  visit.navigate('/stand-in/next?view=two');
  await until(() => state.route === '/stand-in/next?view=two', 'Route-only navigation round trip');
  visit.resize(32);
  visit.resize(48);
  if (!state.covered || !frame.inert || cover.hidden) throw Error('unfenced resize');
  await until(() => !state.covered && sequence === 3, 'Consecutive resizes fenced until latest ready');

  // The upstream page sends its pagehide bye on the transferred departure port.
  frame.src = 'about:blank';
  await until(() => state.covered && !state.route, 'Departure port closes the visit');
  visit.park();
  const replacement = app.mount(slot, changed);
  await until(() => !state.covered && sequence === 4, 'Fresh document resumes without reusing sequence');
  dispatchEvent(late);
  visit.park();
  if (state.covered) throw Error('old attachment reached replacement');
  replacement.resize(52);
  replacement.park();
  if (!state.covered || slot.childElementCount) throw Error('park retained input');
  const final = app.mount(slot, changed);
  await until(() => !state.covered && sequence === 6, 'Park while pending, reject old document, re-greet');
  final.park();
  return checks;
}

try {
  const checks = await exercise();
  await fetch('/done', { method: 'POST', body: JSON.stringify({ checks }) });
} catch (error) {
  await fetch('/done', { method: 'POST', body: JSON.stringify({ error: String(error) }) });
}
