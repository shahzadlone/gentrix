'use strict';

// Small, explicit study vocabulary. Never interpret a transcript or invoke the host shell.
function workspaceRequest(p, text, {create, dialog, deskTabs, render, hostOf, inFocus}) {
  const request = text.trim().replace(/^(?:please |(?:could|can) you )+/i,'').replace(/[?.!]$/,'');
  const bring = /^(?:import|bring (?:in|over)|migrate)\b.*\b(tmux|herdr|rex|orca|t3|terminal)\b/i.exec(request);
  const open = /^(?:open|start|add|create|split)\s+(?:(?:a|an|new|plain)\s+)*(terminal|shell|browser|omp|codex|pi|claude code|gents|gemini cli|grok|cowork|opencode)(?: (?:tab|pane|window))?(?: (?:on |to |on the |to the |at the )?(left|right|above|below|top|bottom|beside|here)(?: (?:me|this|it|this pane))?)?$/i.exec(request);
  const close = /^(?:close|delete|park|end|remove)\s+(?:(?:my|this|the|current)\s+)*(?:(.+?)\s+)?(pane|tab|session)$/i.exec(request);
  const move = /^move (?:this |my |the current )?tab(?: to (.+))?$/i.exec(request);
  if (!bring && !open && !close && !move) return false;
  if (inFocus || p.tab.shelved) {
    dialog('Use the original layout', '<p>This request changes the original, not the Focus links. Open the source and review the draft there.</p>', 'focus');
    return true;
  }
  if (bring) {
    const source = bring[1].toLowerCase();
    dialog('Review terminal workflow',`<div class="reviewTab"><small>${source} → ${hostOf(p).name} / ${p.tab.space.name}</small>
      <p>Sample inventory · no access to your machine.</p><div><strong>Build &amp; test</strong><small>Two shells · 60 / 40</small></div>
      <p>Recreate the split as a new tab in this space. Original terminals stay on their host. No scrollback, environment, hooks or startup commands are imported.</p>
      <div class="resolution"><button data-close autofocus>Cancel</button><button id="importLayout">Import layout</button></div></div>`,'launcher');
    $('importLayout').onclick = () => {
      $('modal').close();
      p.draft = '';
      create('Shell','tab',{name:'Build & test'});
      create('Shell','right',{ratio:.60});
    };
  } else if (open) {
    const tool = open[1].toLowerCase();
    const kind = tool === 'browser' ? 'Browser' : [...harnessMarks.keys()].find(k=>k.toLowerCase()===tool) || 'Shell';
    const side = open[2]?.toLowerCase() || (/^split /i.test(request)?'right':'tab');
    p.draft = '';
    create(kind,({above:'top',below:'bottom',beside:'right',here:'right'})[side] || side);
  } else if (move) {
    p.draft = '';
    render(p);
    deskTabs.choose(p.tab,move[1]);
  } else {
    const query = close[1]?.toLowerCase();
    const tab = close[2].toLowerCase()==='tab';
    const items = tab ? p.tab.space.tabs.filter(t=>!t.shelved) : p.tab.panes;
    const matches = query ? items.filter(t=>t.name.toLowerCase().includes(query) || t.kind?.toLowerCase()===query || (query==='terminal' && t.kind==='Shell')) : [tab?p.tab:p];
    if (matches.length !== 1) {
      dialog('Which target?',`<p>${matches.length ? 'More than one match.' : 'No matching target here.'} Nothing closed. Use a unique name from ${tab?'this space':'this tab'}: ${items.map(t=>t.name).join(' · ')}.</p>`,'space-tabs');
    } else {
      p.draft = '';
      render(p);
      if (tab || /^park\b/i.test(request)) deskTabs.park(tab ? matches[0] : matches[0].tab);
      else deskTabs.closePane(matches[0]);
    }
  }
  return true;
}
