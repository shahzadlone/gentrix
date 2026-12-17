'use strict';

// The guide and its temporary browser exchange only a stop number and a caption.
// No task, prompt, microphone or storage access is delegated to the example.
const presentation = (() => {
  const stops = [
    ['Logos', 'What reads at a glance?', 'Weave identifies Gentrix. Compare it with the name alone by choosing None. Can you distinguish the workspace from the terminal and agent tabs?'],
    ['Workspace', 'Start with less.', 'Try Focus, then Studio. These are optional starting points. Which tools deserve a permanent spot?'],
    ['Splits', 'Build your own layout.', 'Choose Right, then Terminal → Gents in the new pane. Split below it and choose Browser. Drag a divider. Ctrl+C in a prompt returns to its shell.'],
    ['Themes', 'Find a comfortable contrast.', 'Compare Source with the Vim collection, then try a light palette. Look at the small text as well as the accent.'],
    ['Background', 'How much movement?', 'Choose an effect and tune its speed. Colors live in Themes. Would you keep this moving behind a long coding session?'],
    ['Panels', 'Put the right pane first.', 'Try changing the first pane and row density. Watch the desktop preview while you change the controls.'],
    ['Tools', 'What do you reach for?', 'Trace identifies terminals. Gents, OMP and the other harnesses keep their own marks. Open a notebook or a shell. Which tools should be a single click away?'],
    ['Diff', 'Review the actual change.', 'Switch between unified and side by side. This change replaces a fixed height with the viewport height. What evidence would you want before accepting it?'],
    ['Browser', 'Try the result.', 'Navigate the trail pages or inspect a heading. On a narrow screen, can you still read the trail name? What should we change next?'],
  ];
  const dialog = $('presentation');
  // File documents have opaque message origins. Always pin the sender to the exact window.
  const target = location.protocol === 'file:' ? '*' : location.origin;
  const from = (event, sender) => event.source === sender && (target === '*' || event.origin === target);
  if (inPresentation) {
    document.documentElement.classList.add('presenting');
    let stop;
    function report(interrupted = false) {
      const root = document.documentElement.dataset;
      const pick = (index) => document.querySelector(`#looks [data-index="${index}"][aria-pressed=true]`)?.dataset.pick;
      const workspace = () => [layout, ...Array.from(document.querySelectorAll('[data-workspace][aria-pressed=true], [data-pin][aria-pressed=true]'), el => el.dataset.workspace || el.textContent)].join(', ');
      const captions = {
        Logos: () => `${pick(6)} · ${root.look}`,
        Workspace: workspace,
        Splits: () => `${taskTabs.title(currentTask().active)} · ${layout}`,
        Themes: () => root.palette,
        Background: () => {
          const p = appearance.profile();
          return `${root.palette} · ${p.background} · ${p.intensity}% intensity · ${p.speed}% speed · ${root.motion}`;
        },
        Panels: () => `${root.finish} · ${root.density} · ${root.leading} first · ${root.motion}`,
        Tools: () => $('modal').open ? 'Tool launcher' : taskTabs.title(currentTask().active),
        Diff: () => document.querySelector('.split-diff') ? 'Side by side' : 'Unified',
        Browser: () => document.querySelector('.sample h1')?.textContent || 'Trail preview',
      };
      const name = stops[stop]?.[0];
      if (name) parent.postMessage({ stop, caption: captions[name](), interrupted }, target);
    }
    window.addEventListener('message', (e) => {
      if (!from(e, parent) || !Number.isInteger(e.data?.stop) || !stops[e.data.stop]) return;
      stop = e.data.stop;
      const name = stops[stop][0];
      document.documentElement.dataset.stop = name;
      $('guide').close();
      launcher.stop();
      $('modal').close();
      if (name === 'Tools') taskTabs.menu();
      else if (name === 'Splits') { openScene('shell'); paneWorkspace.menu(); }
      else if (name === 'Browser') openScene('browser');
      else if (name === 'Diff') { taskTabs.show('Changes'); setLayout('Focus'); }
      else appearance.open(name);
      report();
    });
    for (const type of ['change','click','keydown']) document.addEventListener(type, () => report(true));
    document.addEventListener('cancel', (e) => {
      if (e.target === $('modal') && $('looks')) e.preventDefault();
      report(true);
    }, true);
    return;
  }

  let session;
  const control = (action, label, cls = 'btn') => `<button data-review="${action}" class="${cls}">${label}</button>`;
  function start() {
    if (dialog.open) return;
    const task = currentTask();
    const tab = task.active;
    const notebook = ['Agent','Changes'].includes(tab.kind);
    const owner = notebook ? tab : task;
    session = { owner, step: 0, ready: false, playing: false, spoken: false, timer: null, voice: null, mic: null };
    dialog.innerHTML = `<header class="row review-head">${icon('screen')}<strong>Design review</strong><span class="clip sub">${esc(task.name)}</span>${control('finish','Review notes','btn end')}</header>
      <div class="review-body">
        <section class="review-chat">
          <div class="row review-byline">${icon('agent')} Local guide <span class="end" id="tourState" role="status"></span></div>
          <div id="reviewTopic" aria-live="polite"><h2 id="question"></h2><p id="script"></p></div>
          <div class="row review-controls">${control('play','Play tour')}${control('pause','Discuss')}${control('read','Read aloud')}</div>
          <p class="review-hint">Interrupt anytime. Trying a control or writing a note pauses the tour.</p>
          <div class="review-composer"><label for="thought">Discussion</label>
            <textarea id="thought" rows="3" placeholder="What should we keep or rethink?"></textarea>
            <div class="row">${control('talk','Dictate')}${control('add','Add note','btn primary end')}</div>
            <small id="voiceState" role="status">On-device speech only. No live model is connected.</small>
          </div>
          <small id="reviewReceipt" role="status">Notes go to ${notebook ? esc(taskTabs.title(tab)) : 'Work'} · this session only</small>
        </section>
        <section class="review-stage" aria-label="Temporary demonstration browser">
          <div class="row stage-bar">${icon('Preview')}<select aria-label="Presentation topic" id="stopSelect">${stops.map(([name], i) => `<option value="${i}">${i+1} / ${stops.length} · ${name}</option>`).join('')}</select>
          ${control('previous',icon('left'),'icon end')}${control('next','Next '+icon('right'),'btn row')}</div>
          <iframe id="reviewBrowser" title="Interactive Gentrix example" allow="microphone 'none'; camera 'none'"></iframe>
          <div class="row stage-caption"><span class="clip" id="reviewCaption" role="status"></span>${control('keep','Keep choice','btn end')}</div>
        </section>
      </div>
      <section id="reviewSummary" hidden>
        <h2>Back to <span class="accent">brainstorming</span></h2>
        <label for="minutes">Edit the recap before adding it to ${notebook ? esc(taskTabs.title(tab)) : 'Work'}. Nothing is sent or applied.</label>
        <textarea id="minutes" rows="10" placeholder="Add a takeaway, or discard the review…"></textarea>
        <div class="row">${control('back','Continue review')}${control('discard','Discard','btn ghost')}${control('save','Save & return','btn primary end')}</div>
      </section>`;
    dialog.querySelector('[data-review=previous]').ariaLabel = 'Previous topic';
    $('reviewBrowser').onload = () => {
      if (!session) return;
      session.ready = true;
      showStep();
    };
    $('stopSelect').onchange = () => move(Number($('stopSelect').value));
    $('thought').onfocus = () => pause(true);
    $('thought').oninput = () => pause(true);
    $('minutes').oninput = updateSave;
    dialog.showModal();
    $('reviewBrowser').src = 'studio.html?present#Prism-Source-Expressive-Outline-Roomy-Work-Weave-Matrix';
    showStep();
  }
  const action = (name) => dialog.querySelector(`[data-review="${name}"]`);
  function showStep() {
    const { step, ready } = session;
    const [name, title, script] = stops[step];
    $('stopSelect').value = step;
    $('question').textContent = title;
    $('script').textContent = script;
    $('reviewBrowser').title = `Interactive demo · ${name}`;
    $('reviewCaption').textContent = 'Opening example…';
    $('reviewCaption').setAttribute('aria-busy', 'true');
    action('keep').disabled = true;
    action('previous').disabled = !step;
    action('next').innerHTML = step === stops.length - 1 ? 'Finish' : 'Next ' + icon('right');
    action('play').disabled = !ready;
    if (ready) $('reviewBrowser').contentWindow.postMessage({ stop: step }, target);
    $('tourState').textContent = session.playing ? 'Presenting' : 'At your pace';
  }
  window.addEventListener('message', (e) => {
    if (!session || !from(e, $('reviewBrowser').contentWindow) ||
        e.data?.stop !== session.step || typeof e.data.caption !== 'string') return;
    $('reviewCaption').textContent = e.data.caption;
    $('reviewCaption').setAttribute('aria-busy', 'false');
    action('keep').disabled = false;
    if (e.data.interrupted) pause(true);
  });
  function stopSpeech() {
    if (!session.voice) return;
    session.voice = null;
    speechSynthesis.cancel();
  }
  function pause(discuss = false) {
    clearTimeout(session.timer);
    stopSpeech();
    session.playing = false;
    action('play').textContent = 'Play tour';
    $('tourState').textContent = discuss ? 'Discussing' : 'Paused';
  }
  function advance() {
    if (session.step === stops.length - 1) return finish();
    move(session.step + 1);
  }
  function present() {
    if (!session.playing) return;
    action('play').textContent = 'Pause';
    $('tourState').textContent = 'Presenting';
    session.timer = setTimeout(advance, 15000);
    if (session.spoken) speak();
  }
  function speak() {
    const voice = window.speechSynthesis?.getVoices().find(v => v.localService && v.lang.startsWith('en'));
    if (!voice) {
      session.spoken = false;
      action('read').textContent = 'Read aloud';
      $('voiceState').textContent = 'No English device voice available. Follow the written guide.';
      return;
    }
    clearTimeout(session.timer);
    stopSpeech();
    const utterance = new SpeechSynthesisUtterance(stops[session.step].slice(1).join(' '));
    utterance.voice = voice;
    session.voice = utterance;
    utterance.onend = utterance.onerror = (event) => {
      if (session?.voice !== utterance) return;
      session.voice = null;
      if (event.type === 'error') $('voiceState').textContent = 'Playback unavailable. Follow the written guide.';
      if (session.playing) session.timer = setTimeout(advance, 4500);
    };
    speechSynthesis.speak(utterance);
  }
  function stopMic() {
    const mic = session.mic;
    if (!mic) return;
    session.mic = null;
    mic.abort();
    action('talk').textContent = 'Dictate';
    $('voiceState').textContent = 'Microphone off. Review your text before saving.';
  }
  async function dictate() {
    pause(true);
    if (session.mic) return stopMic();
    const Speech = window.SpeechRecognition || window.webkitSpeechRecognition;
    const unavailable = 'On-device dictation isn’t available here. Type or use your keyboard’s dictation.';
    if (!Speech?.available || !('processLocally' in Speech.prototype)) {
      $('voiceState').textContent = unavailable;
      return;
    }
    const mic = new Speech();
    session.mic = mic;
    action('talk').textContent = 'Stop mic';
    $('voiceState').textContent = 'Checking on-device English dictation…';
    mic.processLocally = true;
    mic.lang = 'en-US';
    mic.onstart = () => {
      if (session?.mic === mic) $('voiceState').textContent = 'Listening on this device…';
    };
    mic.onresult = (event) => {
      if (session?.mic !== mic) return;
      $('thought').value = [$('thought').value, event.results[0][0].transcript].filter(Boolean).join(' ');
    };
    mic.onend = () => { if (session?.mic === mic) stopMic(); };
    mic.onerror = () => {
      if (session?.mic !== mic) return;
      stopMic();
      $('voiceState').textContent = 'No dictation received. Check microphone permission or type a note.';
    };
    try {
      const state = await Speech.available({ langs: [mic.lang], processLocally: true });
      if (session?.mic !== mic) return;
      if (state === 'available') return mic.start();
    } catch (error) {
      if (session?.mic !== mic) return;
      if (!(error instanceof DOMException)) throw error;
    }
    stopMic();
    $('voiceState').textContent = unavailable;
  }
  function record(text, label) {
    if (!text) return;
    const note = `${stops[session.step][0]} · ${label}: ${text}`;
    const field = $('minutes');
    field.value = [field.value.trimEnd(), note].filter(Boolean).join('\n');
    $('reviewReceipt').textContent = `Added to recap — ${note}`;
  }
  function capture() {
    stopMic();
    record($('thought').value.trim(), 'Discussion');
    $('thought').value = '';
  }
  function move(step) {
    clearTimeout(session.timer);
    stopSpeech();
    capture();
    session.step = step;
    showStep();
    present();
  }
  function updateSave() { action('save').disabled = !$('minutes').value.trim(); }
  function finish() {
    pause();
    capture();
    $('reviewSummary').hidden = false;
    dialog.querySelector('.review-body').hidden = action('finish').hidden = true;
    updateSave();
    $('minutes').focus();
  }
  function leave(save) {
    if (save) {
      const note = `Design review\n${$('minutes').value.trim()}`;
      session.owner.notes.push(note);
      const tab = session.owner === currentTask() ? currentTask().tabs.find(item => item.kind === 'Work') : session.owner;
      const thread = tab?.panel?.querySelector('.thread');
      if (thread) {
        thread.insertAdjacentHTML('beforeend', noteMarkup(note));
        thread.scrollTop = thread.scrollHeight;
      } else $('notice').textContent = 'Recap saved to Work';
    }
    session = null;
    dialog.close();
    dialog.replaceChildren();
    if (save && appearance.motion()) {
      $('deck').animate([{ opacity: .65, transform: 'translateY(4px)' }, { opacity: 1, transform: 'none' }], { duration: 180, easing: 'ease-out' });
    }
  }
  dialog.oncancel = (event) => {
    event.preventDefault();
    if ($('reviewSummary').hidden) finish();
    else action('back').click();
  };
  dialog.onclick = (event) => {
    const key = event.target.closest('[data-review]')?.dataset.review;
    if (!key) return;
    if (key !== 'talk') stopMic();
    switch (key) {
      case 'play':
        if (session.playing) return pause();
        session.playing = true;
        return present();
      case 'pause': pause(true); return $('thought').focus();
      case 'read':
        session.spoken = !session.spoken;
        action('read').textContent = session.spoken ? 'Mute' : 'Read aloud';
        if (session.spoken) return speak();
        stopSpeech();
        clearTimeout(session.timer);
        return present();
      case 'talk': return dictate();
      case 'add': pause(true); capture(); return $('thought').focus();
      case 'keep': pause(true); return record($('reviewCaption').textContent, 'Keep');
      case 'previous': return move(session.step - 1);
      case 'next': return advance();
      case 'finish': return finish();
      case 'back':
        $('reviewSummary').hidden = true;
        dialog.querySelector('.review-body').hidden = action('finish').hidden = false;
        return action('play').focus();
      case 'discard': return leave(false);
      case 'save': return leave(true);
    }
  };
  function suspend() {
    if (!session) return;
    pause();
    stopMic();
  }
  document.addEventListener('visibilitychange', () => { if (document.hidden) suspend(); });
  window.addEventListener('pagehide', suspend);
  function follow() {
    if (location.hash !== '#/present' || dialog.open) return;
    history.replaceState(null, '', location.pathname + location.search);
    taskTabs.show('Work');
    start();
  }
  window.addEventListener('hashchange', follow);
  follow();
  return { start };
})();
