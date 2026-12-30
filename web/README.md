# Browser version (GitHub Pages)

The same dashboard, running entirely inside a browser tab. GitHub Pages serves
only the code. After you sign in with your personal Microsoft account, the page
downloads the data folder from your OneDrive, runs the Python app in the tab
(Pyodide), and saves any change you make (categories, comments, ignore rules,
manual entries, imported broker files) back to OneDrive.

What it cannot do: **Fetch** (bank scraping) and **live prices**. Those run on the
home computer, which writes into the same OneDrive folder.

## One-time setup

1. **Register the app** at <https://entra.microsoft.com> → App registrations → New registration
   - Name: `Finance Dashboard` (this becomes the OneDrive folder name `Apps/Finance Dashboard`)
   - Supported account types: *Personal Microsoft accounts only*
   - Redirect URI: platform **Single-page application**, value `https://<user>.github.io/<repo>/`
   - No client secret, no extra API permissions: the page asks for `Files.ReadWrite.AppFolder`
     at sign-in, which limits it to its own folder.
2. Put the *Application (client) ID* in `web/settings.js` (`clientId`). It is not a secret.
3. In the repository settings enable **Pages → Source: GitHub Actions**. Every push to
   `main` that touches the dashboard rebuilds the site (`.github/workflows/pages.yml`).
4. Open the page and sign in once. OneDrive creates `Apps/Finance Dashboard/`.
5. Move the dashboard's `data` folder into that folder and point the desktop
   project's `data` link at it, so desktop and browser share one copy.

## How it is put together

| File | Role |
|---|---|
| `index.html`, `boot.js` | Sign-in screen, start-up, routing of Dash requests to the in-tab Python app |
| `storage.js` | Microsoft sign-in (OAuth code flow with PKCE, no library) and OneDrive file access |
| `runtime.py` | Starts the Dash app in Pyodide and reports which files it changed |
| `requirements-web.txt` | Exact package versions for both the build and the browser |
| `tools/build_web.py` | Builds `site/`; refuses to include data or config files |
| `tools/web_dev_server.py` | Local stand-in for Pages + OneDrive, for testing with a copy of the data |

Saving is conflict-safe: if a file changed in OneDrive after the page loaded it
(for example the desktop dashboard edited it), the page does not overwrite it and
asks for a reload instead.

## Try it locally

```bash
python3 tools/build_web.py
```

```bash
python3 tools/web_dev_server.py /path/to/a/COPY/of/data
```

Then open <http://127.0.0.1:8770/?dev>. The `?dev` switch only works on localhost.
