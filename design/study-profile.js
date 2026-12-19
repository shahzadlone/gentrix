'use strict';

const studyProfile = (() => {
  // Portable TOML subset. Retain original lines and replace only matching string values, never reserialize an uploaded file.
  const literal = /"(?:[^"\\\r\n]|\\.)*"|'[^'\r\n]*'/y;
  const sections = new Set(['bindings', 'appearance', 'workspace', 'navigation', 'bay']);
  function readValue(line, start) {
    let pos = start;
    const space = () => { while (line[pos] === ' ' || line[pos] === '\t') pos++; };
    function value(depth) {
      // Each nested split in an exported layout adds a panes array and an inline table.
      if (depth > 128) throw Error('Value nested too deeply');
      space();
      const c = line[pos];
      if (c === '"' || c === "'") {
        literal.lastIndex = pos;
        const token = literal.exec(line)?.[0];
        if (!token) throw Error('Expected a single-line string');
        pos += token.length;
        return c === '"' ? JSON.parse(token) : token.slice(1, -1);
      }
      if (c === '[' || c === '{') {
        const end = c === '[' ? ']' : '}';
        const items = [];
        const fields = new Set();
        pos++; space();
        while (line[pos] !== end) {
          if (c === '{') {
            const field = /^([\w-]+)\s*=/.exec(line.slice(pos));
            if (!field || fields.has(field[1])) throw Error('Invalid inline table');
            fields.add(field[1]); pos += field[0].length;
          }
          items.push(value(depth + 1)); space();
          if (line[pos] === end) break;
          if (line[pos++] !== ',') throw Error('Expected a single-line array or table');
          space();
        }
        pos++;
        return c === '[' ? items : {};
      }
      const token = /^(?:true|false|-?(?:0|[1-9]\d*)(?:\.\d+)?)/.exec(line.slice(pos))?.[0];
      if (!token) throw Error('Unsupported TOML value');
      pos += token.length;
      return JSON.parse(token);
    }
    const item = value(0);
    if (!/^\s*(?:#.*)?$/.test(line.slice(pos))) throw Error('Unexpected text after value');
    return { item, end: pos };
  }
  function parse(text, { format = 'profile', add, scopes, normalize = key => key, binding, herdrKey } = {}) {
    const profile = format === 'profile';
    const doc = { lines: text.split(/\r?\n/), newline: text.includes('\r\n') ? '\r\n' : '\n', entries: new Map() };
    const tables = new Set();
    const fields = new Set();
    let table = '';
    for (let i = 0; i < doc.lines.length; i++) {
      const line = doc.lines[i];
      if (/^\s*(?:#|$)/.test(line)) continue;
      const header = /^\s*(\[{1,2})\s*([\w-]+(?:\.[\w-]+)*)\s*(\]{1,2})\s*(?:#.*)?$/.exec(line);
      const error = message => Error(`Line ${i + 1}: ${message}`);
      if (header && header[1].length === header[3].length) {
        table = header[2]; fields.clear();
        if (scopes && !scopes.has(table === 'appearance.custom' ? 'appearance' : table)) throw error(`[${table}] is outside the requested sections`);
        if (profile && (table.startsWith('bindings.') || table.startsWith('bay.') || header[1] === '[[' && (sections.has(table) || table === 'appearance.custom') || header[1] === '[' && tables.has(table))) throw error('Duplicate or unsupported table');
        tables.add(table);
        if (table === 'bindings') doc.insert = i + 1;
        if (!profile && table !== 'keys') add(line, '', '', 'Only [keys] shortcuts are mapped');
        continue;
      }
      if (!profile && table !== 'keys') { add(line, '', '', 'Outside [keys] · never executed'); continue; }
      try {
        const m = /^\s*("(?:[^"\\]|\\.)*"|'[^']*'|[\w-]+)\s*=\s*/.exec(line);
        if (!m) throw Error('Expected key = value or a simple table header');
        const key = m[1][0] === '"' ? JSON.parse(m[1]) : m[1][0] === "'" ? m[1].slice(1, -1) : m[1];
        if (fields.has(key)) throw Error('Duplicate key: ' + key);
        fields.add(key);
        const start = m[0].length;
        const { item, end } = readValue(line, start);
        if (profile) {
          if (!table && key === 'schema') {
            if (item !== 1 || line.slice(start, end) !== '1') throw Error('Only schema = 1 can be used');
            doc.schema = 1;
          }
          if (scopes && !table && key !== 'schema') throw Error('Expected only schema = 1 and the requested sections');
          if (!table && sections.has(key)) throw Error(`Use a [${key}] table, not an inline map`);
          if (table === 'workspace' && key === 'startup') doc.startup = item;
          else if (table === 'workspace' && key === 'environment') doc.environment = item;
          else if (table === 'workspace' && key === 'auto_start') doc.autoStart = item;
          else if (table === 'bay') {
            if (scopes && !Object.hasOwn(bayPreferences.defaults, key)) throw Error('Use mode or suggestions in [bay]');
            (doc.bay ??= Object.create(null))[key] = item;
          } else if (table === 'navigation') {
            // Keep the retired timer visible to review so it cannot silently disappear from a partial import.
            if (Object.hasOwn(navigationSettings.defaults, key) || key === 'close_seconds') (doc.navigation ??= {})[key] = item;
            else if (scopes) throw Error('Unsupported navigation setting: ' + key);
          } else if (table === 'appearance' || table === 'appearance.custom') {
            const look = doc.appearance ??= Object.create(null);
            if (table === 'appearance.custom') (look.custom ??= Object.create(null))[key] = item;
            else if (key === 'custom') throw Error('Use [appearance.custom] for custom colors');
            else look[key] = item;
          } else if (scopes && table === 'workspace') throw Error('Use startup, environment or auto_start in [workspace]');
          if (table !== 'bindings') continue;
          if (typeof item !== 'string') throw Error('Binding actions must be strings');
          const id = normalize(key) || key;
          if (doc.entries.has(id)) throw Error('Duplicate shortcut: ' + key);
          doc.entries.set(id, { i, start, end, item });
          doc.insert = i + 1;
          binding?.(line, key, item);
        } else herdrKey(line, key, item);
      } catch (e) {
        if (profile) throw error(e.message);
        add(line, '', '', e.message);
      }
    }
    return doc;
  }
  return { parse, maxBytes: 256 * 1024 };
})();

// A reviewed section is a patch. Keep omitted fields, including changes saved since review.
function studyPreferences(key, defaults, check, legacy) {
  const privateView = window !== window.parent && new URLSearchParams(location.search).has('present');
  let session;
  function validate(input) {
    for (const field of Object.keys(input)) check(field, input[field]);
  }
  function resolve(input, base) {
    validate(input);
    return { ...base, ...input };
  }
  function read() {
    if (session || privateView) return { ...session || defaults };
    const result = { ...defaults };
    let text, saved;
    try {
      text = localStorage.getItem(key);
      saved = text === null ? legacy?.() : JSON.parse(text);
    } catch { return result; }
    if (!saved) return result;
    let found = false;
    for (const field of Object.keys(defaults)) {
      if (!Object.hasOwn(saved, field)) continue;
      try { check(field, saved[field]); } catch { continue; } // Keep valid sibling preferences.
      result[field] = saved[field];
      found = true;
    }
    if (text === null && found) store(result);
    return result;
  }
  function store(next) {
    if (!privateView) {
      try {
        localStorage.setItem(key, JSON.stringify(next));
        session = null;
        return true;
      } catch { /* Keep the selection available for export. */ }
    }
    session = next;
    return false;
  }
  function save(values) {
    return store(resolve(values, read()));
  }
  return { defaults, read, save, resolve, validate };
}

const bayPreferences = (() => {
  const modes = {
    inherit: 'Follow Bay on the target machine (Live if unset)',
    original: 'Live Mode — Original Workspace',
    copy: 'Draft Mode — Copy Workspace',
  };
  const defaults = { mode: 'inherit', suggestions: true };
  function check(field, value) {
    if (field === 'mode') {
      if (typeof value !== 'string' || !Object.hasOwn(modes, value)) throw Error('For bay.mode, use "inherit", "original" or "copy".');
    } else if (field === 'suggestions') {
      if (typeof value !== 'boolean') throw Error('Use true or false for bay.suggestions, without quotes.');
    } else throw Error('Unsupported Bay setting: ' + field);
  }
  return { modes, ...studyPreferences('gentrix.bay.1', defaults, check) };
})();

const navigationSettings = (() => {
  const timers = { park_seconds:'Keep parked tabs', bay_empty_seconds:'Stop an empty Bay' };
  const defaults = { tabs:'mini_maps', agents:'nested_sub_agents', alerts:'badges', park_seconds:600, bay_empty_seconds:600 };
  function duration(value) {
    if (value === 'unlimited') return 'Unlimited';
    if (value % 3600 === 0) return value / 3600 + ' h';
    return value % 60 === 0 ? value / 60 + ' min' : value + ' s';
  }
  const choices = {
    tabs: { mini_maps: 'Mini maps', detailed_maps: 'Detailed maps' },
    agents: { nested_sub_agents: 'Nested sub-agents', inbox: 'Inbox' },
    alerts: { badges: 'Quiet badges', grouped: 'Grouped alerts' },
  };
  function options(field) {
    return Object.entries(choices[field]).map(([id, label]) => `"${id}" (${label})`).join(' or ');
  }
  function check(field, value) {
    if (field === 'close_seconds') throw Error('Rename navigation.close_seconds to park_seconds (Keep parked tabs).');
    if (Object.hasOwn(timers, field)) {
      if (value !== 'unlimited' && !(Number.isSafeInteger(value) && value > 0 && value <= 2147483647))
        throw Error(`${timers[field]}: use 1–2147483647 whole seconds or "unlimited".`);
    } else if (typeof value !== 'string' || !Object.hasOwn(choices[field], value)) {
      throw Error(`For navigation.${field}, use ${options(field)}.`);
    }
  }
  function legacy() {
    // Only browser preferences migrate. Studio's separate sidebar experiment also used the old key.
    const saved = JSON.parse(localStorage.getItem('gentrix.navigation.1'));
    if (!saved) return;
    if (saved.tabs === 'splits') saved.tabs = 'mini_maps';
    else if (saved.tabs === 'gallery') saved.tabs = 'detailed_maps';
    if (saved.agents === 'delegates') saved.agents = 'nested_sub_agents';
    if (Object.hasOwn(saved, 'close_seconds') && !Object.hasOwn(saved, 'park_seconds')) saved.park_seconds = saved.close_seconds;
    return saved;
  }
  return { choices, options, timers, duration, ...studyPreferences('gentrix.navigation.2', defaults, check, legacy) };
})();
