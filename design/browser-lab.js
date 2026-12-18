'use strict';

// The address bar and both controllers operate on the same local trail sample.
function createBrowserLab({ helpButton, privateView, refreshWork }) {
  const routes = ['/skyline', '/mist', '/hidden-lake'];
  const targets = {
    '.sample h1': 'Trail name',
    '.sample .eyebrow': 'Park',
    '.sample .bl-guide': 'Guide button',
    '.sample .bl-distance': 'Distance',
    '.sample .bl-next': 'Next button',
    '.sample .bl-prev': 'Previous button',
    '.sample .sample-copy': 'Trail details',
    '.sample': 'Entire page',
  };
  const control = (id, text, props = '') =>
    `<button type="button" data-bl="${id}" ${props}>${text}</button>`;
  const glyph = (id, name, label, css = '') =>
    control(id, icon(name), `class="icon ${css}" aria-label="${label}" title="${label}"`);
  const fresh = (path = routes[0]) => ({ pages: [path], index: 0, mobile: false, metric: false });
  const valid = (path) => routes.some((r) => path === r || path === r + '#guide');
  const sessionKey = Symbol('browserSession');
  const active = new Map();

  // Only data survives a tab switch. The original browser alone owns the saved profile.
  function startSession(task, tab) {
    const profile = fresh(tab.startPage);
    const session = { profile, expanded: false };
    if (privateView || !tab.primary || !task.port) return session;
    session.saved = profile;
    session.key = `gentrix:browser:v1:${task.project}:${task.host}:${task.port}`;
    try {
      const prefs = JSON.parse(localStorage.getItem(session.key));
      if (valid(prefs?.path)) {
        profile.pages[0] = prefs.path;
        profile.mobile = prefs.mobile === true;
        profile.metric = prefs.metric === true;
      }
    } catch (e) {
      session.storageIssue = e instanceof SyntaxError ? 'Unreadable settings. Clear to reset.' : 'Storage unavailable. Tab only.';
    }
    return session;
  }

  function mount(task, zoomButton, tab) {
    const host = task.port ? `localhost:${task.port}` : 'sample.test';
    const session = tab[sessionKey] ??= startSession(task, tab);
    const { saved } = session;
    let profile = session.profile, sheet = '', picked = '.sample h1', picking = false;
    let agent = 'Gents', mission = 'guide', run, hitTimer, report = '', clicking = false;
    let feedback = '', evidence = '', attachmentIndex, enlarged = false;
    const path = () => profile.pages[profile.index];
    const sceneId = () => routes.indexOf(path().split('#')[0]);
    const profileName = () => profile === saved ? 'Ridgeline' : 'Temporary';
    const root = document.createElement('div');
    root.className = 'bl-root';
    root.innerHTML = `
      <header class="pane-title row bl-bar">
        ${control('controls', `${icon('Preview')}<span>Browser</span>${icon('down')}`, 'class="bl-toggle" title="Browser controls" aria-label="Browser controls"')}
        ${task.port
          ? `<button class="url bl-service" data-act="service" title="Inspect service · ${host}" aria-label="Inspect service · ${host}">${icon('link')}<span class="clip">${host}</span></button>`
          : `<span class="url bl-service" title="Local trail sample · ${host}">${icon('mountain')}<span class="clip">${host}</span></span>`}
        <div class="bl-tools end">
          ${glyph('device', 'phone', 'Mobile width')}
          ${control('profile', '', 'class="bl-profile"')}
          ${control('agent', `${icon('agent')}<span>Agent</span>`, 'aria-label="Agent control" title="Agent control"')}
          ${control('inspect', `${icon('inspect')}<span>Inspect</span>`, 'aria-label="Inspect sample" title="Inspect sample"')}
          ${helpButton('D06', ['D07', 'K11', 'E08'])}<span class="bl-zoom">${zoomButton}</span>
        </div>
      </header>
      <form class="bl-nav" id="bl-nav-${tab.id}" aria-label="Sample navigation" hidden autocomplete="off">
        ${glyph('back', 'left', 'Back')}${glyph('forward', 'right', 'Forward')}${glyph('reload', 'undo', 'Reload sample')}
        <div class="bl-address"><input aria-label="Sample address" spellcheck="false" autocapitalize="off" maxlength="90" enterkeyhint="go"><button title="Go to sample address" aria-label="Go to sample address" class="icon">${icon('arrow')}</button></div>
        ${glyph('pages', 'map', 'Sample pages')}
      </form>
      <div class="bl-status" role="status" hidden></div>
      <div class="bl-body">
        <div class="preview-stage bl-stage">
          <div class="sample"><canvas aria-hidden="true"></canvas>
            <div class="row sample-head">${icon('mountain')}Ridgeline${control('guide', '', 'class="end bl-guide"')}</div>
            <div class="sample-copy"><div class="eyebrow"></div><h1></h1><p></p>
              <div class="row">${icon('pin')}<span class="bl-distance"></span> · <span class="bl-gain"></span><span class="end"></span>
                ${glyph('prev', 'left', 'Previous trail', 'bl-prev')}
                ${glyph('next', 'right', 'Next trail', 'bl-next')}
              </div>
            </div>
          </div>
        </div>
        <section class="bl-sheet" id="bl-sheet-${tab.id}" aria-labelledby="bl-title-${tab.id}" hidden></section>
      </div>`;
    tab.panel.replaceChildren(root);
    const find = (selector) => root.querySelector(selector);
    const byId = (id) => find(`[data-bl="${id}"]`);
    const stage = find('.bl-stage'), sample = find('.sample'), panel = find('.bl-sheet');
    const nav = find('.bl-nav'), address = nav.querySelector('input'), status = find('.bl-status');
    byId('controls').setAttribute('aria-controls', nav.id);
    for (const id of ['profile', 'agent', 'inspect', 'pages']) byId(id).setAttribute('aria-controls', panel.id);

    function persist(clear = false) {
      if (profile !== saved) return;
      try {
        if (clear) localStorage.removeItem(session.key);
        else localStorage.setItem(session.key, JSON.stringify({ path: path(), mobile: saved.mobile, metric: saved.metric }));
        session.storageIssue = '';
      } catch {
        session.storageIssue = clear ? 'Could not clear storage. Check site permissions.' : 'Settings not saved. Tab only.';
      }
    }

    function message(text = '', action = '') {
      const focused = status.contains(document.activeElement);
      status.hidden = !text;
      status.innerHTML = text ? `<span>${esc(text)}</span>${action || glyph('dismiss', 'close', 'Dismiss notice')}` : '';
      if (focused) (text ? status.querySelector('button') : byId('controls')).focus({ preventScroll: true });
    }

    function chrome() {
      nav.hidden = !session.expanded || !!run || picking;
      byId('controls').setAttribute('aria-expanded', String(!nav.hidden));
      for (const id of ['controls', 'device', 'profile', 'agent', 'inspect', 'pages']) {
        const control = byId(id);
        control.disabled = !!run || picking;
        if (id !== 'device' && id !== 'controls') {
          control.setAttribute('aria-expanded', String(id === sheet || (id === 'inspect' && sheet === 'receipt')));
        }
      }
      const mobile = profile.mobile;
      const device = byId('device');
      device.innerHTML = icon(mobile ? 'screen' : 'phone');
      device.ariaLabel = device.title = mobile ? 'Full width' : 'Mobile width';
      device.setAttribute('aria-pressed', String(mobile));
      const badge = byId('profile');
      badge.innerHTML = icon(profile === saved ? 'layers' : 'Waiting') + `<span>${profile === saved ? 'Profile' : 'Temp'}</span>`;
      badge.ariaLabel = badge.title = `${profileName()} profile`;
      badge.classList.toggle('bl-temp', profile !== saved);
      address.value = host + path();
      byId('back').disabled = profile.index === 0;
      byId('forward').disabled = profile.index === profile.pages.length - 1;
      stage.inert = !!sheet || !!run;
      stage.classList.toggle('bl-picking', picking);
    }

    function showPage() {
      const n = sceneId(), guide = path().endsWith('#guide');
      const [title, park, miles, gain, description] = trails[n];
      const canvas = find('canvas');
      if (canvas.dataset.scene !== String(n)) {
        paintRidge(canvas, n);
        canvas.dataset.scene = n;
      }
      sample.classList.toggle('mobile', profile.mobile);
      sample.classList.toggle('bl-large', enlarged);
      find('.eyebrow').textContent = `${park}  /  0${n + 1}`;
      find('h1').textContent = title;
      find('p').textContent = guide ? description : '';
      find('p').hidden = !guide;
      byId('guide').textContent = guide ? 'Close guide' : 'Trail guide';
      byId('guide').setAttribute('aria-expanded', String(guide));
      find('.bl-distance').textContent = profile.metric ? `${(parseFloat(miles) * 1.609344).toFixed(1)} km` : miles;
      find('.bl-gain').textContent = (profile.metric ? `${Math.round(parseInt(gain.replace(',', '')) * 0.3048)} m` : gain) + ' gain';
      stage.scrollTop = 0;
      chrome();
    }

    function navigate(dest) {
      if (dest !== path()) {
        profile.index++;
        profile.pages.length = profile.index;
        profile.pages.push(dest);
      }
      persist();
      showPage();
    }

    nav.onsubmit = (e) => {
      e.preventDefault();
      const value = address.value.trim().replace(/^https?:\/\//i, '');
      let dest = value === host ? '/' : value.startsWith(host + '/') ? value.slice(host.length) : value;
      if (dest === '/') dest = routes[0];
      if (!valid(dest)) {
        message('Sample only. Try /mist or choose a page.', control('choose-page', 'Pages'));
        address.select();
        return;
      }
      closeSheet();
      navigate(dest);
      address.focus();
    };
    address.onfocus = () => address.select();

    function closeSheet() {
      sheet = '';
      picking = false;
      panel.hidden = true;
      panel.replaceChildren();
      message();
      chrome();
    }

    function dismissSheet() {
      const opener = picking || sheet === 'receipt' ? 'inspect' : sheet || 'controls';
      closeSheet();
      byId(opener).focus({ preventScroll: true });
    }

    function openSheet(id, title, content) {
      const restore = sheet === id && panel.contains(document.activeElement) && document.activeElement.dataset.bl;
      sheet = id;
      message();
      panel.innerHTML = `<div class="bl-heading"><strong id="bl-title-${tab.id}">${title}</strong>${glyph('close', 'close', 'Close panel')}</div><div class="bl-content">${content}</div>`;
      panel.hidden = false;
      chrome();
      const target = restore && byId(restore);
      if (target) target.focus();
      else byId('close').focus({ preventScroll: true });
    }

    function profiles(confirm = false) {
      const permanent = profile === saved;
      const description = permanent
        ? 'This demo remembers the trail, width and units on this device. It never uses your regular browser profile.'
        : saved
          ? 'Only in this tab. Returning to Ridgeline or leaving this task discards these settings and history. Your Ridgeline profile stays intact.'
          : privateView ? 'Local to this browser pane. Parking keeps the sample page, history and display settings until the tab ends or you reload the study. No Bay session is needed.'
          : 'Only in this tab. Closing it, starting fresh or leaving this task discards these settings and history.';
      openSheet('profile', `${profileName()} profile`, `
        <p>${description}</p>
        ${permanent && session.storageIssue ? `<p class="amber">${session.storageIssue}</p>` : ''}
        <div class="bl-pair bl-metrics"><code>${esc(path())}</code><span>${profile.mobile ? 'Mobile' : 'Full width'}</span></div>
        <div class="bl-actions">${control('units', profile.metric ? 'Use miles' : 'Use kilometres')}${control('width', profile.mobile ? 'Full width' : 'Mobile width')}</div>
        ${permanent ? confirm ? `<p>Forget saved settings and reset this page and its history? Work notes stay on the task.</p><div class="bl-actions">${control('clear', 'Clear profile', 'class="red"')}${control('cancel', 'Cancel')}</div>` : `<div class="bl-actions">${control('temporary', 'New temporary instance', 'class="bl-main"')}${control('forget', 'Clear…')}</div>` :
          `<div class="bl-actions">${saved ? control('return', 'Return to Ridgeline', 'class="bl-main"') : ''}${control('temporary', 'Start fresh')}</div>`}`);
    }

    function agentPanel() {
      openSheet('agent', 'Agent control', `
        <div class="bl-actions"><label>Controller<select class="bl-agent">${['Gents', 'OMP'].map((name) => `<option ${agent === name ? 'selected' : ''}>${name}</option>`).join('')}</select></label>
        <label>One task<select class="bl-mission"><option value="guide">Read next guide</option><option value="shortest" ${mission === 'shortest' ? 'selected' : ''}>Find shortest trail</option></select></label></div>
        <p class="bl-plan"></p><p>Local simulation. Only this visible ${profileName()} sample at ${host}. No other tabs, sign-ins or network. Navigation affects this profile. Take back at any time.</p>
        <div class="bl-actions">${control('grant', '', 'class="bl-main"')}${control('cancel-agent', 'Cancel')}</div>
        ${report ? `<p class="bl-receipt">${esc(report)}</p>` : ''}`);
      const plan = () => {
        agent = find('.bl-agent').value;
        mission = find('.bl-mission').value;
        find('.bl-plan').textContent = mission === 'guide' ? 'Click Next, open the guide and read its description.' : 'Compare the three visible distances, return to the shortest trail and open its guide.';
        byId('grant').textContent = `Allow ${agent} once`;
      };
      find('.bl-agent').onchange = find('.bl-mission').onchange = plan;
      plan();
    }

    function finish(reason) {
      clearTimeout(run.timer);
      report = `${agent} · ${run.log.join(' → ')}${run.log.length ? ' · ' : ''}${reason}`;
      run = null;
      chrome();
      message(`You control the page. ${reason}`, control('review', 'Review'));
    }

    function visible() {
      return !document.hidden && stage.isConnected && stage.clientWidth && stage.clientHeight && !document.querySelector('dialog[open]');
    }

    function step() {
      if (!visible()) return finish('Stopped when the sample lost visibility.');
      const action = run.queue.shift();
      if (action === 'read') {
        stage.scrollTop = stage.scrollHeight;
        const distance = find('.bl-distance').textContent;
        run.log.push(`${find('h1').textContent} · ${distance}`);
        run.distances.push(parseFloat(distance));
        if (run.distances.length === trails.length) {
          const best = run.distances.indexOf(Math.min(...run.distances));
          for (let i = best; i < trails.length - 1; i++) run.queue.push('prev');
          if (!path().endsWith('#guide') || run.queue.length) run.queue.push('guide');
        }
      } else if (action) {
        const target = sample.querySelector(`[data-bl="${action}"]`);
        stage.scrollTop = action === 'guide' ? 0 : stage.scrollHeight;
        clicking = true;
        target.click();
        clicking = false;
        if (action === 'guide') stage.scrollTop = stage.scrollHeight;
        run.log.push(`${action === 'guide' ? 'Guide' : action === 'next' ? 'Next' : 'Previous'} · ${find('h1').textContent}`);
        target.classList.add('bl-hit');
        hitTimer = setTimeout(() => target.classList.remove('bl-hit'), 550);
      } else {
        const title = find('h1').textContent;
        const result = mission === 'guide' ? `${title}: ${find('p').textContent}` : `Shortest: ${title}, ${find('.bl-distance').textContent}.`;
        run.result = result;
        message(`${agent} finished · ${title}`, control('revoke', 'Take back'));
        return;
      }
      message(`${agent} · ${run.log.at(-1)}`, control('revoke', 'Take back'));
      run.timer = setTimeout(step, 1050);
    }

    function inspect() {
      picking = false;
      openSheet('inspect', 'Inspect sample', `
        <div class="bl-actions"><select class="bl-target" aria-label="Element">${Object.entries(targets).map(([sel, name]) => `<option value="${sel}" ${picked === sel ? 'selected' : ''}>${name}</option>`).join('')}</select>${control('pick', 'Pick on page')}</div>
        <code class="bl-selector"></code><div class="bl-metrics"></div>
        <div class="bl-actions">${control('resize', enlarged ? 'Undo 44px targets' : 'Try 44px targets')}${control('width', profile.mobile ? 'Full width' : 'Mobile width')}</div>
        <p>Try larger buttons until reload. Attach the measured element and route, not a screenshot.</p>
        <label>Feedback for ${esc(task.name)}<input class="bl-feedback" maxlength="240" placeholder="Optional local note" value="${esc(feedback)}"></label>
        <div class="bl-actions">${control('attach', 'Attach to Work', 'class="bl-main"')}</div>`);
      find('.bl-feedback').oninput = (e) => (feedback = e.target.value);
      find('.bl-target').onchange = (e) => {
        picked = e.target.value;
        measure();
      };
      measure();
    }

    function measure() {
      const el = find(picked), style = getComputedStyle(el);
      const size = (node) => `${node.offsetWidth} × ${node.offsetHeight}`;
      const text = el.innerText.trim().replace(/\s+/g, ' ').slice(0, 100) || el.ariaLabel;
      const clipped = sample.scrollWidth > sample.clientWidth;
      const small = [...sample.querySelectorAll('button')].filter((btn) => Math.min(btn.offsetWidth, btn.offsetHeight) < 44);
      const check = clipped ? 'Horizontal overflow' : stage.scrollHeight > stage.clientHeight ? 'Scroll to see more' : 'Fits viewport';
      const taps = small.length ? `${small.length} ${small.length === 1 ? 'control' : 'controls'} below 44px` : 'All controls at least 44px';
      const font = `${style.fontSize} / ${style.fontWeight}`;
      find('.bl-selector').textContent = picked;
      find('.bl-metrics').innerHTML = `<div class="bl-pair">${esc(text)}</div>
        <div class="bl-pair"><span>Element · ${size(el)}</span><span>Page · ${size(sample)}</span></div>
        <div class="bl-pair"><span>Viewport · ${stage.clientWidth} × ${stage.clientHeight}</span><span>${esc(path())}</span></div>
        <div class="bl-pair"><span>Type · ${font}</span><span>${style.color}</span></div>
        <div class="bl-pair"><span class="${clipped ? 'amber' : 'bl-ok'}">${check}</span><span class="${small.length ? 'amber' : 'bl-ok'}">${taps}</span></div>`;
      evidence = `${task.host} · ${task.branch} · ${profileName()} · ${host}${path()}\n${picked} · ${text} · ${size(el)} · ${font} · ${style.color}\nPage ${size(sample)} · viewport ${stage.clientWidth} × ${stage.clientHeight} · ${check} · ${taps}${enlarged ? ' · 44px target override' : ''}`;
    }

    function attach() {
      measure();
      const lastNote = `Browser evidence · ${new Date().toLocaleString()}\n${evidence}${feedback.trim() ? '\n' + feedback.trim() : ''}`;
      attachmentIndex = task.notes.length;
      task.notes.push(lastNote);
      feedback = '';
      refreshWork(task, true);
      openSheet('receipt', 'Attached to Work', `<p>Local to ${esc(task.name)}. Nothing was sent.</p><p class="bl-receipt">${esc(lastNote)}</p><div class="bl-actions">${button('view:Work', 'View Work', 'bl-main')}${control('undo', 'Undo attachment')}</div>`);
    }

    root.onclick = (e) => {
      if (picking && sample.contains(e.target)) {
        picked = Object.keys(targets).find((sel) => e.target.closest(sel));
        return inspect();
      }
      const btn = e.target.closest('[data-bl]');
      if (!btn || btn.disabled) return;
      const id = btn.dataset.bl;
      if (run && !clicking && id !== 'revoke') return;
      if (id === 'revoke') return finish(run.result || 'Control revoked.');
      if (id === 'dismiss') return message();
      if (id === 'close' || id === 'cancel-agent' || sheet === id) return dismissSheet();
      if (id === 'inspect' || id === 'cancel-pick') return inspect();
      if (id === 'pick') {
        closeSheet();
        picking = true;
        chrome();
        message('Select a page element.', control('cancel-pick', 'Cancel'));
        return byId('cancel-pick').focus();
      }
      if (id === 'resize') {
        enlarged = !enlarged;
        sample.classList.toggle('bl-large', enlarged);
        btn.textContent = enlarged ? 'Undo 44px targets' : 'Try 44px targets';
        return measure();
      }
      if (id === 'attach') return attach();
      if (id === 'undo') {
        task.notes.splice(attachmentIndex, 1);
        refreshWork(task, false);
        dismissSheet();
        return message('Attachment removed from Work.');
      }
      if (id === 'agent' || id === 'review') return agentPanel();
      if (id === 'grant') {
        closeSheet();
        run = { queue: mission === 'guide' ? ['next', 'guide'] : ['read', 'next', 'read', 'next', 'read'], log: [], distances: [] };
        chrome();
        message(`${agent} · Visible sample only`, control('revoke', 'Take back'));
        byId('revoke').focus();
        run.timer = setTimeout(step, 1000);
        return;
      }
      if (['profile', 'manage', 'forget', 'cancel'].includes(id)) return profiles(id === 'forget');
      if (id === 'units' || id === 'width' || id === 'device') {
        if (id === 'units') profile.metric = !profile.metric;
        else profile.mobile = !profile.mobile;
        persist();
        showPage();
        if (sheet === 'profile') profiles();
        if (sheet === 'inspect') inspect();
        return;
      }
      if (!run) {
        if (panel.contains(btn)) dismissSheet();
        else closeSheet();
      }
      switch (id) {
        case 'controls':
          session.expanded = !session.expanded;
          chrome();
          return;
        case 'pages': case 'choose-page':
          return openSheet('pages', 'Sample pages', `<p>Only local study routes open here. Add #guide to show the description.</p>
            <div class="bl-pages">${routes.map((route, i) => control('visit', `<span>${trails[i][0]}</span><code>${route}</code>`, `class="bl-pair" data-route="${route}" aria-current="${i === sceneId() ? 'page' : 'false'}"`)).join('')}</div>
            ${task.port ? button('service', 'Inspect service · ' + host, 'bl-link') : ''}`);
        case 'visit': return navigate(btn.dataset.route);
        case 'back': case 'forward':
          profile.index += id === 'back' ? -1 : 1;
          persist();
          return showPage();
        case 'reload':
          enlarged = false;
          showPage();
          return message(`Reloaded ${path()} · local sample`);
        case 'guide': return navigate(routes[sceneId()] + (path().includes('#') ? '' : '#guide'));
        case 'next': case 'prev': return navigate(routes[(sceneId() + (id === 'next' ? 1 : -1) + trails.length) % trails.length]);
        case 'clear':
          Object.assign(saved, fresh());
          persist(true);
          enlarged = false;
          showPage();
          return message(session.storageIssue || 'Profile cleared. Work notes kept.');
        case 'temporary': case 'return':
          session.profile = profile = id === 'temporary' ? fresh() : saved;
          enlarged = false;
          report = feedback = '';
          showPage();
          return message(profile === saved ? 'Ridgeline restored.' : 'Temporary · not saved', control('manage', 'Profile'));
      }
    };

    root.onkeydown = (e) => {
      if (e.key !== 'Escape' || !(run || sheet || picking || session.expanded)) return;
      e.stopPropagation();
      if (run) return finish(run.result || 'Control revoked.');
      if (!sheet && !picking) session.expanded = false;
      dismissSheet();
    };
    const onVisibility = () => {
      if (run && !visible()) finish('Stopped when the sample lost visibility.');
      if (sheet === 'inspect' && stage.clientWidth) measure();
    };
    const observer = new ResizeObserver(onVisibility);
    observer.observe(stage);
    observer.observe(sample);
    document.addEventListener('visibilitychange', onVisibility);
    showPage();
    return {
      dispose() {
        if (run) clearTimeout(run.timer);
        clearTimeout(hitTimer);
        observer.disconnect();
        document.removeEventListener('visibilitychange', onVisibility);
        root.remove();
      },
    };
  }

  function detach(tab) {
    active.get(tab)?.dispose();
    active.delete(tab);
  }
  function close(tab) {
    detach(tab);
    delete tab[sessionKey];
  }
  return {
    render(task, zoom, tab) { active.set(tab, mount(task, zoom, tab)); },
    detach,
    close,
    leaveTask(task) {
      for (const tab of task.tabs) if (tab.kind === 'Preview') close(tab);
    },
  };
}
