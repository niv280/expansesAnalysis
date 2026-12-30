// Starts the dashboard inside this browser tab:
//   sign in -> download the data folder from OneDrive -> start Python (Pyodide)
//   -> build the same Dash app the desktop runs -> answer its requests locally
//   -> save any file the app changes back to OneDrive.
import { MicrosoftAuth, GraphSource, DevSource, ConflictError } from './storage.js';

const PYODIDE = 'https://cdn.jsdelivr.net/pyodide/v0.27.7/full/';
const settings = window.FINANCE_SETTINGS;
const BASE = location.pathname.replace(/[^/]*$/, '');            // e.g. /expansesAnalysis/
const DEV = ['localhost', '127.0.0.1'].includes(location.hostname) && new URLSearchParams(location.search).has('dev');

const $ = id => document.getElementById(id);
const ui = {
  text: t => { $('boot-text').textContent = t; },
  progress: pct => { $('boot-bar').hidden = false; $('boot-bar').firstElementChild.style.width = `${pct}%`; },
  error: e => {
    console.error(e);
    $('boot-bar').hidden = true; $('boot-error').hidden = false;
    $('boot-error').textContent = String(e && e.message || e);
    $('boot-signout').hidden = DEV;
  },
};

function loadScript(src) {
  return new Promise((resolve, reject) => {
    const el = document.createElement('script');
    el.src = src; el.async = false;
    el.onload = resolve; el.onerror = () => reject(new Error(`Could not load ${src}`));
    document.body.appendChild(el);
  });
}

// ---------------------------------------------------------------- saving ---
const badge = $('sync-badge');
function setBadge(text, cls) { badge.textContent = text; badge.className = cls || ''; }

function makeSaver(py, source, etags) {
  const changedFiles = py.globals.get('changed_files');
  let timer = null, running = false, again = false, halted = false, pending = false;

  async function run() {
    if (halted) return;
    if (running) { again = true; return; }
    running = true;
    try {
      const { changed, removed } = JSON.parse(changedFiles());
      if (changed.length || removed.length) setBadge('Saving to OneDrive…');
      for (const path of changed) etags[path] = await source.write(path, py.FS.readFile(`/app/data/${path}`), etags[path]);
      for (const path of removed) { await source.remove(path, etags[path]); delete etags[path]; }
      if (changed.length || removed.length) { setBadge('Saved to OneDrive ✓'); setTimeout(() => { if (!halted && !pending) setBadge('', 'idle'); }, 1800); }
      pending = false;
    } catch (e) {
      halted = true; pending = true;        // never overwrite: stop saving and tell the user
      console.error(e);
      setBadge(e instanceof ConflictError
        ? 'These files changed elsewhere. Click to reload (your last change was not saved).'
        : `Could not save to OneDrive: ${e.message}. Click to reload.`, 'bad');
      badge.onclick = () => location.reload();
    } finally {
      running = false;
      if (again) { again = false; run(); }
    }
  }

  window.addEventListener('beforeunload', ev => { if (pending && !halted) { ev.preventDefault(); ev.returnValue = ''; } });
  return () => { pending = true; clearTimeout(timer); timer = setTimeout(run, 400); };
}

// ------------------------------------------------- Dash requests, locally ---
function routeDashRequests(py, afterUpdate) {
  const handle = py.globals.get('handle');
  const realFetch = window.fetch.bind(window);
  const LOCAL = /^(_dash-layout|_dash-dependencies|_dash-update-component|_reload-hash)$/;
  window.fetch = async (input, init = {}) => {
    const req = typeof input === 'string' || input instanceof URL ? null : input;
    const url = new URL(req ? req.url : input, location.href);
    const rel = url.origin === location.origin && url.pathname.startsWith(BASE) ? url.pathname.slice(BASE.length) : null;
    if (rel === null || !LOCAL.test(rel)) return realFetch(input, init);
    const method = (init.method || (req && req.method) || 'GET').toUpperCase();
    const body = init.body != null ? String(init.body) : (req && method !== 'GET' ? await req.text() : null);
    await new Promise(r => setTimeout(r, 0));                    // let the page paint its spinner first
    let reply;
    try {
      reply = JSON.parse(handle(method, `/${rel}${url.search}`, body, 'application/json'));
    } catch (e) {                                                // a Python error outside Flask's own handling
      console.error(`Dashboard request ${rel} failed:`, e);
      return new Response('{}', { status: 500, headers: { 'Content-Type': 'application/json' } });
    }
    if (rel === '_dash-update-component') afterUpdate();
    // 204 (nothing to update) must not carry a body, or the browser refuses to build the response
    const empty = reply.status === 204 || reply.status === 304;
    return new Response(empty ? null : reply.body, { status: reply.status, headers: { 'Content-Type': reply.type } });
  };
}

// --------------------------------------------------------- Dash's own page ---
// Python renders the normal Dash index page; take its stylesheets and scripts
// and add them to this page. Component bundles are plain static files here, so
// the cache-busting fingerprint Dash puts in their names is removed.
async function mountDash(indexHtml) {
  const doc = new DOMParser().parseFromString(indexHtml, 'text/html');
  for (const link of doc.querySelectorAll('link[rel="stylesheet"]')) {
    const el = document.createElement('link');
    el.rel = 'stylesheet'; el.href = link.getAttribute('href');
    document.head.appendChild(el);
  }
  for (const script of doc.querySelectorAll('script')) {
    const src = script.getAttribute('src');
    if (src) {
      await loadScript(src.includes('/_dash-component-suites/') ? src.replace(/\.v[0-9a-zA-Z_]+m\d+(?=\.)/, '') : src.replace(/\?m=[\d.]+$/, ''));
    } else {
      const el = document.createElement('script');
      if (script.id) el.id = script.id;
      if (script.type) el.type = script.type;
      el.textContent = script.textContent;
      document.body.appendChild(el);
    }
  }
}

// ------------------------------------------------------------------ start ---
async function start(source) {
  $('boot-signin').hidden = true;
  ui.progress(5); ui.text('Starting Python in this tab…');
  await loadScript(`${PYODIDE}pyodide.js`);
  const py = await loadPyodide({ indexURL: PYODIDE });
  ui.progress(20); ui.text('Loading the data libraries…');
  await py.loadPackage(['micropip', 'pandas']);
  const wanted = (await (await fetch('requirements-web.txt')).text()).split('\n').map(l => l.trim()).filter(l => l && !l.startsWith('#'));
  const micropip = py.pyimport('micropip');
  await micropip.install(wanted);
  ui.progress(50); ui.text('Reading your files from OneDrive…');

  py.unpackArchive(await (await fetch('app.zip')).arrayBuffer(), 'zip', { extractDir: '/app' });
  py.FS.mkdirTree('/app/data');
  const entries = await source.list();
  const etags = {};
  let done = 0;
  await Promise.all(entries.map(async entry => {
    const bytes = await source.read(entry);
    const full = `/app/data/${entry.path}`;
    py.FS.mkdirTree(full.slice(0, full.lastIndexOf('/')));
    py.FS.writeFile(full, bytes);
    etags[entry.path] = entry.etag;
    ui.progress(50 + Math.round(30 * ++done / entries.length));
  }));
  if (!entries.some(e => /^transactions_.*\.csv$/.test(e.path))) throw new Error('No transaction files were found in the OneDrive data folder.');

  ui.progress(82); ui.text('Building the dashboard…');
  await new Promise(r => setTimeout(r, 30));
  py.runPython(await (await fetch('runtime.py')).text());
  const indexHtml = py.globals.get('start')(BASE);
  routeDashRequests(py, makeSaver(py, source, etags));
  ui.progress(95);
  await mountDash(indexHtml);
  $('boot').remove();
}

async function main() {
  try {
    if (DEV) return await start(new DevSource());
    if (!settings.clientId) throw new Error('This page is not configured yet: web/settings.js has no clientId.');
    const auth = new MicrosoftAuth(settings);
    $('boot-signout').onclick = () => { auth.signOut(); location.reload(); };
    await auth.finishSignIn();
    if (!auth.signedIn) {
      $('boot-signin').hidden = false;
      $('boot-signin').onclick = () => auth.startSignIn().catch(ui.error);
      return;
    }
    await start(new GraphSource(auth, settings.dataFolder));
  } catch (e) { ui.error(e); }
}
main();
