// Upstream wire format, not a session API. Host state survives page replacements.
import { isRouteKey, readPageMessage, type HostMessage, type Values } from './spec/schemas.ts';
import { CHANNEL, VERSION } from './spec/wire.ts';

export class Roam {
  #sequence = 0;
  #phase: 'covered' | 'pending' | 'ready' = 'covered';
  #route?: string;
  #values: Values = {
    insets: { top: 0, right: 0, bottom: 0, left: 0 },
    titlebarArea: { x: 0, y: 0, width: 0, height: 0 }, regions: [],
  };

  get covered() { return this.#phase !== 'ready'; }
  get route() { return this.#route; }

  leave() {
    this.#phase = 'covered';
    this.#route = undefined;
  }

  // A values message alone is NOT acknowledged. For an input fence, re-greet.
  inset(top: number, fence: boolean): HostMessage | undefined {
    if (!Number.isFinite(top) || top < 0 || top > 100_000) throw new Error('bad inset');
    this.#values = { ...this.#values, insets: { ...this.#values.insets, top } };
    if (this.#phase === 'covered') return;
    if (fence) return this.#hello();
    return { kind: 'values', version: VERSION, sequence: ++this.#sequence, values: this.#values };
  }

  #hello(): HostMessage {
    this.#phase = 'pending';
    return { kind: 'hello', version: VERSION, sequence: ++this.#sequence, values: this.#values, capabilities: ['route'] };
  }

  take(value: unknown): HostMessage | undefined {
    const result = readPageMessage(value);
    if (result.kind === 'foreign') this.leave();
    if (result.kind !== 'take') return;
    const m = result.message;
    switch (m.kind) {
      case 'hello': return this.#hello();
      case 'bye': this.leave(); break;
      case 'ready':
        if (this.#phase === 'pending' && m.sequence === this.#sequence) this.#phase = 'ready';
        break;
      case 'route':
        if (this.#phase !== 'covered' && isRouteKey(m.key)) this.#route = m.key;
        break;
    }
  }

  navigate(key: string): HostMessage | undefined {
    if (this.covered || !isRouteKey(key)) return;
    const url = new URL(key, 'https://pi.invalid');
    const address = url.pathname + url.search;
    if (isRouteKey(address)) return { kind: 'navigate', version: VERSION, key: address, entry: 'push' };
  }
}

// Mount one authorized document at a time. Navigation/revocation must call park
// before replacement. A fresh iframe gives the new attachment a new WindowProxy.
export class FramedRoam {
  #host = new Roam();
  #active?: () => void;
  constructor(private entry: string) {}

  mount(container: HTMLElement, changed: (state: { covered: boolean; route?: string }) => void) {
    this.#active?.();
    const origin = new URL(this.entry).origin;
    const frame = document.createElement('iframe');
    const cover = document.createElement('div');
    // Keep the page painting behind an opaque cover while the handshake settles.
    cover.style.cssText = 'position:absolute;inset:0;background:#101916';
    frame.inert = true;
    frame.src = this.entry;
    container.append(frame, cover);
    const source = frame.contentWindow!;
    let departure: MessagePort | undefined;
    const update = () => {
      frame.inert = this.#host.covered;
      cover.hidden = !frame.inert;
      changed({ covered: this.#host.covered, route: this.#host.route });
    };
    const send = (message?: HostMessage) => {
      if (message) {
        const ports: MessagePort[] = [];
        if (message.kind === 'hello') {
          departure?.close();
          const { port1, port2 } = new MessageChannel();
          departure = port1;
          port1.onmessage = ({ data }) => {
            if (departure === port1 && data?.channel === CHANNEL && data.message?.kind === 'bye') {
              this.#host.take(data.message);
              update();
            }
          };
          ports.push(port2);
        }
        source.postMessage({ channel: CHANNEL, message }, origin, ports);
      }
      update();
    };
    const receive = (event: MessageEvent) => {
      const { data } = event;
      if (event.source !== source || event.origin !== origin || data?.channel !== CHANNEL ||
          Object.keys(data).length !== 2 || !('message' in data)) return;
      send(this.#host.take(data.message));
    };
    const park = () => {
      if (this.#active !== park) return;
      this.#active = undefined;
      removeEventListener('message', receive);
      departure?.close();
      departure = undefined;
      this.#host.leave();
      frame.remove();
      cover.remove();
      update();
    };
    this.#active = park;
    addEventListener('message', receive);
    return {
      park,
      resize: (top: number) => { if (this.#active === park) send(this.#host.inset(top, true)); },
      navigate: (key: string) => { if (this.#active === park) send(this.#host.navigate(key)); },
    };
  }
}
