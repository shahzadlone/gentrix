import {useLayoutEffect, useState} from 'react';
import {createRoot} from 'react-dom/client';
import {ChatTranscriptPanel, ChatComposer} from '@source-inc/gents-desktop-chat';
import 'css-gents-desktop-tokens/semantic.css';
import 'css-gents-desktop-ui/styles.css';
import 'css-gents-desktop-chat/styles.css';
import './surface.css';

// Local transcript fixture. No Gents runtime, agent authority or network endpoint.
const sessions = [
  ['Ridgeline', 'Compare the two routes before I publish the guide.', 'The **Skyline Trail** gains 1,700 ft. Panorama Point gains 1,270 ft. Keep both elevations visible in the smaller layout.'],
  ['Review', 'What should we verify on mobile?', 'Check the **first line** at narrow widths, then reopen the composer. The draft should still be here.'],
].map(([title,prompt,response],i)=>({
  sessionId:`fixture-${i}`, title, status:'active', turnState:'completed', latestRequestId:'first',
  queuedTurns:[], foldedInputs:[], goal:null,
  timelineItems:[
    {kind:'userMessage', itemKey:'prompt', requestId:'first', inputRequestId:'first', ownsTurn:true, content:prompt, timestamp:null, reconstruction:{state:'ready'}},
    {kind:'assistantMessage', itemKey:'summary', requestId:'first', sequence:1, content:response, reasoning:null, timestamp:null, reconstruction:{state:'ready'}},
  ],
}));

function Pane({initial}) {
  const [active, select] = useState(0);
  const [drafts, update] = useState(initial);
  const [readonly, lock] = useState(false);
  const session = sessions[active];
  const draft = drafts[session.sessionId] ?? '';
  useLayoutEffect(() => {
    const node = document.querySelector('textarea');
    // The private fixture emits only geometry and draft length, never text.
    const report = () => {
      const box = node?.getBoundingClientRect();
      document.title = `Gentrix · ${session.title} · ${readonly ? 'read' : 'edit'} · ${draft.length} · ${Math.round(box?.y ?? 0)}`;
    };
    const changes = new ResizeObserver(report);
    if (node) changes.observe(node);
    changes.observe(document.body);
    report();
    return () => changes.disconnect();
  }, [session,draft,readonly]);
  return <main>
    <header><strong>Gents</strong><span>Session pane</span><button onClick={() => lock(!readonly)}>{readonly?'Edit here':'View only'}</button></header>
    <nav aria-label="Session">{sessions.map((s,i)=><button key={s.sessionId} aria-pressed={i===active} onClick={()=>select(i)}>{s.title}</button>)}</nav>
    <section className="chat-main">
      <ChatTranscriptPanel key={`transcript-${session.sessionId}`} selectedSessionId={session.sessionId} session={session} showGoal={false}/>
      {readonly ? <aside>View only · {draft.length ? 'Unsent draft kept' : 'No draft'}</aside> :
        <ChatComposer key={session.sessionId} draft={draft} onDraftChange={text=>{
          update(old=>({...old,[session.sessionId]:text}));
          window.privateDraft?.save(session.sessionId, text);
        }}
          canSend={false} sending={false} interruptVisible={false} activeRequestId={null} activityStatus={null}
          rowCount={1} approxSerializedBytes={0} agentLabel="Gents" turnState="completed" onSend={e=>e.preventDefault()}/>}
    </section>
    <footer>Local transcript · Sending disabled</footer>
  </main>;
}
async function start() {
  const initial = await window.privateDraft?.load() ?? {};
  createRoot(document.getElementById('app')).render(<Pane initial={initial}/>);
}
start();
