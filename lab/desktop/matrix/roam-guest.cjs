// Use two fresh origins. The Pi protocol fixture cannot talk to the draft host.
const { BrowserWindow, session } = require('electron');
const { createServer } = require('node:http');
const { readFileSync } = require('node:fs');
const { join } = require('node:path');
const { once } = require('node:events');
const { setTimeout: delay } = require('node:timers/promises');
const assert = require('node:assert/strict');

async function serve(paths) {
  const server = createServer((req,res) => {
    if (!Object.hasOwn(paths,req.url) || req.method!=='GET') return res.writeHead(404).end();
    res.writeHead(200, {'Content-Type':req.url.endsWith('.js')?'text/javascript':'text/html; charset=utf-8', 'Cache-Control':'no-store'});
    res.end(paths[req.url]);
  });
  server.listen(0,'127.0.0.1');
  await once(server,'listening');
  return {origin:`http://127.0.0.1:${server.address().port}`,close:()=>server.close()};
}

class RoamGuest {
  async mount(width) {
    const file = name => readFileSync(join(process.env.GENTRIX_SDK,name));
    this.child=await serve({'/stand-in.html':file('stand-in.html'),'/stand-in.js':file('stand-in.js')});
    this.parent=await serve({'/roam.js':file('roam.js'),'/':`<!doctype html><meta charset=utf-8>
      <style>body{background:#101916;color:#78efb4;font:14px system-ui;margin:0}header{padding:14px 16px}main{position:relative}iframe{width:100%;height:394px;border:none}</style>
      <header>Pi Roam &nbsp; / &nbsp; Upstream bridge fixture</header><main></main>
      <script type=module>
      import {FramedRoam} from './roam.js';
      const bridge=new FramedRoam('${this.child.origin}/stand-in.html');
      window.visit=bridge.mount(document.querySelector('main'),state=>{window.current=state});
      </script>`});
    const profile=session.fromPartition('matrix-roam');
    profile.setPermissionCheckHandler(()=>false);
    profile.setPermissionRequestHandler((_wc,_permission,done)=>done(false));
    profile.webRequest.onBeforeRequest(({url},done)=>done({cancel:![this.parent.origin,this.child.origin].includes(new URL(url).origin)}));
    this.win=new BrowserWindow({show:false,width,height:448,frame:false,webPreferences:{session:profile,offscreen:true,sandbox:true,contextIsolation:true,nodeIntegration:false,backgroundThrottling:false}});
    const page=this.win.webContents;
    page.setWindowOpenHandler(()=>({action:'deny'}));
    page.on('will-navigate',e=>e.preventDefault());
    await page.loadURL(this.parent.origin+'/');
    await this.ready('/stand-in.html');
  }
  async ready(route) {
    const page=this.win.webContents;
    const until=Date.now()+5500;
    while(Date.now()<until) {
      const state=await page.executeJavaScript('window.current');
      if (state && !state.covered && state.route===route) return;
      await delay(8);
    }
    throw Error('Roam route did not settle: '+route);
  }
  async draw({width}) {
    await this.mount(width);
    const page=this.win.webContents;
    const route='/stand-in/next?view=two';
    await page.executeJavaScript(`window.visit.navigate('${route}')`);
    await this.ready(route);
    const covered=await page.executeJavaScript('window.visit.resize(36); window.current.covered');
    assert(covered);
    await this.ready(route);
    const image=await require('./paint.cjs')(page,width);
    return {route,pid:page.getOSProcessId(),image};
  }
  async close() {
    if (!this.win) return;
    assert(await this.win.webContents.executeJavaScript('window.visit.park();window.current.covered'));
    this.win.destroy();
    this.win=null;
    this.child.close();this.parent.close();
  }
}
module.exports=RoamGuest;
