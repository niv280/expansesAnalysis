// Offline checks for web/storage.js: the page can only reach its data folder in
// OneDrive. The network is faked; nothing is sent anywhere.
// Run:  node tools/check_storage.mjs
import fs from 'node:fs'; import path from 'node:path';
import { fileURLToPath } from 'node:url';
import { GraphSource, safePath, SKIP } from '../web/storage.js';
let pass = 0, fail = 0; const check = (n, ok) => { ok ? pass++ : (fail++, console.log('FAIL', n)); };
const FOLDER = 'Finance/Dashboard/data';
const BASE = 'https://graph.microsoft.com/v1.0/me/drive/root:/Finance/Dashboard/data';
const calls = []; let pages;
globalThis.fetch = async (url, init = {}) => {
  calls.push({ url, method: init.method || 'GET', auth: init.headers?.Authorization });
  const reply = body => ({ status: 200, ok: true, json: async () => body, arrayBuffer: async () => new ArrayBuffer(1), headers: { get: () => null } });
  if (pages && pages[url]) return reply(pages[url]);
  return reply({ eTag: 'e2', value: [] });
};
const auth = { settings: { scopes: ['Files.ReadWrite', 'offline_access'] }, accessToken: async () => 'TOKEN' };
const g = new GraphSource(auth, FOLDER);
const throws = async f => { try { await f(); return false; } catch { return true; } };

// hostile paths never produce a request
for (const p of ['../secret.txt', '../../x', 'a/../../b', '/etc/passwd', 'a//b', './a', 'a\\..\\b', 'x:/children', '', ' a', 'a/ ', 'a\u0000b', '..']) {
  calls.length = 0;
  check('write refused: ' + JSON.stringify(p), await throws(() => g.write(p, new Uint8Array(1))) && calls.length === 0);
  check('remove refused: ' + JSON.stringify(p), await throws(() => g.remove(p)) && calls.length === 0);
  check('read refused: ' + JSON.stringify(p), await throws(() => g.read({ path: p })) && calls.length === 0);
}
// hostile / missing data folder
for (const f of ['', '   ', '/', '..', 'a/../..', 'Finance/../../Documents', undefined])
  check('folder refused: ' + JSON.stringify(f), await throws(async () => new GraphSource(auth, f)));

// normal work stays inside the folder, and the token goes only there
calls.length = 0;
await g.write('investments/journal.csv', new Uint8Array(1), 'e');
await g.remove('old file.csv', 'e');
await g.read({ path: 'categories.json' });
check('3 requests', calls.length === 3);
check('all inside the data folder', calls.every(c => c.url.startsWith(BASE + '/')));
check('token sent only inside the folder', calls.every(c => c.auth === 'Bearer TOKEN'));

// listing: shortcuts and odd names are skipped, sub-folders are followed inside the folder, paging is read-only
pages = {
  [BASE + ':/children?$top=200']: { value: [
    { name: 'a.csv', eTag: '1' }, { name: 'investments', folder: {} }, { name: 'elsewhere', folder: {}, remoteItem: { id: 'x' } },
    { name: '..', folder: {} }, { name: '.config.vault.json' } ],
    '@odata.nextLink': 'https://graph.microsoft.com/v1.0/me/drive/items/ABC/children?$skiptoken=1' },
  'https://graph.microsoft.com/v1.0/me/drive/items/ABC/children?$skiptoken=1': { value: [{ name: 'b.csv', eTag: '2' }] },
  [BASE + '/investments:/children?$top=200']: { value: [{ name: 'journal.csv', eTag: '3' }] },
};
calls.length = 0;
const files = (await g.list()).map(f => f.path).sort();
check('listing result', JSON.stringify(files) === JSON.stringify(['a.csv', 'b.csv', 'investments/journal.csv']));
check('listing requests are all GET', calls.every(c => c.method === 'GET'));
check('no request for the shortcut or ".."', !calls.some(c => c.url.includes('elsewhere') || c.url.includes('..')));

// a next-page address that is not Microsoft's file service is refused
pages = { [BASE + ':/children?$top=200']: { value: [], '@odata.nextLink': 'https://evil.example/steal' } };
calls.length = 0;
check('foreign next page refused', await throws(() => g.list()) && !calls.some(c => c.url.includes('evil')));

// every real file name in the data folder (when there is one) is accepted
const dataDir = fileURLToPath(new URL('../data', import.meta.url));
if (fs.existsSync(dataDir)) {
  const walk = (d, rel = '') => fs.readdirSync(d, { withFileTypes: true }).flatMap(e => e.isDirectory() ? walk(path.join(d, e.name), rel + e.name + '/') : [rel + e.name]);
  const real = walk(fs.realpathSync(dataDir)).filter(p => !SKIP.test(p));
  check('all real files pass', real.every(p => { try { safePath(p); return true; } catch { return false; } }));
}
console.log(fail ? `${fail} FAILED` : `OK: ${pass}/${pass}`);
process.exit(fail ? 1 : 0);
