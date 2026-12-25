// Disposable Gents components. No provider, remote debugging port, disk profile or tool grants.
const { app, BrowserWindow, session } = require("electron");
const { once } = require("node:events");
const { join } = require("node:path");
const { pathToFileURL } = require("node:url");
const { createInterface } = require("node:readline");
const { setTimeout: delay } = require("node:timers/promises");
const assert = require("node:assert/strict");
const { SurfaceHost } = require(join(process.env.GENTRIX_SDK, "surface.cjs"));
const paint = require("../../matrix/paint.cjs");
const canonical = (url) => url.replaceAll("%7E", "~");
const files = ["index.html", "pane.js", "pane.css"].map((f) =>
  canonical(pathToFileURL(join(process.env.GENTRIX_CHAT, f)).href),
);
app.enableSandbox();
app.commandLine.appendSwitch("force-device-scale-factor", "1");
app.on("window-all-closed", () => {});
const host = new SurfaceHost(
  (v, r) =>
    v.actor === "lab" &&
    v.device === "local" &&
    v.origin === files[0] &&
    v.view === r.sessionId &&
    /^fixture-[01]$/.test(v.view) &&
    r.generation === 1 &&
    r.place === "laptop" &&
    r.namespace === "gents" &&
    r.installation === "lab"
      ? "draft"
      : undefined,
  async (r) => r.sessionId,
);

class Pane {
  constructor(i, text) {
    this.i = i;
    this.name = `fixture-${i}`;
    this.seed = text;
    this.width = 560;
    this.changes = [];
    this.rejected = 0;
    this.profile = session.fromPartition(`pane-${i}`);
    this.profile.setPermissionCheckHandler(() => false);
    this.profile.setPermissionRequestHandler((p, permission, respond) =>
      respond(false),
    );
    this.profile.webRequest.onBeforeRequest(({ url }, reply) =>
      reply({ cancel: !files.includes(canonical(url)) }),
    );
  }
  async open() {
    this.binding = host.attach(
      { actor: "lab", device: "local", origin: files[0], view: this.name },
      {
        sessionId: this.name,
        generation: 1,
        place: "laptop",
        namespace: "gents",
        installation: "lab",
      },
      1,
    );
    this.writer = this.binding.claim();
    const { data, draft } = await this.binding.channel.read();
    assert.equal(data, this.name);
    this.revision = draft.revision;
    if (!this.revision) this.save(this.seed);
    else assert.equal(draft.text, this.text);
    const checkpoint = this.selection;
    this.window = new BrowserWindow({
      width: this.width,
      height: 448,
      frame: false,
      show: false,
      webPreferences: {
        session: this.profile,
        offscreen: true,
        sandbox: true,
        nodeIntegration: false,
        contextIsolation: true,
        backgroundThrottling: false,
        preload: join(__dirname, "../../matrix/preload.cjs"),
        additionalArguments: [`--fixture=${this.i}`],
      },
    });
    const p = (this.page = this.window.webContents);
    const current = (e) =>
      e.senderFrame === p.mainFrame &&
      canonical(p.mainFrame.url) === files[0] &&
      p === this.page;
    p.setWindowOpenHandler(() => ({ action: "deny" }));
    p.on("will-navigate", (e) => e.preventDefault());
    p.ipc.handle("draft:open", (e) =>
      current(e) ? { [this.name]: this.text } : {},
    );
    // Observe what the unfiltered onDraftChange bridge would have saved. Never
    // promote provisional input to a checkpoint on the basis of this event.
    p.ipc.on("draft:change", (e, id, text) => {
      if (current(e) && id === this.name && typeof text === "string")
        this.changes.push(text);
    });
    await p.loadURL(files[0]);
    p.debugger.attach("1.3");
    await p.executeJavaScript(`new Promise(resolve=>{
      function ready(){const field=document.querySelector('textarea');if(!field)return requestAnimationFrame(ready);
        window.audit=[];
        for(const type of ['compositionstart','compositionupdate','compositionend','input'])
          field.addEventListener(type,e=>audit.push([type,e.isComposing,e.isTrusted]));
        field.focus({preventScroll:true});resolve(true)}ready()})`);
    this.pid = p.getOSProcessId();
    const initial = await this.inspect();
    assert.equal(initial.value, this.text);
    this.autoSelection = initial.selection;
    if (checkpoint) {
      assert.equal(checkpoint.revision, this.revision);
      await this.select(...checkpoint.range);
    } else await this.select(this.text.length, this.text.length, "none");
  }
  save(text) {
    this.revision = this.binding.channel.save({
      writer: this.writer,
      revision: this.revision,
      operationId: `edit-${this.writer}-${this.revision}`,
      text,
    });
    this.text = text;
  }
  async inspect() {
    return this.page
      .executeJavaScript(`(()=>{const f=document.querySelector('textarea');
      return {value:f.value,selection:[f.selectionStart,f.selectionEnd,f.selectionDirection],
        focused:f===document.activeElement,width:innerWidth,events:audit,
        title:document.querySelector('nav [aria-pressed=true]').textContent}})()`);
  }
  async select(start, end, direction) {
    await this.page.executeJavaScript(
      `document.querySelector('textarea').setSelectionRange(${start},${end},${JSON.stringify(direction)})`,
    );
    const state = await this.inspect();
    assert.deepEqual(state.selection.slice(0, 2), [start, end]);
    if (start !== end) assert.equal(state.selection[2], direction);
    this.selection = { revision: this.revision, range: state.selection };
  }
  async expect(value) {
    for (let n = 0; n < 100; n++) {
      const s = await this.inspect();
      if (s.focused && s.value === value && s.width === this.width) return s;
      await delay(5);
    }
    throw Error(
      `unexpected compositor state: ${JSON.stringify(await this.inspect())}`,
    );
  }
  async mark(text, expected) {
    const before = this.changes.length;
    const last = (await this.inspect()).events.length;
    await this.page.debugger.sendCommand("Input.imeSetComposition", {
      text,
      selectionStart: text.length,
      selectionEnd: text.length,
    });
    const state = await this.expect(expected);
    const segment = state.events.slice(last);
    assert(
      segment.some(
        ([type, , trusted]) => type === "compositionstart" && trusted,
      ),
    );
    assert(
      segment.some(
        ([type, active, trusted]) => type === "input" && active && trusted,
      ),
    );
    const { draft } = await this.binding.channel.read();
    assert.equal(draft.text, this.text);
    assert.equal(draft.revision, this.revision);
    return this.changes.slice(before).includes(expected);
  }
  async commit(text, expected) {
    await this.page.debugger.sendCommand("Input.insertText", { text });
    const state = await this.expect(expected);
    // Electron's CDP path can emit an untrusted compositionend. It is not
    // authorization: require the explicit host command and the exact IPC echo.
    assert.equal(state.events.at(-1)[0], "compositionend");
    assert.deepEqual(state.events.at(-2), ["input", true, true]);
    assert.equal(this.changes.at(-1), expected);
    this.save(expected);
    return state.events;
  }
  async key(key, expected) {
    assert.match(key, /^[a-z]$/);
    for (const type of ["keyDown", "char", "keyUp"])
      this.page.sendInputEvent({ type, keyCode: key });
    const state = await this.expect(expected);
    assert.equal(this.changes.at(-1), expected);
    assert(
      state.events.some(
        ([type, active, trusted]) => type === "input" && !active && trusted,
      ),
    );
    this.save(expected);
    this.selection = { revision: this.revision, range: state.selection };
  }
  async remove(crash = false) {
    this.binding.park();
    assert.throws(() => this.save("late"), /detached/);
    this.rejected++;
    if (crash) {
      const gone = once(this.page, "render-process-gone");
      this.page.forcefullyCrashRenderer();
      await gone;
    }
    this.window.destroy();
    this.window = this.page = null;
  }
}

async function run() {
  await app.whenReady();
  const left = new Pane(0, "Trail: north"),
    right = new Pane(1, "Review: ");
  const pair = [left, right];
  let surviving;
  for await (const line of createInterface({ input: process.stdin })) {
    const { op, key } = JSON.parse(line);
    const reply = {};
    switch (op) {
      case "start":
        await Promise.all(pair.map((p) => p.open()));
        assert.notEqual(left.pid, right.pid);
        surviving = right.pid;
        break;
      case "preedit":
        reply.exposed = await left.mark("ni", "Trail: northni");
        break;
      case "move":
        for (const p of pair) {
          p.width = p.i ? 464 : 656;
          p.window.setSize(p.width, 448);
        }
        await left.expect("Trail: northni");
        await right.expect(right.text);
        break;
      case "commit":
        reply.events = await left.commit("你好", "Trail: north你好");
        break;
      case "select":
        await left.select(7, 12, "backward");
        break;
      case "pending":
        reply.exposed = await left.mark("xi", "Trail: xi你好");
        break;
      case "lost":
        await left.remove(true);
        break;
      case "sibling":
        assert.equal(key, "r");
        await right.key(key, "Review: r");
        break;
      case "replace": {
        const old = left.pid;
        await left.open();
        assert.notEqual(old, left.pid);
        assert.deepEqual((await left.inspect()).selection, [7, 12, "backward"]);
        reply.autoRange = left.autoSelection;
        break;
      }
      case "replace-key":
        assert.equal(key, "x");
        await left.key(key, "Trail: x你好");
        break;
      case "park":
        await Promise.all(pair.map((p) => p.remove()));
        break;
      case "recover":
        await Promise.all(pair.map((p) => p.open()));
        break;
      case "resumed":
        assert.equal(key, "y");
        await left.key(key, "Trail: xy你好");
        break;
      default:
        throw Error("unknown study phase");
    }
    if (right.page && !["recover", "resumed"].includes(op))
      assert.equal(right.page.getOSProcessId(), surviving);
    const frames = await Promise.all(
      pair.map((p) => (p.page ? paint(p.page, p.width) : null)),
    );
    reply.bytes = frames.map((buf) => buf?.length ?? 0);
    reply.stale = pair.reduce((n, p) => n + p.rejected, 0);
    reply.revisions = pair.map((p) => p.revision);
    process.stdout.write(JSON.stringify(reply) + "\n");
    for (const buf of frames)
      if (buf && !process.stdout.write(buf))
        await once(process.stdout, "drain");
  }
  for (const p of pair) p.window?.destroy();
  app.quit();
}
run().catch((e) => {
  console.error(e);
  app.exit(1);
});
