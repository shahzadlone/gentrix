'use strict';

const studyProfile = (() => {
  // Portable TOML subset. Retain original lines and replace only matching string values, never reserialize an uploaded file.
  const literal = /"(?:[^"\\\r\n]|\\.)*"|'[^'\r\n]*'/y;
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
        if (profile && (table.startsWith('bindings.') || header[1] === '[[' && ['bindings', 'appearance', 'appearance.custom', 'workspace', 'navigation'].includes(table) || header[1] === '[' && tables.has(table))) throw error('Duplicate or unsupported table');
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
          if (!table && ['bindings', 'appearance', 'workspace', 'navigation'].includes(key)) throw Error(`Use a [${key}] table, not an inline map`);
          if (table === 'workspace' && key === 'startup') doc.startup = item;
          else if (table === 'navigation') {
            if (Object.hasOwn(navigationSettings.defaults, key)) (doc.navigation ??= {})[key] = item;
            else if (scopes) throw Error('Unsupported navigation setting: ' + key);
          } else if (table === 'appearance' || table === 'appearance.custom') {
            const look = doc.appearance ??= Object.create(null);
            if (table === 'appearance.custom') (look.custom ??= Object.create(null))[key] = item;
            else if (key === 'custom') throw Error('Use [appearance.custom] for custom colors');
            else look[key] = item;
          } else if (scopes && table === 'workspace') throw Error('Only startup is supported in [workspace]');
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

const navigationSettings = (() => {
  const key = 'gentrix.navigation.1';
  const timers = { close_seconds:'Recover closed work', bay_empty_seconds:'Stop an empty Bay' };
  const defaults = { tabs:'splits', agents:'delegates', close_seconds:600, bay_empty_seconds:600 };
  function duration(value) {
    if (value === 'unlimited') return 'Unlimited';
    if (value % 3600 === 0) return value / 3600 + ' h';
    return value % 60 === 0 ? value / 60 + ' min' : value + ' s';
  }
  const choices = {
    tabs: { splits: 'Mini maps', gallery: 'Detailed maps' },
    agents: { delegates: 'Nested sub-agents', inbox: 'Inbox' },
  };
  const privateView = window !== window.parent && new URLSearchParams(location.search).has('present');
  let session;
  function resolve(input, base) {
    const result = { ...base };
    for (const field of Object.keys(defaults)) {
      if (!Object.hasOwn(input, field)) continue;
      const value = input[field];
      if (Object.hasOwn(timers, field)) {
        if (value !== 'unlimited' && !(Number.isSafeInteger(value) && value > 0 && value <= 2147483647))
          throw Error(`${timers[field]}: use 1–2147483647 whole seconds or "unlimited".`);
        result[field] = value;
        continue;
      }
      if (typeof value !== 'string' || !Object.hasOwn(choices[field], value)) {
        throw Error('Choose ' + Object.keys(choices[field]).join(' or ') + ' for navigation.' + field + '.');
      }
      result[field] = value;
    }
    return result;
  }
  function read() {
    if (session || privateView) return { ...session || defaults };
    // A retired saved choice must not invalidate a sibling preference. Imports stay strict.
    try {
      const saved = JSON.parse(localStorage.getItem(key));
      const result = { ...defaults };
      for (const field of Object.keys(defaults)) {
        if (saved && Object.hasOwn(saved,field)) {
          try { Object.assign(result, resolve({[field]:saved[field]},result)); } catch { /* Ignore this field only. */ }
        }
      }
      return result;
    }
    catch { return { ...defaults }; }
  }
  function save(values) {
    const next = resolve(values, read());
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
  return { choices, timers, duration, defaults, read, save, resolve };
})();
