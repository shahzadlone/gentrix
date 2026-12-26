// Same disposable server and test identity as Roam's host-bridge/test/test-pi.ts.
// No owner links, machine installation, provider accounts or persistent profile.
import { BACKGROUND_CONTEXT as context, SIGN_IN_STORAGE } from '@earendil-works/pi-roam/v1';
import { SignIns } from '@earendil-works/pi-roam/v1/server/sign-in';
import { testServer, owner, thingsStore } from '@earendil-works/pi-roam/v1/testing';
import { createInterface } from 'node:readline';

import {readdirSync, existsSync} from 'node:fs';

// Limit the server to the bridge and its actual dependency closure. In particular
// this exercise needs no providers, agent plugins, terminals or account sync.
const plugins = new URL('./node_modules/@earendil-works/pi-roam/plugins/',import.meta.url);
const keep = ['sign-in','control','chrome','things','host-bridge'];
const leaveOut = readdirSync(plugins).filter(name => !keep.includes(name) &&
  existsSync(new URL(`${name}/plugin.json`,plugins)));
const server = await testServer({leaveOut}, context);
try {
  const {person, name} = await owner(server, context);
  const {pi} = await thingsStore(server.host, context);
  const origin = `http://127.0.0.1:${server.port}`;
  for await (const line of createInterface({input: process.stdin})) {
    if (line !== 'new') break;
    const issued = await server.host.root(async ctx => (await ctx.get(SignIns, {})).issue(
      {person, name, provider:'test', subject:person, label:'browser test', kind:'browser'}, ctx), context);
    // Private pipe straight to the sidecar, never sent to the desktop or logs.
    process.stdout.write(JSON.stringify({origin, path:`/w/${pi}/settings`, storage:SIGN_IN_STORAGE, value:issued.token})+'\n');
  }
} finally {
  await server.close(context);
}
