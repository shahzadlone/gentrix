import {build} from 'esbuild';
import {resolve} from 'node:path';
import {copyFile} from 'node:fs/promises';

// Compile from the upstream source tree; do not vendor or patch the app shell.
const source = process.env.GENTS_ROOT;
if (!source) throw new Error('Set GENTS_ROOT to the pinned Gents checkout');
const packages = ['chat', 'client', 'ui', 'tokens'].map(s => `gents-desktop-${s}`);
const alias = Object.fromEntries(packages.flatMap(p => {
  const dir = resolve(source, 'packages', p);
  return [[`@source-inc/${p}`,resolve(dir, 'src/index.ts')], [`css-${p}`,dir]];
}));
await build({
  entryPoints: ['pane.jsx'], outdir: 'dist', bundle: true, jsx: 'automatic', alias,
  minify: true, platform: 'browser', nodePaths: [resolve('node_modules')],
  define: {'process.env.NODE_ENV': '"production"'}, legalComments: 'eof',
});
await copyFile('shell.html', 'dist/index.html');
