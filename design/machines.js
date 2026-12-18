'use strict';

const machineBook = (() => {
  const routes = {
    Laptop: ['Local', 'This device', 'Private socket'],
    Studio: ['SSH', 'studio.lan', 'Office VPN'],
    Lab: ['SSH', 'lab.lan', 'Direct LAN'],
  };
  const icons = {
    search: 'M17 10a7 7 0 1 0-14 0 7 7 0 0 0 14 0Zm-2 5 6 6',
    map: 'M9 3h6v5H9zM2 16h6v5H2zm14 0h6v5h-6zM5 16v-4h14v4M12 8v4',
    list: 'M4 6h1m4 0h11M4 12h1m4 0h11M4 18h1m4 0h11',
    window: 'M3 4h18v16H3zM3 9h18M6 6.5h.1M9 6.5h.1',
    local: 'M4 17V5h16v12M2 17h20l-1 2H3z',
    remote: 'M3 3h18v7H3zM3 14h18v7H3zM6 6.5h1m-1 11h1',
  };
  const icon = name => `<svg aria-hidden="true" viewBox="0 0 24 24"><path d="${icons[name]}"/></svg>`;
  // undefined follows the active space. A lost explicit target requires a fresh choice.
  let view = 'list', selected = 0, local = true, target;
  const blocked = host => !host.online ? 'Offline' : host.local && !local ? 'Local disabled' : '';
  function clearTarget() { target = undefined; }

  function connection(host, i) {
    const action = host.online ? 'Disconnect' : 'Reconnect';
    return `<button data-device="${i}" aria-label="${action} ${host.name}">${action}</button>`;
  }

  function matches(host, query) {
    if (!query) return true;
    const contains = text => text.toLowerCase().includes(query);
    return contains(host.name) || contains(host.local ? 'local' : 'remote') ||
      contains(host.online ? 'online' : 'offline') || routes[host.name].some(contains) ||
      host.spaces.some(space => contains(space.name) || contains(space.branch) || space.tabs.some(tab => contains(tab.name)));
  }

  function open(hosts, dialog, callback) {
    const modal = document.getElementById('modal');
    if (modal.open) return;
    dialog('Machines', `<div id="machineBook">
      <div class="book-tools">
        <label>${icon('search')}<input id="machineSearch" type="search" placeholder="Search machines, routes or spaces" aria-label="Search machines, routes or spaces" autocomplete="off"></label>
        <div role="group" aria-label="Machine view">
          <button data-view="map" aria-controls="machineResults">${icon('map')}Map</button>
          <button data-view="list" aria-controls="machineResults">${icon('list')}List</button>
        </div>
      </div>
      <div class="book-grid">
        <div id="machineResults"></div>
        <section id="machineDetail" aria-live="polite" aria-label="Machine details"></section>
      </div>
      <div class="book-options">
        <div><button id="machineLocal" role="switch" aria-describedby="machineMode">Local environment</button>
          <small id="machineMode" role="status"></small></div>
        <div class="book-choice"><small id="nextLabel"></small><div id="machineTarget" role="group" aria-labelledby="nextLabel"></div></div>
      </div>
      <small class="book-note">Offline study · routes are examples. Disconnect pauses views, not sessions.<button data-bay-tour aria-haspopup="dialog">Bay handoff demo →</button></small>
    </div>`, 'machines');
    const root = document.getElementById('machineBook');
    const search = root.querySelector('#machineSearch');
    const results = root.querySelector('#machineResults');
    const detail = root.querySelector('#machineDetail');
    const toggle = root.querySelector('#machineLocal');
    const next = root.querySelector('#machineTarget');

    function destinations() {
      toggle.setAttribute('aria-checked', local);
      root.querySelector('#machineMode').textContent = local ? 'New spaces can use this device or a remote.' : 'Remote only. Existing local views stay open.';
      // Losing eligibility must never silently move the next space to another host.
      let available = false;
      const options = hosts.map((host, i) => {
        const reason = blocked(host);
        if (!reason) available = true;
        else if (host === target) target = null;
        return `<button data-target="${i}" aria-pressed="${host === target}" ${reason ? `disabled title="${reason}" aria-description="${reason}"` : ''}>${host.name}</button>`;
      });
      root.querySelector('#nextLabel').textContent = available ? 'Next space · Preselect machine' : 'No eligible machines';
      next.innerHTML = options.join('');
    }

    function inspect(i) {
      for (const button of results.querySelectorAll('[data-machine]')) button.setAttribute('aria-pressed', Number(button.dataset.machine) === i);
      const host = hosts[i];
      const [transport, endpoint, via] = routes[host.name];
      detail.dataset.online = host.online;
      detail.innerHTML = `<div class="book-title"><h3>${host.name}</h3><span class="book-state">${host.online ? 'Online' : 'Offline'}</span></div>
        <div class="book-route">${transport} · ${via}<code>${endpoint}</code></div>
        <div class="book-caption">Spaces · ${host.spaces.length}</div>
        ${host.spaces.map(space => `<div class="book-space"><strong>${esc(space.name)}</strong><code>${esc(space.branch)}</code>
          <small>${space.tabs.map(tab => esc(tab.name)).join(' · ')}</small></div>`).join('')}
        ${view === 'map' && !host.local ? connection(host, i) : ''}`;
    }

    function render() {
      for (const button of root.querySelectorAll('[data-view]')) button.setAttribute('aria-pressed', button.dataset.view === view);
      const query = search.value.trim().toLowerCase();
      const visible = [];
      let online = 0;
      hosts.forEach((host, i) => {
        if (!matches(host, query)) return;
        visible.push(i);
        if (host.online) online++;
      });
      detail.hidden = !visible.length;
      results.className = `book-${view}`;
      if (!visible.length) {
        results.innerHTML = '<div class="book-empty"><span role="status">No matching machines</span><button data-clear>Clear search</button></div>';
        return;
      }
      const source = view === 'map' ? `<div class="book-source">${icon('window')}This window<small role="status">${online}/${visible.length} online</small></div>` : '';
      results.innerHTML = `${source}
        <div class="book-nodes">${visible.map(i => {
          const host = hosts[i];
          const [transport, endpoint] = routes[host.name];
          return `<div class="book-node" data-online="${host.online}">
            <button data-machine="${i}" aria-controls="machineDetail">
              ${icon(host.local ? 'local' : 'remote')}
              <span><strong>${host.name}</strong><small>${transport} · ${endpoint}</small></span>
              <span class="book-state">${host.online ? 'Online' : 'Offline'}</span>
            </button>
            ${view === 'list' && !host.local ? connection(host, i) : ''}
          </div>`;
        }).join('')}</div>`;
      inspect(visible.includes(selected) ? selected : visible[0]);
    }

    search.oninput = render;
    next.onclick = e => {
      if (!e.target.matches('[data-target]')) return;
      const choice = hosts[e.target.dataset.target];
      target = choice === target ? undefined : choice;
      for (const button of next.children) button.setAttribute('aria-pressed', hosts[button.dataset.target] === target);
    };
    toggle.onclick = () => { local = !local; destinations(); };
    root.onclick = event => {
      const button = event.target.closest('button');
      if (!button) return;
      const data = button.dataset;
      if (data.view) {
        if (view === data.view) return;
        view = data.view;
        render();
      } else if ('clear' in data) {
        search.value = '';
        render();
        search.focus();
      } else if ('machine' in data) {
        selected = Number(data.machine);
        inspect(selected);
      } else if ('device' in data) {
        selected = Number(data.device);
        callback(selected);
        if (hosts[selected] === target) target = null;
      }
    };
    destinations();
    render();
  }
  return { open, blocked, clearTarget, next: current => target === undefined ? current : target, icon: host => icon(host.local ? 'local' : 'remote') };
})();
