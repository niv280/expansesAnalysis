// Where the dashboard's files live. Two back-ends with the same four methods:
//   list()                      -> [{path, size, etag, url?}]
//   read(entry)                 -> Uint8Array
//   write(path, bytes, etag)    -> new etag   (throws ConflictError if the file changed elsewhere)
//   remove(path, etag)
// GraphSource talks to the signed-in user's OneDrive (the whole drive or only the
// app folder, depending on the permission in settings.js); DevSource talks to
// tools/web_dev_server.py and exists only for testing on localhost.

export class ConflictError extends Error {}

// Local leftovers that the browser version neither needs nor may touch.
export const SKIP = /(^|\/)(_backups-[^/]*|[^/]*\.backup|[^/]*\.backup\.json|[^/]*\.tmp|\.config[^/]*)(\/|$)/;

const encodePath = p => p.split('/').map(encodeURIComponent).join('/');

// A path is only ever a plain chain of names: no "..", no ".", no empty part, no
// backslash, no colon (OneDrive's own path syntax) and no control characters.
// Everything the page sends to OneDrive goes through this, so a path can never
// lead out of the data folder.
export function safePath(path, what = 'path') {
  const parts = String(path ?? '').split('/');
  const bad = p => p === '' || p === '.' || p === '..' || /[\\:\u0000-\u001f]/.test(p) || p !== p.trim();
  if (parts.some(bad)) throw new Error(`Refusing an unsafe OneDrive ${what}: "${path}".`);
  return parts.join('/');
}

// ---------------------------------------------------------------- sign-in ---
// OAuth 2.0 authorization-code flow with PKCE, written out by hand so the page
// that handles the tokens loads no third-party sign-in library.
const TOKENS = 'finance.tokens', PENDING = 'finance.pkce';
const b64url = bytes => btoa(String.fromCharCode(...new Uint8Array(bytes))).replace(/\+/g, '-').replace(/\//g, '_').replace(/=+$/, '');
const randomString = n => b64url(crypto.getRandomValues(new Uint8Array(n)));

export class MicrosoftAuth {
  constructor(settings) {
    this.settings = settings;
    this.endpoint = `${settings.authority}/oauth2/v2.0`;
    this.redirectUri = location.origin + location.pathname.replace(/index\.html$/, '');
  }

  // A sign-in made under another permission (settings.js was changed) does not count.
  get signedIn() {
    const t = JSON.parse(sessionStorage.getItem(TOKENS) || 'null');
    if (t && t.scope !== this.settings.scopes.join(' ')) { this.signOut(); return false; }
    return !!t;
  }

  async startSignIn() {
    const verifier = randomString(64), state = randomString(16);
    const challenge = b64url(await crypto.subtle.digest('SHA-256', new TextEncoder().encode(verifier)));
    sessionStorage.setItem(PENDING, JSON.stringify({ verifier, state }));
    const q = new URLSearchParams({
      client_id: this.settings.clientId, response_type: 'code', redirect_uri: this.redirectUri,
      response_mode: 'fragment', scope: this.settings.scopes.join(' '), state,
      code_challenge: challenge, code_challenge_method: 'S256', prompt: 'select_account',
    });
    location.assign(`${this.endpoint}/authorize?${q}`);
  }

  // Call once on page load: completes a sign-in if we are returning from Microsoft.
  async finishSignIn() {
    if (!location.hash.includes('code=') && !location.hash.includes('error=')) return;
    const reply = new URLSearchParams(location.hash.slice(1));
    history.replaceState(null, '', location.pathname + location.search);   // drop the code from the address bar
    const pending = JSON.parse(sessionStorage.getItem(PENDING) || 'null');
    sessionStorage.removeItem(PENDING);
    if (reply.get('error')) throw new Error(`Microsoft sign-in failed: ${reply.get('error_description') || reply.get('error')}`);
    if (!pending || reply.get('state') !== pending.state) throw new Error('Sign-in reply did not match this browser tab. Please sign in again.');
    await this.#token({ grant_type: 'authorization_code', code: reply.get('code'), redirect_uri: this.redirectUri, code_verifier: pending.verifier });
  }

  async #token(fields) {
    const res = await fetch(`${this.endpoint}/token`, {
      method: 'POST', headers: { 'Content-Type': 'application/x-www-form-urlencoded' },
      body: new URLSearchParams({ client_id: this.settings.clientId, scope: this.settings.scopes.join(' '), ...fields }),
    });
    const data = await res.json();
    if (!res.ok) { this.signOut(); throw new Error(`Microsoft sign-in failed: ${data.error_description || data.error || res.status}`); }
    sessionStorage.setItem(TOKENS, JSON.stringify({
      access: data.access_token, refresh: data.refresh_token, expires: Date.now() + (data.expires_in - 120) * 1000,
      scope: this.settings.scopes.join(' ') }));
  }

  async accessToken() {
    let t = JSON.parse(sessionStorage.getItem(TOKENS) || 'null');
    if (!t) throw new Error('Not signed in.');
    if (Date.now() >= t.expires) {
      if (!t.refresh) { this.signOut(); throw new Error('The sign-in expired. Reload the page and sign in again.'); }
      await this.#token({ grant_type: 'refresh_token', refresh_token: t.refresh });
      t = JSON.parse(sessionStorage.getItem(TOKENS));
    }
    return t.access;
  }

  signOut() { sessionStorage.removeItem(TOKENS); sessionStorage.removeItem(PENDING); }
}

// --------------------------------------------------------------- OneDrive ---
export class GraphSource {
  constructor(auth, folder) {
    this.auth = auth;
    // The one folder this page works in. It is required: without it the page
    // would be working in the top of the OneDrive.
    if (!String(folder ?? '').trim()) throw new Error('web/settings.js has no dataFolder.');
    this.folder = safePath(String(folder).replace(/^\/+|\/+$/g, ''), 'data folder');
    // With the app-folder permission every path starts at Apps/<app name>/;
    // otherwise at the top of the OneDrive.
    this.appFolder = (auth.settings.scopes || []).includes('Files.ReadWrite.AppFolder');
    this.root = 'https://graph.microsoft.com/v1.0/me/drive/' + (this.appFolder ? 'special/approot' : 'root');
    this.base = `${this.root}:/${encodePath(this.folder)}`;      // every request starts with this
  }

  // The sign-in token is sent to Microsoft's file service only, and only for an
  // address inside the data folder. (The one exception is the first request with
  // the app-folder permission, which makes OneDrive create that folder.)
  #allowed(url, method) {
    if (url === this.root) return this.appFolder && method === 'GET';
    return url.startsWith(this.base + '/') || url.startsWith(this.base + ':/');
  }

  async #call(url, init = {}, { listingPage = false } = {}) {
    const method = init.method || 'GET';
    // A further page of a folder listing comes as a ready-made address from
    // Microsoft; it is only ever read, and only from Microsoft's file service.
    const ok = listingPage ? (method === 'GET' && url.startsWith('https://graph.microsoft.com/v1.0/'))
                           : this.#allowed(url, method);
    if (!ok) throw new Error('Refusing a OneDrive request outside the data folder.');
    const headers = { ...(init.headers || {}), Authorization: `Bearer ${await this.auth.accessToken()}` };
    for (let attempt = 0; ; attempt++) {
      const res = await fetch(url, { ...init, headers });
      if ((res.status === 429 || res.status >= 500) && attempt < 3) {      // throttled or a passing server error
        await new Promise(r => setTimeout(r, 1000 * (Number(res.headers.get('Retry-After')) || 2 ** attempt)));
        continue;
      }
      return res;
    }
  }

  #item(path) { return `${this.base}/${encodePath(safePath(path))}`; }

  async list() {
    if (this.appFolder) await this.#call(this.root);  // first use creates the app folder
    const out = [], todo = [''];
    while (todo.length) {
      const dir = todo.pop();
      let url = `${this.base}${dir ? `/${encodePath(safePath(dir))}` : ''}:/children?$top=200`;
      let next = false;
      while (url) {
        const res = await this.#call(url, {}, { listingPage: next });
        if (res.status === 404) {
          if (!dir) throw new Error(`OneDrive folder "${this.appFolder ? 'Apps/<this app>/' : ''}${this.folder}" was not found. Put the dashboard data there first.`);
          break;
        }
        if (!res.ok) throw new Error(`OneDrive listing failed (${res.status}).`);
        const page = await res.json();
        for (const it of page.value) {
          const path = dir ? `${dir}/${it.name}` : it.name;
          if (SKIP.test(path)) continue;
          if (it.remoteItem) continue;                 // a shortcut to a folder somewhere else: never followed
          try { safePath(path); } catch { continue; }  // a name this page would not write either
          if (it.folder) todo.push(path);
          else out.push({ path, size: it.size, etag: it.eTag, url: it['@microsoft.graph.downloadUrl'] });
        }
        url = page['@odata.nextLink'];
        next = true;
      }
    }
    return out;
  }

  async read(entry) {
    // The listing carries a short-lived pre-authorised link; fall back to the API.
    let res = entry.url ? await fetch(entry.url) : null;
    if (!res || !res.ok) res = await this.#call(`${this.#item(entry.path)}:/content`);
    if (!res.ok) throw new Error(`Could not download ${entry.path} (${res.status}).`);
    return new Uint8Array(await res.arrayBuffer());
  }

  async write(path, bytes, etag) {
    const headers = { 'Content-Type': 'application/octet-stream' };
    if (etag) headers['If-Match'] = etag;
    const res = await this.#call(`${this.#item(path)}:/content`, { method: 'PUT', headers, body: bytes });
    if (res.status === 412 || res.status === 409) throw new ConflictError(path);
    if (!res.ok) throw new Error(`Could not save ${path} to OneDrive (${res.status}).`);
    return (await res.json()).eTag;
  }

  async remove(path, etag) {
    const res = await this.#call(this.#item(path), { method: 'DELETE', headers: etag ? { 'If-Match': etag } : {} });
    if (res.status === 412) throw new ConflictError(path);
    if (!res.ok && res.status !== 404) throw new Error(`Could not delete ${path} from OneDrive (${res.status}).`);
  }
}

// ------------------------------------------------------- local test only ---
export class DevSource {
  async list() { return (await (await fetch('__data/list')).json()).filter(e => !SKIP.test(e.path)); }
  async read(entry) { return new Uint8Array(await (await fetch(`__data/file/${encodePath(entry.path)}`)).arrayBuffer()); }
  async write(path, bytes, etag) {
    const res = await fetch(`__data/file/${encodePath(path)}`, { method: 'PUT', body: bytes, headers: etag ? { 'If-Match': etag } : {} });
    if (res.status === 412) throw new ConflictError(path);
    if (!res.ok) throw new Error(`dev save failed (${res.status})`);
    return res.headers.get('ETag');
  }
  async remove(path, etag) {
    const res = await fetch(`__data/file/${encodePath(path)}`, { method: 'DELETE', headers: etag ? { 'If-Match': etag } : {} });
    if (res.status === 412) throw new ConflictError(path);
  }
}
