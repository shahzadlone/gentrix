// Node drives a single corpus. Only the engine-specific ingestion loop is timed.
const { Terminal } = require('@xterm/headless');
const { UnicodeGraphemesAddon } = require('@xterm/addon-unicode-graphemes');
const assert = require('node:assert/strict');
const { execFileSync } = require('node:child_process');
const { createHash } = require('node:crypto');
const fs = require('node:fs');
const os = require('node:os');
const path = require('node:path');
const vim = require('./vim.json');
const { cols, rows } = vim;
const history = 10000, samples = 5;
const [work, binary] = process.argv.slice(2);
const jobs = [], sources = {}, splits = {};
const hash = data => createHash('sha256').update(data).digest('hex');

function source(id, data) {
  const file = path.join(work, id);
  fs.writeFileSync(file, data);
  sources[id] = { file, bytes: data.length, sha256: hash(data) };
}
function job(id, src, ends, samples = 0) {
  assert(ends.length && ends.at(-1) <= sources[src].bytes);
  jobs.push({ id, src, file: sources[src].file, ends, samples });
}
function blocks(n, size) {
  return Array.from({ length: Math.ceil(n / size) }, (_, i) => Math.min(n, (i + 1) * size));
}

// Prefix checkpoints preserve previous read boundaries on independent terminals.
const trace = Buffer.from(vim.base64, 'base64');
assert.equal(trace.length, vim.cuts.exit);
source('vim', trace);
const checkpoints = [];
for (const [name, offset] of Object.entries(vim.cuts)) {
  checkpoints.push(offset);
  job(name, 'vim', [...checkpoints]);
  job(name + '-bytes', 'vim', blocks(offset, 1));
}
const loops = 64;
source('editor', Buffer.concat(Array(loops).fill(trace)));
job('editor', 'editor', Array.from({ length: loops }, (_, i) =>
  checkpoints.map(end => end + i * trace.length)).flat(), samples);

// Partial agent tokens, carriage-return rewrites, SGR, clear-to-EOL, durable checkpoints.
const tokens = [], ends = [];
let length = 0;
function token(text) {
  tokens.push(text);
  ends.push(length += Buffer.byteLength(text));
}
for (let i = 1; i <= 2048; i++) {
  const n = String(i).padStart(4, '0');
  token('\r\x1b[2K\x1b[36magent\x1b[0m step ');
  token(n);
  token(' / 2048 ');
  token('working...\x1b[K');
  if (i % 64 === 0) token(`\r\x1b[2K\x1b[32mcheckpoint ${n}\x1b[0m\r\n`);
}
token('done');
source('tokens', Buffer.from(tokens.join('')));
job('partial', 'tokens', ends.slice(0, 6));
job('commit', 'tokens', ends.slice(0, 64 * 4 + 1));
job('tokens', 'tokens', ends, samples);

const log = Buffer.from(Array.from({ length: 30000 }, (_, i) =>
  `log-${String(i + 1).padStart(5, '0')}  identical payload for scrollback and eviction`).join('\r\n'));
source('log', log);
job('log', 'log', blocks(log.length, 4096), samples);

// The final bar is a real cell; its x coordinate measures the preceding width.
const cases = {
  cjkAccent: 'A\u754ce\u0301|', vs16: '\u2764\ufe0f|',
  zwj: '\u{1f469}\u200d\u{1f4bb}|', marks: 'e' + '\u0301'.repeat(10) + '|',
  malformed: Buffer.from([0xe2, 0x28, 0xa1, 0x5a, 0x7c]),
  alt: 'home\x1b[?1049h\x1b[Halt\x1b[?1049l!',
};
for (const id of ['zwj', 'vs16']) cases[id + '2027'] = '\x1b[?2027h' + cases[id];
for (const [id, text] of Object.entries(cases)) {
  const bytes = Buffer.from(text);
  source(id, bytes);
  job(id, id, [bytes.length]);
  if (id === 'alt') job('inside', id, [bytes.indexOf('alt') + 3]);
  splits[id] = [];
  for (let cut = 1; cut < bytes.length; cut++) {
    splits[id].push(cut);
    job(id + cut, id, [cut, bytes.length]);
  }
  job(id + '-bytes', id, blocks(bytes.length, 1));
}

function xtermRow(line) {
  const cells = [];
  for (let x = 0; x < cols; x++) {
    const c = line.getCell(x), text = c.getChars();
    if (c.getWidth() && text && text !== ' ') cells.push([x, text]);
  }
  return cells;
}
async function xterm(job, addon) {
  const data = fs.readFileSync(job.file);
  let start = 0;
  const chunks = job.ends.map(end => {
    const chunk = data.subarray(start, end);
    start = end;
    return chunk;
  });
  const ns = [];
  for (let pass = 0; pass <= job.samples; pass++) {
    const t = new Terminal({ cols, rows, scrollback: history, allowProposedApi: true });
    if (addon) t.loadAddon(new UnicodeGraphemesAddon());
    assert.equal(t.unicode.activeVersion, addon ? '15-graphemes' : '6');
    const before = process.hrtime.bigint();
    // Queue all reads like an unthrottled producer; wait for parser completion, not enqueue.
    await new Promise(resolve => {
      for (let i = 0; i < chunks.length - 1; i++) t.write(chunks[i]);
      t.write(chunks.at(-1), resolve);
    });
    const elapsed = Number(process.hrtime.bigint() - before);
    if (pass) ns.push(elapsed);
    if (pass === job.samples) {
      const b = t.buffer.active;
      const view = Array.from({ length: rows }, (_, y) => xtermRow(b.getLine(b.baseY + y)));
      const state = { ns, cursor: [b.cursorX, b.cursorY], alt: b.type === 'alternate',
        history: b.baseY, oldest: b.baseY ? xtermRow(b.getLine(0)) : null, view };
      t.dispose();
      return state;
    }
    t.dispose();
  }
}

// Canonical comparison covers all nonblank text and column positions, not colors or modes.
function digest(s) {
  return hash(JSON.stringify([s.cursor, s.alt, s.history, s.oldest, s.view])).slice(0, 16);
}
function ascii(cells) {
  let text = '';
  for (const [x, chars] of cells) text = text.padEnd(x) + chars;
  return text;
}
function snapshot(s) {
  return { digest: digest(s), alt: s.alt, cursor: s.cursor, history: s.history,
    first: ascii(s.view[0]), last: ascii(s.view.at(-1)) };
}
function witness(s) {
  return { cells: s.view[0].map(([x, text]) => [x, ...Array.from(text, c => c.codePointAt(0).toString(16))]),
    cursor: s.cursor, bar: s.view[0].find(([, text]) => text === '|')?.[0] ?? null };
}
async function measure(engine) {
  const frames = {};
  if (engine.startsWith('xterm')) {
    for (const j of jobs) frames[j.id] = await xterm(j, engine === 'xterm+');
  } else {
    const lines = execFileSync(binary, [], { input: JSON.stringify({ engine, cols, rows, history, jobs }),
      maxBuffer: 4 << 20, encoding: 'utf8' }).trim().split('\n');
    assert.equal(lines.length, jobs.length);
    jobs.forEach((j, i) => { frames[j.id] = JSON.parse(lines[i]); });
  }
  const editor = {}, tiny = {}, timings = {};
  for (const id of Object.keys(vim.cuts)) {
    editor[id] = { ...snapshot(frames[id]), byteDigest: digest(frames[id + '-bytes']) };
  }
  for (const [id, cuts] of Object.entries(splits)) {
    const reference = digest(frames[id]);
    const different = cuts.filter(cut => digest(frames[id + cut]) !== reference);
    const byte = frames[id + '-bytes'];
    tiny[id] = { ...witness(frames[id]), different, byteEqual: digest(byte) === reference };
    if (!tiny[id].byteEqual) tiny[id].byte = witness(byte);
    if (different.length) tiny[id].firstDifference = witness(frames[id + different[0]]);
  }
  for (const { id, src } of jobs.filter(j => j.samples)) {
    const ns = frames[id].ns;
    assert.equal(ns.length, samples);
    const median = ns.toSorted((a, b) => a - b)[Math.floor(samples / 2)];
    timings[id] = { ns, medianMs: +(median / 1e6).toFixed(3),
      MiBps: +(sources[src].bytes * 1e9 / (median * 1048576)).toFixed(2) };
  }
  const { partial, commit, tokens, inside, alt, log, editor: repeated } = frames;
  return { editor, repeated: snapshot(repeated), progress: [snapshot(partial), snapshot(commit), snapshot(tokens)],
    inside: snapshot(inside), restored: snapshot(alt),
    scrollback: { ...snapshot(log), oldest: ascii(log.oldest || []) }, tiny, timings };
}

(async () => {
  const results = { cpu: os.cpus()[0].model, node: process.version, cols, rows, history, samples, loops,
    vimCuts: vim.cuts, inputs: {}, engines: {} };
  for (const { id, ends } of jobs.filter(j => j.samples)) {
    const { bytes, sha256 } = sources[id];
    results.inputs[id] = { bytes, sha256, writes: ends.length };
  }
  for (const engine of ['Ghostty', 'Alacritty', 'WezTerm', 'xterm', 'xterm+']) {
    results.engines[engine] = await measure(engine);
  }
  const probe = { engine: 'resume', cols, rows, history, jobs: jobs.filter(j => j.id === 'log') };
  results.ghosttyJoin = JSON.parse(execFileSync(binary, [], { input: JSON.stringify(probe) }));
  results.twoWayCuts = Object.fromEntries(Object.entries(splits).map(([k, cuts]) => [k, cuts.length]));
  process.stdout.write(JSON.stringify(results, null, 2) + '\n');
})();
