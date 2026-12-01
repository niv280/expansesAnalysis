/*
 * Re-applies the visaCal login-race fix to israeli-bank-scrapers after any
 * `npm install` (the library is a dependency, so a reinstall would otherwise
 * wipe the edit). Idempotent and version-safe: it does nothing if the fix is
 * already present, and skips quietly if the library's code has changed so the
 * anchor no longer matches (so it can never corrupt a new version).
 *
 * Why: Cal's login is an Angular reactive form in an iframe. Typing at full
 * speed races Angular's change-detection, the form never validates, the submit
 * button stays disabled, and login hangs. We type slowly with focus and wait
 * for submit to enable.
 */
const fs = require('fs');
const path = require('path');

const FILE = path.join(__dirname, '..', 'node_modules', 'israeli-bank-scrapers',
  'lib', 'scrapers', 'visa-cal.js');
const MARKER = 'PATCH (visaCal login race)';
const ANCHOR = "    return Promise.resolve('09031987-273E-2311-906C-8AF85B17C8D9');\n" +
  "  }\n  getLoginOptions(credentials) {";
const INJECTED = "    return Promise.resolve('09031987-273E-2311-906C-8AF85B17C8D9');\n" +
  "  }\n" +
  "  async fillInputs(pageOrFrame, fields) {\n" +
  "    // PATCH (visaCal login race): Cal's login is an Angular reactive form inside an\n" +
  "    // iframe. Typing at full speed races Angular's change-detection (dropped chars /\n" +
  "    // lost focus), so the form never validates, the submit button stays disabled,\n" +
  "    // and the login hangs at random points. Focus each field, type slowly, then wait\n" +
  "    // for the submit button to actually enable before the base class clicks it.\n" +
  "    for (const field of fields) {\n" +
  "      await pageOrFrame.waitForSelector(field.selector, { visible: true, timeout: 20000 });\n" +
  "      await pageOrFrame.click(field.selector);\n" +
  "      await pageOrFrame.$eval(field.selector, el => { el.value = ''; });\n" +
  "      await pageOrFrame.type(field.selector, field.value, { delay: 130 });\n" +
  "      await pageOrFrame.$eval(field.selector, el => {\n" +
  "        el.dispatchEvent(new Event('input', { bubbles: true }));\n" +
  "        el.dispatchEvent(new Event('change', { bubbles: true }));\n" +
  "        el.dispatchEvent(new Event('blur', { bubbles: true }));\n" +
  "      });\n" +
  "    }\n" +
  "    try {\n" +
  "      await pageOrFrame.waitForFunction(() => {\n" +
  "        const b = document.querySelector('button[type=\"submit\"]');\n" +
  "        return b && !b.disabled && b.getAttribute('aria-disabled') !== 'true';\n" +
  "      }, { timeout: 20000 });\n" +
  "    } catch (e) { /* best-effort; base class will still attempt the click */ }\n" +
  "  }\n  getLoginOptions(credentials) {";

try {
  if (!fs.existsSync(FILE)) process.exit(0);
  let src = fs.readFileSync(FILE, 'utf8');
  if (src.includes(MARKER)) { console.log('[cal-login-fix] already applied'); process.exit(0); }
  if (!src.includes(ANCHOR)) { console.warn('[cal-login-fix] anchor not found (lib version changed?) — skipped'); process.exit(0); }
  fs.writeFileSync(FILE, src.replace(ANCHOR, INJECTED));
  console.log('[cal-login-fix] applied');
} catch (e) {
  console.warn('[cal-login-fix] error:', e.message);
}
