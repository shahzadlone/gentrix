import { createHash } from 'node:crypto';

// Trusted host side. Pass only channel across a private attachment, never the host
// controls or the resolver. This exercise has one checkpoint kind: a local draft.
export type Resource = Readonly<{
  place: string; namespace: string; installation: string; sessionId: string; generation: number;
}>;
export type View = Readonly<{ actor: string; device: string; view: string; origin: string }>;
export type Edit = Readonly<{
  operationId: string; writer: number; revision: number; text: string;
}>;
type Draft = Readonly<{ revision: number; text: string }>;
type Grant = 'read' | 'draft' | undefined;
const limit = 8192;
const empty: Draft = Object.freeze({ revision: 0, text: '' });
const deny = (reason: string): never => { throw new Error(reason); };

// Key by the entire authorized binding, never display name or renderer-selected fields.
export function binding(r: Resource) {
  return JSON.stringify([r.place, r.namespace, r.installation, r.sessionId, r.generation]);
}

export class SurfaceHost<T> {
  #views = new Map<string, { actor: string; close: () => void }>();
  #writers = new Map<string, number>();
  #drafts = new Map<string, Draft>();
  #receipts = new Map<string, { digest: string; revision: number }>();
  #serial = 0;

  constructor(
    private authorize: (view: View, target: Resource) => Grant,
    private project: (target: Resource, signal: AbortSignal) => Promise<T>,
  ) {}

  revoke(actor: string) {
    for (const view of this.#views.values()) if (view.actor === actor) view.close();
  }

  attach(view: View, target: Resource, version: number) {
    if (version !== 1) deny('incompatible');
    const identity = Object.freeze({ ...view });
    const resource = Object.freeze({ ...target });
    const grant = this.authorize(identity, resource) ?? deny('forbidden');
    const { actor, device } = identity;
    const slot = JSON.stringify([device, identity.view]);
    const key = binding(resource);
    const owner = JSON.stringify([actor, device, key]);
    const controller = new AbortController();
    const check = (write = false) => {
      if (controller.signal.aborted) deny('detached');
      if (this.authorize(identity, resource) !== grant) {
        close();
        deny('revoked');
      }
      if (write && grant !== 'draft') deny('read_only');
    };
    const attachment = ++this.#serial;
    const close = () => {
      if (controller.signal.aborted) return;
      this.#views.delete(slot);
      if (this.#writers.get(key) === attachment) this.#writers.delete(key);
      controller.abort();
    };
    this.#views.get(slot)?.close();
    this.#views.set(slot, { actor, close });

    // Writer transfer is a host decision. Draft updates are acknowledged synchronously.
    const claim = () => {
      check(true);
      if (this.#writers.has(key) && this.#writers.get(key) !== attachment) deny('busy');
      this.#writers.set(key, attachment);
      return attachment;
    };
    const channel = Object.freeze({
      describe: () => {
        check();
        return { version, attachment, checkpoint: 1, draftBytes: limit,
          actions: grant === 'draft' ? ['session.read', 'draft.save'] : ['session.read'] };
      },
      read: async () => {
        check();
        const data = await this.project(resource, controller.signal);
        check(); // Even a provider that finished before cancellation may reply late.
        return { data, draft: grant === 'draft' ? this.#drafts.get(owner) ?? empty : undefined };
      },
      save: (edit: Edit) => {
        check(true);
        if (edit === null || typeof edit !== 'object' || Object.keys(edit).length !== 4 ||
            typeof edit.operationId !== 'string' || !/^[\w-]{1,64}$/.test(edit.operationId) ||
            !Number.isSafeInteger(edit.revision) || edit.revision < 0 || typeof edit.text !== 'string') deny('invalid');
        const { operationId, writer, revision, text } = edit;
        if (writer !== attachment || this.#writers.get(key) !== attachment) deny('stale_writer');
        if (text.length > limit || Buffer.byteLength(text) > limit) deny('too_large');
        const id = JSON.stringify([actor, operationId]);
        const digest = createHash('sha256').update(JSON.stringify([owner, writer, revision, text])).digest('hex');
        const prior = this.#receipts.get(id);
        if (prior) return prior.digest === digest ? prior.revision : deny('operation_conflict');
        if ((this.#drafts.get(owner) ?? empty).revision !== revision) deny('draft_conflict');
        this.#drafts.set(owner, Object.freeze({ revision: revision + 1, text }));
        this.#receipts.set(id, { digest, revision: revision + 1 });
        return revision + 1;
      },
    });
    return { channel, claim, park: close };
  }
}
