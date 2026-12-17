'use strict';

// Only these local study actions can cross the import boundary. Source text stays in the dialog.
const keyBindings = (() => {
  const storageKey = 'gentrix.bindings.v1';
  const maxBytes = 256 * 1024;
  const primary = /Mac|iPhone|iPad/.test(navigator.platform) ? 'meta' : 'ctrl';
  const labels = {
    leader: 'Start leader', 'leader.send': 'Pass key to browser',
    'split.right': 'Split right', 'split.down': 'Split down', 'split.left': 'Split left', 'split.up': 'Split up',
    'split.window': 'Full window',
    'pane.zoom': 'Zoom / restore', 'pane.close': 'Close pane', 'pane.next': 'Next pane', 'pane.previous': 'Previous pane',
    'pane.left': 'Focus left', 'pane.down': 'Focus down', 'pane.up': 'Focus up', 'pane.right': 'Focus right',
    'resize.left': 'Resize left', 'resize.down': 'Resize down', 'resize.up': 'Resize up', 'resize.right': 'Resize right',
    'pane.rotate': 'Rotate panes', 'pane.equalize': 'Balance panes',
    'tab.new': 'New terminal tab', 'tab.picker': 'Choose new tab', 'tab.list': 'All tabs', 'tab.close': 'Close tab',
    'tab.next': 'Next tab', 'tab.previous': 'Previous tab', 'tab.rename': 'Rename tab',
    'task.next': 'Next task', 'task.previous': 'Previous task', 'task.new': 'New task',
    palette: 'Search & commands', 'sidebar.toggle': 'Toggle sidebar', 'review.open': 'Review changes',
    'attention.next': 'Next waiting task', 'terminal.open': 'Show terminal', 'preview.open': 'Show preview',
    'files.open': 'Show files', 'settings.open': 'Settings', 'navigation.back': 'Go back',
  };
  for (let i = 1; i <= 9; i++) {
    labels['tab.' + i] = 'Tab ' + i;
    labels['task.' + i] = 'Task ' + i;
  }
  const calls = {
    'tab.new': 'addTab:Terminal', 'tab.picker': 'newTab', 'tab.list': 'tabs', 'task.new': 'new',
    palette: 'find', 'sidebar.toggle': 'nav', 'review.open': 'changes', 'terminal.open': 'view:Terminal',
    'preview.open': 'view:Preview', 'files.open': 'view:Files', 'settings.open': 'settings', 'navigation.back': 'back',
  };
  function run(action) {
    if (calls[action]) return act(calls[action]);
    const task = currentTask();
    if (action === 'attention.next') {
      const waiting = inbox();
      const next = waiting[(waiting.indexOf(task) + 1) % waiting.length];
      return act(next ? 'inboxTask:' + tasks.indexOf(next) : 'inbox');
    }
    if (action === 'tab.close' || action === 'tab.rename') return act(action.slice(4) + 'Tab:' + task.active.id);
    const [type, step] = action.split('.');
    if (type !== 'task' && type !== 'tab') return paneAction(action);
    const list = type === 'task' ? tasks : task.tabs;
    const i = list.indexOf(type === 'task' ? task : task.active);
    const index = step === 'next' ? (i + 1) % list.length : step === 'previous' ? (i + list.length - 1) % list.length : Number(step) - 1;
    if (list[index]) act(type === 'task' ? 'task:' + index : 'switchTab:' + list[index].id);
    else $('notice').textContent = `No ${type} ${step}`;
  }

  const sources = {
    tmux: ['tmux', '.tmux.conf · prefix, bind-key, unbind-key and root keys', `set -g prefix C-b
bind % split-window -h -c "#{pane_current_path}"
bind '"' split-window -v
bind '|' splitw -h
bind - splitw -v
bind c new-window
bind z resize-pane -Z
bind x kill-pane
bind o select-pane -t :.+
bind Up select-pane -U
bind Down select-pane -D
bind Left select-pane -L
bind Right select-pane -R
bind C-o rotate-window
bind = select-layout tiled
bind h select-pane -L
bind j select-pane -D
bind k select-pane -U
bind l select-pane -R
bind -r H resize-pane -L 5
bind -r J resize-pane -D 5
bind -r K resize-pane -U 5
bind -r L resize-pane -R 5
bind n next-window
bind p previous-window
bind w choose-tree -w
bind C-b send-prefix`],
    rex: ['Rex', 'init.lua · literal rex.bind and rex.unbind calls only', `rex.bind("ctrl+b>d", "pane.split", { direction = "right" })
rex.bind("ctrl+b>shift+d", "pane.split.down")
rex.bind("ctrl+b>z", "pane.zoom")
rex.bind("ctrl+b>t", "client.tab.new")
rex.bind("ctrl+b>n", "client.tab.next")
rex.bind("ctrl+b>left", "pane.focus.left")
rex.bind("ctrl+b>right", "pane.focus.right")
rex.bind("ctrl+alt+left", "pane.resize", { direction = "left" })`],
    t3: ['T3', '~/.t3/userdata/keybindings.json · key / command / when', `[
  { "key": "mod+alt+t", "command": "terminal.new" },
  { "key": "mod+alt+d", "command": "terminal.split" },
  { "key": "mod+alt+shift+d", "command": "terminal.splitVertical" },
  { "key": "mod+alt+j", "command": "thread.next" },
  { "key": "mod+alt+k", "command": "thread.previous" },
  { "key": "mod+g", "command": "terminal.toggle", "when": "!terminalFocus" }
]`],
    orca: ['Orca', '~/.orca/keybindings.json · action IDs, arrays and platform overrides', `{
  "version": 1,
  "keybindings": {
    "terminal.splitRight": "Mod+Alt+D",
    "terminal.splitDown": "Mod+Alt+Shift+D",
    "terminal.focusNextPane": ["Alt+J", "Alt+L"],
    "terminal.focusPreviousPane": "Alt+H",
    "terminal.expandPane": "Alt+Z",
    "terminal.equalizePaneSizes": "Alt+=",
    "tab.newTerminal": "Mod+Alt+T"
  }
}`],
    herdr: ['Herdr', 'config.toml · [keys] strings or arrays, or desktop keys.json', `[keys]
prefix = "ctrl+b"
split_vertical = "prefix+v"
split_horizontal = "prefix+-"
new_tab = "prefix+c"
next_tab = "prefix+n"
previous_tab = "prefix+p"
zoom = "prefix+z"
close_pane = "prefix+x"
focus_pane_left = ["prefix+h", "alt+h"]
focus_pane_down = "prefix+j"
focus_pane_up = "prefix+k"
focus_pane_right = "prefix+l"
resize_pane_left = "prefix+shift+h"
resize_pane_right = "prefix+shift+l"`],
    profile: ['Gentrix', 'keel.toml · review shortcuts, appearance and first pane independently', `schema = 1
preset = "daily-1"

[workspace]
startup = "Terminal"

[appearance]
theme = "Source"
background = "Matrix"

[bindings]
"ctrl+b" = "leader"
"primary+k" = "palette"
"primary+shift+n" = "attention.next"
"leader z" = "pane.zoom"
"leader r" = "review.open"
"leader leader" = "leader.send"`],
  };

  // Canonical, layout-sensitive character chords. A leader leaf can be printable; a global key cannot.
  const modifiers = { control: 'ctrl', c: 'ctrl', m: 'alt', s: 'shift', opt: 'alt', option: 'alt', cmd: 'meta', command: 'meta', super: 'meta', win: 'meta', mod: 'primary', cmdorctrl: 'primary', commandorcontrol: 'primary' };
  const order = ['primary', 'ctrl', 'meta', 'alt', 'shift'];
  const aliases = { return: 'enter', spacebar: 'space', pgup: 'pageup', pgdn: 'pagedown', bspace: 'backspace', del: 'delete', plus: '+', minus: '-', equal: '=', comma: ',', period: '.', slash: '/', backslash: '\\', semicolon: ';', quote: "'", bracketleft: '[', bracketright: ']', backquote: '`' };
  const shifted = '~!@#$%^&*()_+{}|:"<>?';
  const bases = "`1234567890-=[]\\;',./";
  function chord(input, tmux = false) {
    const mods = new Set();
    let key = input.trim();
    for (let m; (m = /^([a-z]+)[+-]/i.exec(key));) {
      const name = m[1].toLowerCase();
      const mod = modifiers[name] || name;
      if (!order.includes(mod) || mods.has(mod)) return '';
      mods.add(mod);
      key = key.slice(m[0].length);
    }
    if (mods.has('primary') && (mods.has('ctrl') || mods.has('meta'))) return '';
    if (tmux && /^[A-Z]$/.test(key) && !mods.has('ctrl')) mods.add('shift');
    key = key.toLowerCase().replace(/^arrow(?=left|right|up|down)/, '');
    if (Object.hasOwn(aliases, key)) key = aliases[key];
    if (!/^(?:[!-~]|enter|space|tab|backspace|delete|insert|left|right|up|down|home|end|pageup|pagedown|f(?:[1-9]|1\d|2[0-4]))$/.test(key)) return '';
    if (key.length === 1 && mods.has('shift') && (bases.includes(key) || shifted.includes(key))) {
      if (bases.includes(key)) key = shifted[bases.indexOf(key)];
      mods.delete('shift');
    }
    return [...order.filter(m => mods.has(m)), key].join('+');
  }
  function normalize(input) {
    const leaf = /^(?:leader\s+|prefix\+)(.+)$/i.exec(input.trim());
    if (!leaf) return chord(input);
    const key = leaf[1].toLowerCase() === 'leader' ? 'leader' : chord(leaf[1]);
    return key && 'leader ' + key;
  }
  const physical = key => key.replace(/\bprimary\+/, primary + '+');
  const direct = key => /^(?:primary\+|ctrl\+|meta\+|alt\+|(?:shift\+)?f\d+$)/.test(key);
  const placements = new Map([
    ['alt+shift+left', 'split.left'], ['alt+shift+right', 'split.right'],
    ['alt+shift+up', 'split.up'], ['alt+shift+down', 'split.down'], ['alt+shift+w', 'split.window'],
  ]);
  const readable = key => physical(key).replace(/(^|\+)[a-z]/g, s => s.toUpperCase());
  const reserved = key => /^(ctrl|meta)\+(shift\+)?(?:[wtn]|tab)$|^meta\+[qh]$|^alt\+(?:tab|f4)$/.test(key);
  const editing = key => /^(ctrl|meta)\+(shift\+)?(?:[cvxzyuw]|backspace|delete|insert|left|right|up|down|home|end)$|^(shift|alt)\+(insert|delete|backspace|left|right|up|down)$/.test(key);
  function warning(key) {
    const hit = physical(key).replace(/^leader /, '');
    if (/^(ctrl|meta)\+k$|^alt\+[ton]$/.test(hit)) return 'Overrides a studio shortcut';
    if (/^(ctrl|meta)\+(shift\+)?(?:[0-9a-z+\-=]|tab|pageup|pagedown|\[|\])$|^alt\+(left|right|f4|tab|d)$|^f\d+$/.test(hit)) return 'Browser or OS may take this key';
    return '';
  }
  const lookup = (map, name) => Object.hasOwn(map, name) ? map[name] : '';
  const direction = { L: 'left', R: 'right', U: 'up', D: 'down' };

  // Quote-aware tokenization, not a shell. Reject command chains, flags and trailing programs we can't model.
  function words(line) {
    const tokens = [];
    let token = '', quote = '', started = false;
    for (let i = 0; i < line.length; i++) {
      const c = line[i];
      if (c === '\\' && quote !== "'") {
        if (++i === line.length || line[i] === ';') return null;
        token += line[i];
      } else if (quote) {
        if (c === quote) quote = '';
        else token += c;
      } else if (c === '#' && !started && line[i + 1] !== '{') break;
      else if (c === ';') return null;
      else if (c === '"' || c === "'") quote = c;
      else if (/\s/.test(c)) {
        if (started) tokens.push(token);
        token = ''; started = false;
        continue;
      } else token += c;
      started = true;
    }
    if (started) tokens.push(token);
    return quote ? null : tokens;
  }
  function flags(args, switches, values = '') {
    const out = {};
    while (/^-.+/.test(args[0])) {
      const group = args.shift().slice(1);
      if (group === '-') break;
      for (let i = 0; i < group.length; i++) {
        const f = group[i];
        if (switches.includes(f)) out[f] = true;
        else if (values.includes(f)) {
          out[f] = group.slice(i + 1) || args.shift();
          if (!out[f]) return null;
          break;
        } else return null;
      }
    }
    return out;
  }
  function tmuxCommand(args) {
    if (args.length === 1 && args[0].includes(' ')) args = words(args[0]) || [];
    if (args[0] === '{' && args.at(-1) === '}') args = args.slice(1, -1);
    const command = args.shift();
    if (['split-window', 'splitw', 'new-window', 'neww'].includes(command)) {
      const split = command.startsWith('split');
      const f = split ? flags(args, 'hvbdZf', 'cpl') : flags(args, 'ad', 'cn');
      if (!f || args.length || (f.h && f.v)) return ['', 'Program, target or unsupported flags · not run'];
      const action = split ? 'split.' + (f.h ? (f.b ? 'left' : 'right') : (f.b ? 'up' : 'down')) : 'tab.new';
      return [action, Object.keys(f).some(k => !'hvb'.includes(k)) ? 'Uses studio defaults for path, size and focus' : ''];
    }
    if (['resize-pane', 'resizep', 'select-pane', 'selectp'].includes(command)) {
      const resize = command.startsWith('resize');
      const f = flags(args, 'LRUDZ', 't');
      if (!f) return [];
      if (!resize && f.t && !args.length) return [lookup({ ':.+': 'pane.next', ':.-': 'pane.previous', '.+': 'pane.next', '.-': 'pane.previous' }, f.t)];
      if (f.t) return [];
      const dirs = Object.keys(f).filter(k => direction[k]);
      if (resize && f.Z && !args.length && !dirs.length) return ['pane.zoom'];
      if (dirs.length !== 1 || args.length > 1 || (args.length && (!resize || !/^\d+$/.test(args[0])))) return [];
      return [(resize ? 'resize.' : 'pane.') + direction[dirs[0]], args.length ? 'Studio step size · hold to resize' : ''];
    }
    if (['select-layout', 'selectl'].includes(command) && /^(even-horizontal|even-vertical|tiled)$/.test(args[0]) && args.length === 1) return ['pane.equalize', 'Balances the current tree'];
    if (['choose-tree', 'choose-window'].includes(command) && args.every(a => /^-[wZ]+$/.test(a))) return ['tab.list'];
    if (['confirm-before', 'confirm'].includes(command)) return ['', 'Confirmation is not portable · choose a replacement'];
    if (['if-shell', 'if'].includes(command)) return ['', 'Conditional shell rule · choose a global replacement'];
    if (['run-shell', 'run', 'send-keys', 'send', 'source', 'source-file', 'display-popup', 'popup'].includes(command)) return ['', 'Command, file or keystrokes · never run'];
    if (args.length) return [];
    return [lookup({
      'kill-pane': 'pane.close', killp: 'pane.close', 'kill-window': 'tab.close', killw: 'tab.close',
      'next-window': 'tab.next', next: 'tab.next', 'previous-window': 'tab.previous', prev: 'tab.previous',
      'rotate-window': 'pane.rotate', rotatew: 'pane.rotate', 'send-prefix': 'leader.send',
      'choose-session': 'palette', 'list-windows': 'tab.list', 'rename-window': 'tab.rename',
    }, command)];
  }
  function tmuxRows(text, add) {
    let depth = 0;
    for (const raw of text.replace(/\\\r?\n/g, ' ').split('\n')) {
      const line = raw.trim();
      if (!line || line.startsWith('#')) continue;
      if (/^%if\b/.test(line)) depth++;
      if (depth || /^%(?:else|elif|endif)\b/.test(line)) {
        add(line, '', '', 'Conditional block · not evaluated');
        if (/^%endif\b/.test(line)) depth = Math.max(0, depth - 1);
        continue;
      }
      const args = words(line);
      if (!args) { add(line, '', '', 'Malformed quoting or command chain · not run'); continue; }
      if (args[0] === 'tmux') args.shift();
      const op = args.shift();
      if (op === 'set' || op === 'set-option') {
        const options = flags(args, 'gq');
        if (options && args.length === 2 && /^prefix2?$/.test(args[0]) && args[1] !== 'None') add(line, chord(args[1], true), 'leader');
        else add(line, '', '', 'Setting · not a supported prefix');
        continue;
      }
      if (!/^(?:un)?bind(?:-key)?$/.test(op)) { add(line, '', '', 'Not a binding · never executed'); continue; }
      const unbind = op.startsWith('un');
      const f = flags(args, unbind ? 'nq' : 'nr', 'TN');
      if (!f || !args.length) { add(line, '', '', 'Unsupported flags or missing key'); continue; }
      const leaf = chord(args.shift(), true);
      const key = leaf && (f.n || f.T === 'root' ? leaf : 'leader ' + leaf);
      if (f.T && !['root', 'prefix'].includes(f.T)) { add(line, key, '', 'Key table “' + f.T + '” is not global'); continue; }
      const [action, note] = unbind && !args.length ? ['remove'] : tmuxCommand(args);
      add(line, key, action, note || (action && f.r ? 'Repeat by holding a resize key' : ''));
    }
  }

  const rex = {
    'pane.zoom': 'pane.zoom', 'pane.close': 'pane.close', 'pane.balance': 'pane.equalize',
    'pane.focus_next': 'pane.next', 'pane.focus_previous': 'pane.previous', 'client.palette.toggle': 'palette',
    'client.tab.new': 'tab.new', 'client.tab.next': 'tab.next', 'client.tab.previous': 'tab.previous',
    'client.tab.close': 'tab.close', 'client.tab.rename': 'tab.rename',
  };
  function rexRows(text, add) {
    const prefixes = new Set();
    let block = false;
    for (const raw of text.replace(/\{[ \t\r\n]*((?:direction|amount|index)\s*=[^{}]*)\}/g, s => s.replace(/\r?\n/g, ' ')).split('\n')) {
      const line = raw.trim();
      if (!line || line.startsWith('--') && !line.startsWith('--[[')) continue;
      const match = /^rex\.(bind|unbind)\(\s*(["'])([^"']+)\2\s*(?:,\s*(["'])([\w.]+)\4\s*(?:,\s*\{([^{}]*)\}\s*)?)?\)\s*;?\s*(?:--.*)?$/.exec(line);
      if (!match) {
        if (/^(?:if |for |while |function |--\[\[)|\bfunction\s*\(/.test(line)) block = true;
        add(line, '', '', 'Lua or dynamic call · never evaluated');
        if (/^(?:end\b|\]\])/.test(line)) block = false;
        continue;
      }
      const [, op, , sequence, , name, args] = match;
      const keys = sequence.split('>').map(k => chord(k));
      if (keys.length > 2 || keys.includes('') || block) { add(line, '', '', 'Unsupported sequence, physical key or Lua scope'); continue; }
      if (keys.length === 2 && !prefixes.has(keys[0])) {
        add('Rex sequence · ' + keys[0], keys[0], 'leader', prefixes.size ? 'All leaders share one table' : '', prefixes.size > 0);
        prefixes.add(keys[0]);
      }
      const key = keys.length === 2 ? 'leader ' + keys[1] : keys[0];
      if (op === 'unbind') { add(line, key, name ? '' : 'remove', name ? 'Action-specific unbind · review manually' : ''); continue; }
      let action = lookup(rex, name);
      const dir = /^(?:pane\.(split|focus|resize))(?:\.(left|right|up|down))?$/.exec(name);
      const spec = /^\s*direction\s*=\s*(["'])(left|right|up|down)\1\s*(?:,\s*amount\s*=\s*\d+\s*)?,?\s*$/.exec(args);
      if (dir && (dir[2] && args === undefined || !dir[2] && spec)) action = (dir[1] === 'focus' ? 'pane' : dir[1]) + '.' + (dir[2] || spec[2]);
      else if (name === 'client.tab.goto' && /^\s*index\s*=\s*[1-9]\s*,?\s*$/.test(args)) action = 'tab.' + args.match(/[1-9]/)[0];
      else if (args !== undefined) action = '';
      add(line, key, action, action && args?.includes('amount') ? 'Uses studio resize steps' : '');
    }
  }

  const t3 = {
    'commandPalette.toggle': 'palette', 'terminal.toggle': 'terminal.open', 'terminal.split': 'split.right',
    'terminal.splitVertical': 'split.down', 'terminal.new': 'tab.new', 'terminal.close': 'tab.close',
    'terminal.previous': 'tab.previous', 'terminal.next': 'tab.next', 'thread.previous': 'task.previous',
    'thread.next': 'task.next', 'chat.new': 'task.new', 'diff.toggle': 'review.open', 'preview.toggle': 'preview.open',
    'sidebar.toggle': 'sidebar.toggle', 'navigation.back': 'navigation.back', 'filePicker.toggle': 'files.open',
  };
  const orca = {
    'worktree.palette': 'palette', 'sidebar.left.toggle': 'sidebar.toggle', 'sidebar.explorer.toggle': 'files.open',
    'sidebar.sourceControl.toggle': 'review.open', 'tab.newTerminal': 'tab.new', 'tab.close': 'tab.close',
    'tab.nextAllTypes': 'tab.next', 'tab.previousAllTypes': 'tab.previous', 'tab.rename': 'tab.rename',
    'terminal.expandPane': 'pane.zoom', 'terminal.equalizePaneSizes': 'pane.equalize', 'terminal.closePane': 'pane.close',
    'terminal.splitRight': 'split.right', 'terminal.splitDown': 'split.down',
    'terminal.focusNextPane': 'pane.next', 'terminal.focusPreviousPane': 'pane.previous',
  };
  const herdr = {
    prefix: 'leader', split_vertical: 'split.right', split_horizontal: 'split.down', close_pane: 'pane.close', zoom: 'pane.zoom',
    cycle_pane_next: 'pane.next', cycle_pane_previous: 'pane.previous', new_tab: 'tab.new', close_tab: 'tab.close',
    next_tab: 'tab.next', previous_tab: 'tab.previous', rename_tab: 'tab.rename', toggle_sidebar: 'sidebar.toggle',
    next_workspace: 'task.next', previous_workspace: 'task.previous', goto: 'palette', settings: 'settings.open',
  };
  const desktop = {
    'tab.new': 'tab.new', 'tab.next': 'tab.next', 'tab.prev': 'tab.previous', 'tab.close': 'tab.close', 'tab.rename': 'tab.rename',
    'pane.close': 'pane.close', 'pane.zoom': 'pane.zoom', 'space.next': 'task.next', 'space.prev': 'task.previous',
    'app.palette': 'palette', 'app.settings': 'settings.open', 'layout.toggle:sidebar': 'sidebar.toggle',
  };
  for (const d of Object.values(direction)) {
    herdr['focus_pane_' + d] = desktop['pane.go:' + d] = 'pane.' + d;
    herdr['resize_pane_' + d] = 'resize.' + d;
    desktop['pane.split:' + d] = 'split.' + d;
  }
  for (let i = 1; i <= 9; i++) {
    t3['thread.jump.' + i] = desktop['space.select:' + i] = 'task.' + i;
    desktop['tab.select:' + i] = 'tab.' + i;
  }
  const object = v => v && typeof v === 'object' && !Array.isArray(v);
  function jsonRows(text, format, add) {
    const data = JSON.parse(text);
    if (format === 't3') {
      if (!Array.isArray(data)) throw Error('T3 expects a JSON array of { "key": …, "command": … } rules.');
      for (const rule of data) {
        const conditional = object(rule) && Object.keys(rule).some(k => k !== 'command' && k !== 'key');
        const action = typeof rule?.command === 'string' && lookup(t3, rule.command);
        add(JSON.stringify(rule), rule?.key, action, conditional ? 'Condition or extra fields dropped · select only to make global' : '', conditional);
      }
      return;
    }
    if (!object(data)) throw Error('Expected a JSON object of shortcuts.');
    function section(entries, scope) {
      if (!object(entries)) { add(scope + ': ' + JSON.stringify(entries), '', '', 'Expected a key map'); return; }
      const scoped = scope && scope !== 'global';
      for (const [id, value] of Object.entries(entries)) {
        const keys = format === 'herdr' ? [id] : Array.isArray(value) && value.length ? value : [value];
        for (const key of keys) {
          const command = format === 'herdr' ? value : id;
          const action = typeof command === 'string' && typeof key === 'string' && lookup(format === 'herdr' ? desktop : orca, command);
          const raw = `${scope ? scope + ' · ' : ''}${id}: ${JSON.stringify(format === 'herdr' ? value : key)}`;
          add(raw, key, action, scoped ? 'Scope dropped · select only to make global' : '', scoped);
        }
      }
    }
    if (format === 'herdr') {
      for (const [scope, entries] of Object.entries(data)) section(entries, scope);
    } else {
      if ('version' in data && data.version !== 1) throw Error('Only Orca keybindings version 1 is supported.');
      if ('keybindings' in data) section(data.keybindings, '');
      if ('platforms' in data) {
        if (!object(data.platforms)) throw Error('Expected an object for platforms.');
        for (const [platform, entries] of Object.entries(data.platforms)) section(entries, 'platforms.' + platform);
      }
      section(Object.fromEntries(Object.entries(data).filter(([k]) => !['version', '$schema', 'keybindings', 'platforms', 'migrations'].includes(k))), '');
    }
  }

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
  function toml(text, format, add, scopes) {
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
        if (profile && (table.startsWith('bindings.') || header[1] === '[[' && ['bindings', 'appearance', 'appearance.custom', 'workspace'].includes(table) || header[1] === '[' && tables.has(table))) throw error('Duplicate or unsupported table');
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
          if (!table && ['bindings', 'appearance', 'workspace'].includes(key)) throw Error(`Use a [${key}] table, not an inline map`);
          if (table === 'workspace' && key === 'startup') doc.startup = item;
          else if (table === 'appearance' || table === 'appearance.custom') {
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
          if (add) add(line, key, Object.hasOwn(labels, item) ? item : '');
        } else {
          for (const trigger of Array.isArray(item) && item.length ? item : [item]) {
            if (typeof trigger === 'string' && ['switch_tab', 'switch_workspace'].includes(key) && /1\.\.9$/.test(trigger)) {
              for (let n = 1; n <= 9; n++) add(line, trigger.replace('1..9', n), (key === 'switch_tab' ? 'tab.' : 'task.') + n);
            } else add(line, trigger, lookup(herdr, key));
          }
        }
      } catch (e) {
        if (profile) throw error(e.message);
        add(line, '', '', e.message);
      }
    }
    return doc;
  }
  function encode(value) {
    if (Array.isArray(value)) return '[' + value.map(encode).join(', ') + ']';
    if (object(value)) return '{ ' + Object.entries(value).map(([k, v]) => k + ' = ' + encode(v)).join(', ') + ' }';
    return JSON.stringify(value).replace(/\x7f/g, '\\u007f');
  }
  const entry = (key, action) => encode(key) + ' = ' + encode(action);
  function freshProfile() {
    const table = (name, values) => '[' + name + ']\n' + Object.entries(values).map(([k, v]) => `${k} = ${encode(v)}`).join('\n');
    const { custom, ...look } = appearance.profile();
    const layout = paneWorkspace.profile();
    return ['schema = 1\npreset = "daily-1"', table('workspace', { startup: workspaceSettings.startup() }),
      table('appearance', look), custom && table('appearance.custom', custom),
      layout && table('layout.current', layout), '[bindings]\n' + active.map(pair => entry(...pair)).join('\n')].filter(Boolean).join('\n\n') + '\n';
  }
  function mergeProfile(text) {
    const doc = toml(text, 'profile');
    if (!doc.schema) throw Error('Use an existing schema = 1 profile, or create a new profile.');
    const extra = [];
    const existing = new Map([...doc.entries.keys()].map(key => [physical(key), key]));
    let changed = 0;
    for (const [key, action] of active) {
      const old = doc.entries.get(key);
      if (!old && existing.has(physical(key))) throw Error(`${key} conflicts with ${existing.get(physical(key))} on this device. Edit the existing shortcut first.`);
      if (!old) extra.push(entry(key, action));
      else if (old.item !== action) {
        const line = doc.lines[old.i];
        doc.lines[old.i] = line.slice(0, old.start) + encode(action) + line.slice(old.end);
        changed++;
      }
    }
    if (doc.insert === undefined) doc.lines.push('[bindings]', ...extra, '');
    else doc.lines.splice(doc.insert, 0, ...extra);
    return { text: doc.lines.join(doc.newline), summary: `${extra.length} added · ${changed} updated · all other entries retained` };
  }

  let active = [], live = new Map(), pending = 0, held, loaded = true;
  function compile(pairs) {
    if (!Array.isArray(pairs)) throw Error('Expected a list of bindings');
    const map = new Map();
    for (const [key, action] of pairs) {
      const id = physical(key);
      if (!key || key !== normalize(key) || typeof action !== 'string' || !Object.hasOwn(labels, action) || map.has(id) ||
          (!direct(key) && !key.startsWith('leader ')) || action === 'leader' && !direct(key)) throw Error('Invalid or conflicting binding');
      map.set(id, action);
    }
    const leaders = [...map].filter(([, action]) => action === 'leader');
    for (const [key] of map) {
      if (key.startsWith('leader ') && !leaders.length) throw Error('Select a leader or change the prefixed shortcuts');
    }
    if (map.has('leader leader') && leaders.some(([key]) => map.has('leader ' + key))) throw Error('Double leader conflicts with a leader shortcut');
    return map;
  }
  try {
    const saved = JSON.parse(localStorage.getItem(storageKey) || '[]');
    live = compile(saved); active = saved;
  } catch { loaded = false; }
  // Prefer a user's reachable chord. A custom claim on a default key also hides its old hint.
  function hint(command) {
    let prefix;
    for (const [key, action] of live) {
      if (action !== command) continue;
      if (key.startsWith('leader ')) {
        if (prefix === undefined) {
          prefix = '';
          for (const [k, a] of live) {
            if (a === 'leader' && !reserved(k) && !editing(k)) { prefix = k; break; }
          }
        }
        const leaf = key.slice(7) === 'leader' ? prefix : key.slice(7);
        if (prefix && !reserved(leaf) && !editing(leaf)) return readable(prefix) + ' → ' + readable(leaf);
      } else if (!reserved(key) && !editing(key)) return readable(key);
    }
    for (const [key, action] of placements) if (action === command && !live.has(key)) return readable(key);
    return '';
  }
  function cancel() {
    clearTimeout(pending); pending = 0; held = null;
    $('kbLeader')?.remove();
  }
  window.addEventListener('blur', cancel);
  document.addEventListener('pointerdown', cancel);
  document.addEventListener('compositionstart', cancel);
  document.addEventListener('keyup', e => { if (held?.code === e.code) held = null; });
  function handle(event) {
    if (event.defaultPrevented || !live.size && !(event.altKey && event.shiftKey)) return false;
    const target = event.target;
    const composer = target.matches?.('.compose .draft-input');
    const editor = composer || target.matches?.('.term-pane .shell-input');
    if (event.isComposing || event.keyCode === 229 || event.getModifierState('AltGraph') || event.key === 'Dead' ||
        document.querySelector('dialog[open]') || !editor && (target.isContentEditable || target.closest?.('input, textarea, select, [role="textbox"]'))) {
      cancel(); return false;
    }
    if (['Control', 'Meta', 'Alt', 'Shift'].includes(event.key)) return false;
    if (pending && event.key === 'Escape') { cancel(); return true; }
    // Option can produce a non-ASCII character in place of the intended letter on macOS.
    const letter = event.altKey && /^[^\x00-\x7f]$/.test(event.key) && /^Key[A-Z]$/.test(event.code) ? event.code.slice(3) : event.key;
    const key = chord((event.ctrlKey ? 'ctrl+' : '') + (event.metaKey ? 'meta+' : '') + (event.altKey ? 'alt+' : '') +
      (event.shiftKey ? 'shift+' : '') + (letter === ' ' ? 'space' : letter));
    if (reserved(key) || editor && (target.selectionStart !== target.selectionEnd || editing(key) ||
        target.value && /^(ctrl|meta)\+a$/.test(key)) || /^(ctrl|meta)\+(shift\+)?c$/.test(key) && !window.getSelection().isCollapsed) {
      cancel(); return false;
    }
    if (!pending && !event.repeat && !direct(key)) return false;
    if (event.repeat) {
      if (held?.code !== event.code) return false;
      run(held.action);
      return true;
    }
    let action = live.get(key) || placements.get(key);
    if (pending) {
      action = live.get('leader ' + key) || (action === 'leader' && live.get('leader leader'));
      cancel();
    }
    if (!action || action === 'leader.send' || composer && action !== 'leader' && !action.startsWith('split.')) return false;
    if (action === 'leader') {
      const hint = document.createElement('div');
      hint.id = 'kbLeader'; hint.role = 'status';
      hint.textContent = readable(key) + ' · Leader active · Esc to cancel';
      document.body.append(hint);
      pending = setTimeout(cancel, 2200);
    } else {
      if (action.startsWith('resize.')) held = { code: event.code, action };
      run(action);
    }
    return true;
  }

  let format, source, rows, profileText, mode, plan;
  const budgetError = 'More than 512 rules. Import a smaller section at a time.';
  function parse(text, kind, scopes) {
    if (!text.trim()) throw Error(scopes ? 'Paste the agent’s plain TOML reply first.' : 'Paste your shortcuts, open a local file or load the starter.');
    if (new Blob([text]).size > maxBytes) throw Error('Choose a file or selection under 256 KiB.');
    rows = []; profileText = '';
    let settings = [];
    function add(raw, input, action, note = '', hold = false) {
      if (rows.length >= 512) throw Error(budgetError);
      const key = typeof input === 'string' ? normalize(input) : '';
      rows.push({ raw, key: key || (typeof input === 'string' ? input : ''), action: action || '', note, hold,
        checked: Boolean(!hold && action && key && (direct(key) || key.startsWith('leader '))) });
    }
    if (kind === 'tmux') tmuxRows(text, add);
    else if (kind === 'rex') rexRows(text, add);
    else if (kind === 'profile' || kind === 'herdr' && !text.trimStart().startsWith('{')) {
      const doc = toml(text, kind, add, scopes);
      if (kind === 'profile') {
        if (scopes && !doc.schema) throw Error('The reply must start with schema = 1.');
        if (doc.schema && !scopes) profileText = text;
        settings = profileSettings(doc);
      }
    } else jsonRows(text, kind, add);
    if (!rows.length && !settings.length) throw Error(kind === 'profile' ? 'No supported bindings, appearance or startup settings found.' : 'No shortcut rows found. Check the source format or load the starter.');
    if (rows.some(r => r.action && r.action !== 'remove' && r.key.startsWith('leader ')) && !rows.some(r => r.action === 'leader')) {
      if (rows.length >= 512) throw Error(budgetError);
      rows.unshift({ raw: 'Default prefix · change if needed', key: 'ctrl+b', action: 'leader', checked: true });
    }
    const seen = new Map();
    for (const row of rows) {
      if (!row.checked) continue;
      const id = physical(row.key);
      const previous = seen.get(id);
      if (previous) {
        previous.checked = false;
        previous.note = 'Overridden later in this source';
      }
      seen.set(id, row);
    }
    return settings;
  }

  // A settings section is a separate opt-in, not a side effect of selecting a key.
  function profileSettings(doc) {
    const settings = [];
    function section(id, label, prepare) {
      try {
        if (!doc.schema) throw Error('Start the profile with schema = 1 to import settings.');
        settings.push({ id, label, ...prepare() });
      } catch (e) { settings.push({ id, label, error: e.message }); }
    }
    if (doc.appearance) section('kbAppearance', 'Appearance', () => {
      const current = appearance.profile();
      const raw = doc.appearance;
      const unknown = Object.keys(raw).filter(key => !Object.hasOwn(current, key));
      if (unknown.length) throw Error('Unsupported appearance fields: ' + unknown.join(', '));
      const next = appearance.fromProfile(raw);
      const differences = [];
      function compare(before, after, path = '') {
        for (const [key, value] of Object.entries(after)) {
          if (object(value)) compare(before[key], value, key + '.');
          else if (before[key] !== value) differences.push(`${path}${key}: ${before[key]} → ${value}`);
        }
      }
      compare(current, next);
      return {
        summary: `${next.theme} · ${next.background} · ${next.motion}`,
        detail: 'Replaces appearance now. Missing fields use defaults.',
        differences,
        apply: () => appearance.install(next),
      };
    });
    if (doc.startup !== undefined) section('kbStartup', 'First pane', () => {
      const next = workspaceSettings.validateStartup(doc.startup);
      return {
        summary: `${workspaceSettings.startup()} → ${next}`,
        detail: 'On next load. Current tabs and drafts stay open.',
        apply: () => workspaceSettings.installStartup(next),
      };
    });
    return settings;
  }
  function settingMarkup({ id, label, error, summary, detail, differences }) {
    const changes = differences?.length ? `<details><summary>View ${differences.length} changes</summary>
      <code>${differences.map(esc).join('<br>')}</code></details>` : '';
    return `<div class="kb-setting"><label><input type="checkbox" id="${id}" ${error ? 'disabled' : ''}>
      <strong>${label}</strong>${error ? `<small class="kb-invalid">${esc(error)}</small>` : `<span>${esc(summary)}</span><small>${detail}</small>`}</label>${changes}</div>`;
  }

  // Preview, activation and export use the same normalized key/action pairs.
  const btn = (id, label, cls = '') => `<button class="btn ${cls}" id="${id}">${label}</button>`;
  const file = id => `<label class="btn kb-file">Open file<input type="file" id="${id}"></label>`;
  const status = '<p id="kbError" role="alert"></p>';
  function page(title, html) {
    modal('Keyboard shortcuts', `<section id="kb"><div class="kb-heading"><strong>${title}</strong><small>Local only · no commands run</small>
      <a href="handbook.html#shortcuts" target="_blank" rel="noopener">Shortcut guide ${icon('arrow')}</a></div>${html}</section>`);
    $('modal').scrollTop = 0;
  }
  function onFile(id, target, next) {
    const picker = $(id);
    picker.onchange = async () => {
      const input = picker.files[0];
      if (!input) return;
      try {
        if (input.size > maxBytes) throw Error('File exceeds 256 KiB. Paste a smaller section.');
        const text = new TextDecoder('utf-8', { fatal: true }).decode(await input.arrayBuffer());
        if (!picker.isConnected) return;
        target.value = text;
        next(text);
      } catch (e) { if (picker.isConnected) $('kbError').textContent = e.message; }
      picker.value = '';
    };
  }
  function save(pairs) {
    live = compile(pairs); active = pairs;
    try {
      if (pairs.length) localStorage.setItem(storageKey, JSON.stringify(pairs));
      else localStorage.removeItem(storageKey);
      loaded = true;
    } catch { loaded = false; }
    cancel();
  }
  // One shared illustration, never a dispatch into the live workspace.
  const examples = {
    tmux: ['leader %', 'split.right'], rex: ['leader d', 'split.right'], herdr: ['leader v', 'split.right'],
    t3: ['primary+alt+d', 'split.right'], orca: ['primary+alt+d', 'split.right'], profile: ['leader z', 'pane.zoom'],
  };
  const destinations = {
    leader: ['Waiting', '2.2 s'], 'leader.send': ['Preview', 'Browser'], remove: ['close', 'Unbound'],
    'tab.picker': ['plus', 'New tab'], 'tab.list': ['layers', 'All tabs'], 'tab.rename': ['edit', 'Name'],
    'task.new': ['plus', 'Task'], 'attention.next': ['inbox', 'Waiting'], palette: ['search', 'Find'],
    'review.open': ['Changes', 'Diff'], 'terminal.open': ['Terminal', 'Shell'], 'preview.open': ['Preview', 'Browser'],
    'files.open': ['file', 'Files'], 'settings.open': ['gear', 'Settings'],
  };
  function illustrate(action) {
    const [type, step] = action.split('.');
    const vertical = step === 'up' || step === 'down';
    const first = step === 'left' || step === 'up' || step === 'previous';
    function frame(items, focused, stack = false, style = '') {
      return `<span class="kb-frame ${stack ? 'kb-stack' : ''} ${style}">${items.map((item, i) =>
        `<span${i === focused ? ' class="kb-lit"' : ''}>${item}</span>`).join('')}</span>`;
    }
    const pair = (focus, style) => frame(['A', 'B'], focus, vertical, style);
    const single = () => frame(['A'], 0);
    if (type === 'split') {
      const picker = icon('plus');
      if (step === 'window') return [single(), frame([picker], 0)];
      return [single(), frame(first ? [picker, 'A'] : ['A', picker], first ? 0 : 1, vertical)];
    }
    if (type === 'resize') return [pair(0), pair(0, first ? 'kb-less' : 'kb-more')];
    if (action === 'pane.zoom') return [pair(0), single()];
    if (action === 'pane.close') return [pair(1), single()];
    if (action === 'pane.equalize') return [pair(0, 'kb-more'), pair(0)];
    if (action === 'pane.rotate') return [pair(0), frame(['A', 'B'], 0, true)];
    if (type === 'pane') return [pair(first ? 1 : 0), pair(first ? 0 : 1)];
    if (action === 'sidebar.toggle') return [single(), frame([icon('panel'), 'A'], 1, false, 'kb-less')];
    if (action === 'tab.new') return [single(), frame(['A', icon('Terminal')], 1, false, 'kb-tabs')];
    if (action === 'tab.close') return [frame(['A', 'B'], 1, false, 'kb-tabs'), single()];
    if (destinations[action]) {
      const [glyph, text] = destinations[action];
      return [action === 'terminal.open' ? frame([icon('Preview')], 0) : single(), frame([icon(glyph) + text], 0)];
    }
    const tasks = type === 'task' || action === 'navigation.back';
    const next = step === 'next' ? 2 : step === 'previous' || step === 'back' ? 1 : Number(step);
    const items = [1, Math.max(next, 2)];
    const list = index => frame(items, index, tasks, tasks ? '' : 'kb-tabs');
    return [list(next === 1 ? 1 : 0), list(next === 1 ? 0 : 1)];
  }
  const preview = '<div id="kbPreview" role="group" aria-label="Shortcut preview"></div>';
  function showExample(key, action, prefix, state, hint) {
    const caps = key ? key.split(' ').map(part => {
      const name = readable(part === 'leader' ? prefix || 'leader' : part);
      return `<kbd>${esc(name)}</kbd>`;
    }).join(' then ') : 'Set a key';
    const result = action === 'remove' ? 'Unbind shortcut' : labels[action] || 'Choose an action';
    const frames = action ? illustrate(action).join(icon('right')) : icon('tune');
    $('kbPreview').innerHTML = `<span class="kb-frames" aria-hidden="true">${frames}</span>
      <span class="kb-sequence"><span>${caps}</span><strong>${result}</strong><small>${state}</small></span>
      <small>${hint}</small>`;
  }
  function start(message = '') {
    const count = active.length;
    page('Bring your setup', `<button class="kb-assist" id="kbAssist">${icon('agent')}
      <span><strong>Migrate with an agent</strong><small>Use your subscription to translate shortcuts, appearance or first pane.</small></span>
      ${icon('right')}</button>
      <div class="kb-tools"><strong>Import directly</strong><select aria-label="Shortcut format" id="kbFormat">${Object.entries(sources).map(([id, [name]]) => `<option value="${id}">${name}</option>`).join('')}</select>
      ${btn('kbStarter', 'Load starter')}${file('kbFile')}</div>
      ${preview}
      <label for="kbSource" id="kbPath"></label>
      <textarea id="kbSource" rows="7" spellcheck="false" autocapitalize="off" autocomplete="off"></textarea>
      <small>Open UTF-8 text up to 256 KiB or paste a section. Leave out secrets. Review before saving locally.</small>
      ${status}<div class="kb-tools">${btn('kbAdd', '+ Manual shortcut', 'ghost')}${btn('kbReview', 'Review mappings', 'primary end')}</div>
      <div class="kb-saved"><div class="kb-tools"><strong>${count ? `${count} active shortcuts` : 'Studio defaults'}</strong>
        ${count ? btn('kbEdit', 'Edit active') : ''}${btn('kbExport', 'Export profile')}${count || !loaded ? btn('kbReset', 'Reset shortcuts', 'ghost') : ''}</div>
        <small role="status">${esc(message || (loaded ? 'Reset removes custom keys only. Built-in studio shortcuts remain available.' : 'Local keys unavailable. Changes may last only until reload.'))}</small></div>`);
    const input = $('kbSource');
    $('kbFormat').value = format;
    input.value = source;
    function change() {
      format = $('kbFormat').value;
      $('kbPath').textContent = sources[format][1];
      $('kbReview').textContent = format === 'profile' ? 'Review profile' : 'Review mappings';
      const [key, action] = examples[format];
      showExample(key, action, 'ctrl+b', 'Starter example', key.startsWith('leader ')
        ? 'Press Ctrl+B (the leader), release, then press the next key within 2.2 seconds. Esc cancels.'
        : 'Press these keys together. This shortcut needs no leader.');
      input.placeholder = 'Paste here, or load this starter…\n\n' + sources[format][2];
      $('kbError').textContent = '';
    }
    change();
    $('kbFormat').onchange = change;
    $('kbStarter').onclick = () => { input.value = sources[format][2]; input.focus(); $('kbError').textContent = ''; };
    // Textareas normalize line endings; keep a file's original bytes until the user edits it.
    onFile('kbFile', input, text => { source = text; $('kbError').textContent = ''; });
    function remember() {
      if (source.replace(/\r\n?/g, '\n') !== input.value) source = input.value;
    }
    function translate(text, kind, scopes, back) {
      let settings;
      try { settings = parse(text, kind, scopes); } catch (e) { $('kbError').textContent = e.message; return; }
      review('merge', settings, back);
    }
    $('kbAssist').onclick = () => {
      remember();
      shortcutMigration({
        page, sources, initial: format, actions: Object.keys(labels),
        start: next => { if (next && !source.trim()) format = next; start(); },
        review: (text, scopes, back) => translate(text, 'profile', scopes, back),
      });
    };
    $('kbReview').onclick = () => { remember(); translate(source, format); };
    $('kbAdd').onclick = () => { remember(); rows = []; review('merge'); addRow(); };
    if (count) $('kbEdit').onclick = () => {
      remember();
      rows = active.map(([key, action]) => ({ raw: 'Active · ' + labels[action], key, action, checked: true }));
      review('replace');
    };
    $('kbExport').onclick = () => {
      remember();
      if (format === 'profile' && source.trim()) profileText = source;
      exportPage();
    };
    if ($('kbReset')) $('kbReset').onclick = () => {
      remember(); save([]);
      start(loaded ? 'Custom shortcuts cleared.' : 'Cleared for this page. Storage unavailable.');
    };
  }
  const options = Object.entries({ '': 'Choose an action…', ...labels, remove: 'Unbind shortcut' })
    .map(([value, text]) => `<option value="${value}">${text}</option>`).join('');
  let previewIndex, prefix;
  function previewRow(index) {
    const row = rows[index];
    if (!row) return;
    if (index !== previewIndex) rows[previewIndex]?.el.classList.remove('kb-previewing');
    previewIndex = index;
    row.el.classList.add('kb-previewing');
    const state = !row.checked ? 'Skipped' : row.conflict ? 'Conflict' :
      !prefix && row.normal?.startsWith('leader ') ? 'Select a leader' : 'Preview';
    showExample(row.normal, row.action, prefix, state,
      `Set <b>${esc(prefix || 'ctrl+b')}</b> to Start leader, then write <b>leader z</b>. Leaders share one table. Esc cancels. Primary = ${primary === 'meta' ? 'Command' : 'Ctrl'}.`);
  }
  function renderRow(row, i) {
    const el = document.createElement('div');
    el.className = 'kb-rule';
    el.dataset.index = i;
    el.innerHTML = `<input type="checkbox" aria-label="Include row ${i + 1}"><code dir="auto">${esc(row.raw)}</code>
      <input type="text" aria-label="Shortcut ${i + 1}" spellcheck="false" placeholder="leader z" value="${esc(row.key)}">
      <select aria-label="Action ${i + 1}">${options}</select><small></small>`;
    const [check, input, select] = el.querySelectorAll('input,select');
    check.checked = row.checked; select.value = row.action;
    check.onchange = () => { row.checked = check.checked; refresh(i); };
    input.oninput = select.onchange = () => {
      row.key = input.value; row.action = select.value;
      row.checked = check.checked = Boolean(row.key && row.action && !row.hold);
      refresh(i);
    };
    row.el = el;
    $('kbRows').append(el);
    return input;
  }
  function addRow() {
    const row = { raw: 'Manual shortcut', key: '', action: '', checked: false };
    rows.push(row); renderRow(row, rows.length - 1).focus(); refresh();
  }
  function refresh(index = previewIndex) {
    const merge = mode === 'merge';
    const existing = new Map(merge ? active.map(pair => [physical(pair[0]), pair]) : []);
    const result = new Map(existing);
    const groups = new Map();
    let count = 0, invalid = false, warningCount = 0;
    for (const row of rows) {
      row.normal = normalize(row.key);
      if (!row.normal) continue;
      const id = physical(row.normal);
      if (!groups.has(id)) groups.set(id, []);
      groups.get(id).push(row);
    }
    for (const row of rows) {
      const { el, checked, normal, action } = row;
      const id = physical(normal);
      const problem = !action ? 'Unmapped · choose a safe replacement' : !normal ? 'Enter a supported shortcut' :
        (!direct(normal) && (!normal.startsWith('leader ') || action === 'leader')) ? 'Use a modifier or prefix · plain typing is protected' : '';
      const peers = groups.get(id);
      const duplicate = peers?.length > 1;
      const conflict = duplicate && checked && peers.some(r => r !== row && r.checked);
      row.conflict = conflict;
      const old = existing.get(id)?.[1] || placements.get(id);
      const replacement = old && old !== action && action !== 'remove' ? 'Replaces ' + labels[old] : '';
      const risk = reserved(id) ? 'Reserved by the browser or OS · not dispatched' : warning(normal);
      const protection = editing(id) ? 'Editing takes priority in a shell or draft' :
        /^(ctrl|meta)\+a$/.test(id) ? 'Select all wins in a nonempty shell or draft' : '';
      const notes = [problem, conflict ? 'Conflict · select one row' : duplicate ? 'Shared key · select only one' : '',
        replacement, row.note, risk, protection, normal && row.key !== normal ? '→ ' + normal : '', action === 'leader.send' ? 'Browser fallback · no PTY' : ''].filter(Boolean);
      el.querySelector('small').textContent = notes.join(' · ') || (checked ? 'Ready' : 'Skipped');
      el.classList.toggle('kb-warn', Boolean(problem || duplicate || replacement || risk || row.hold));
      el.classList.toggle('kb-skip', !checked);
      if (!checked) continue;
      count++;
      if (problem || conflict) { invalid = true; continue; }
      if (risk || replacement || row.hold) warningCount++;
      if (action === 'remove') result.delete(id);
      else result.set(id, [normal, action]);
    }
    plan = count ? [...result.values()] : active;
    prefix = plan.find(([, action]) => action === 'leader')?.[0];
    previewRow(index);
    let error = invalid ? 'Resolve checked rows marked unmapped, invalid or conflicting.' : '';
    if (!error && plan.length > 512) error = budgetError;
    if (!error) {
      try { compile(plan); } catch (e) { error = e.message; }
    }
    $('kbError').textContent = error;
    const selected = document.querySelectorAll('#kbSettings input:checked').length;
    const keys = rows.length ? `${count} of ${rows.length} selected · ${plan.length} active after ${mode}` : '';
    $('kbSummary').textContent = [keys, selected && `${selected} setting${selected === 1 ? '' : 's'} selected`, warningCount && `${warningCount} to check`].filter(Boolean).join(' · ');
    $('kbApply').disabled = Boolean(error || !count && !selected);
    $('kbApply').textContent = warningCount ? 'Approve & apply' : selected || !rows.length ? 'Apply selected' : 'Apply shortcuts';
    $('kbAppend').disabled = rows.length >= 512;
  }
  function review(nextMode, settings = [], back = () => start()) {
    mode = nextMode;
    const onlySettings = !rows.length && settings.length;
    page(settings.length ? 'Review profile' : 'Review mappings', `
      ${settings.length ? `<section id="kbSettings"><strong>Profile settings · choose what to apply</strong>${settings.map(settingMarkup).join('')}</section>` : ''}
      <div class="kb-mappings" ${onlySettings ? 'hidden' : ''}>
        <div class="kb-tools"><select id="kbMode" aria-label="Apply mode"><option value="merge">Merge with active (${active.length})</option><option value="replace">Replace custom shortcuts</option></select>
        ${btn('kbSelect', 'Select mapped')}${btn('kbNone', 'Clear selection')}${btn('kbAppend', '+ Add', 'end')}</div>
        ${preview}
        <div id="kbRows" aria-label="Mappings"></div>
        <small>Split keys open the picker, including in drafts. Editing and IME take priority. Approve only shortcuts you trust.</small>
      </div>
      ${status}<div class="kb-tools">${btn('kbBack', 'Back', 'ghost')}<strong id="kbSummary" role="status"></strong>${btn('kbApply', 'Apply shortcuts', 'primary end')}</div>`);
    for (const setting of settings) $(setting.id).onchange = () => refresh();
    $('kbMode').value = mode;
    $('kbMode').onchange = () => { mode = $('kbMode').value; refresh(); };
    rows.forEach(renderRow);
    previewIndex = Math.max(0, rows.findIndex(row => row.checked && row.action !== 'leader'));
    function previewTarget(event) {
      const el = event.target.closest('.kb-rule');
      if (el && Number(el.dataset.index) !== previewIndex) previewRow(Number(el.dataset.index));
    }
    $('kbRows').addEventListener('focusin', previewTarget);
    $('kbRows').addEventListener('pointerover', previewTarget);
    $('kbAppend').onclick = addRow;
    function select(enabled) {
      for (const row of rows) {
        row.checked = enabled && Boolean(row.action && row.normal && !row.hold);
        row.el.querySelector('input').checked = row.checked;
      }
      refresh();
    }
    $('kbNone').onclick = () => select(false);
    $('kbSelect').onclick = () => select(true);
    $('kbBack').onclick = back;
    $('kbApply').onclick = () => {
      const keys = rows.some(row => row.checked);
      if (keys) save(plan);
      const messages = [];
      if (keys) messages.push(`${active.length} shortcuts ${loaded ? 'saved locally' : 'active until reload · storage unavailable'}`);
      for (const setting of settings) if ($(setting.id).checked) {
        const saved = setting.apply();
        messages.push(`${setting.label}: ${setting.summary} · ${saved === false ? 'Storage unavailable' : setting.detail}`);
      }
      const leaders = keys ? active.filter(([, a]) => a === 'leader').map(([k]) => readable(k)) : [];
      page(keys && messages.length === 1 ? 'Shortcuts applied' : 'Profile applied', `<div role="status">${messages.map(text => `<p>${esc(text)}</p>`).join('')}</div>
        ${leaders.length ? `<p>Press <b>${esc(leaders.join(' or '))}</b>, release, then the next key within 2.2 seconds. Esc cancels.</p>` : ''}
        ${keys && active.length ? `<div class="kb-active">${active.map(([key, action]) => `<div><kbd>${esc(key)}</kbd> ${esc(labels[action])}</div>`).join('')}</div>` : ''}
        <div class="kb-tools">${btn('kbBack', 'Import another', 'ghost')}${btn('kbExport', 'Export profile')}${btn('kbDone', keys ? 'Try shortcuts' : 'Done', 'primary end')}</div>`);
      $('kbBack').onclick = () => start();
      $('kbDone').onclick = () => $('modal').close();
      $('kbExport').onclick = () => exportPage();
      $('kbDone').focus();
    };
    refresh();
  }
  function exportPage() {
    page('Export keel.toml', `<div class="kb-tools"><select id="kbExportMode" aria-label="Export mode"><option value="new">New portable profile</option><option value="update">Update an existing profile</option></select>${file('kbProfileFile')}</div>
      <small id="kbExportHint"></small><textarea id="kbBase" spellcheck="false" rows="5" placeholder="Paste existing schema = 1 TOML, or open a file…" aria-label="Existing profile"></textarea>
      <label for="kbOutput" id="kbDiff"></label><textarea id="kbOutput" readonly rows="9" spellcheck="false"></textarea>
      ${status}<div class="kb-tools">${btn('kbBack', 'Back', 'ghost')}${btn('kbDownload', 'Download keel.toml', 'primary end')}</div>`);
    const base = $('kbBase'), select = $('kbExportMode'), output = $('kbOutput');
    let text;
    function update() {
      const merge = select.value === 'update';
      base.hidden = !merge;
      $('kbExportHint').textContent = merge ? 'Downloads a copy. Only matching [bindings] values change; other keys and sections remain. Review private data before sharing.' : 'Includes active keys, appearance, first pane and the current split, if any. No pasted config or local approvals.';
      $('kbError').textContent = ''; $('kbDiff').textContent = ''; text = '';
      try {
        if (merge) {
          if (new Blob([profileText]).size > maxBytes) throw Error('Profile exceeds 256 KiB.');
          const result = mergeProfile(profileText);
          text = result.text; $('kbDiff').textContent = result.summary;
        } else { text = freshProfile(); $('kbDiff').textContent = 'Download preview'; }
      } catch (e) { $('kbError').textContent = e.message; }
      output.value = text; $('kbDownload').disabled = !text;
    }
    select.value = profileText ? 'update' : 'new'; base.value = profileText;
    select.onchange = update;
    base.oninput = () => { profileText = base.value; update(); };
    onFile('kbProfileFile', base, raw => { profileText = raw; select.value = 'update'; update(); });
    $('kbBack').onclick = () => start();
    $('kbDownload').onclick = () => {
      const link = document.createElement('a');
      link.href = URL.createObjectURL(new Blob([text], { type: 'application/toml;charset=utf-8' }));
      link.download = 'keel.toml'; link.click();
      setTimeout(() => URL.revokeObjectURL(link.href), 1000);
    };
    update();
  }
  function open() {
    cancel(); format = 'tmux'; source = profileText = ''; rows = []; start();
  }
  $('modal').addEventListener('close', () => {
    if ($('modal').open) return;
    source = profileText = ''; rows = [];
    $('kb')?.remove();
  });
  return { open, handle, hint };
})();
