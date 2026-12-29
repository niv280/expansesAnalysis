// Merging one account's freshly scraped transactions into its CSV file.
//
// Pure text-in / text-out: nothing here touches the network, a browser or the
// disk, so the whole merge can be tested offline (see tools/check_merge.mjs).
//
// What the merge guarantees:
//
// * A completed transaction is stored once, however often it is fetched. It is
//   matched on identifier + date + amount first and, failing that, on date +
//   amount alone, because some providers hand out a new identifier for the same
//   transaction on every scrape (Cal does). Matching is one-to-one, so two real
//   purchases that share a timestamp and an amount are both kept.
// * Pending transactions are temporary. A pending row tells us what the provider
//   listed as "not final yet" at the last fetch; on the next fetch the stored
//   pending rows inside the fetched window are replaced by the provider's
//   current list. A row that has settled in the meantime therefore disappears,
//   and its completed version (often with another date, identifier or amount)
//   comes in through the normal path instead of being counted next to it.
// * Rows and audit lines that are not removed stay byte-for-byte as they were.
import { parse as objToCsv } from 'json2csv';

export const FIELDS = ['identifier', 'date', 'chargedAmount', 'originalCurrency', 'type', 'category', 'description', 'status', 'memo'];

const DAY_MS = 24 * 60 * 60 * 1000;
// A pending row may be re-listed with another timestamp (Leumi stamps pending
// rows with the time of the scrape). Same amount + description this close
// together is treated as the same pending transaction.
const SAME_PENDING_DAYS = 7;

function normDate(date) {
  const raw = date instanceof Date ? date.toISOString() : String(date ?? '').trim().replace(/"/g, '');
  const ms = Date.parse(raw);
  return Number.isNaN(ms) ? raw : new Date(ms).toISOString();
}

function normAmount(amount) {
  const n = Number(amount);
  // "+ 0" turns -0 into 0: Cal reports a zero charge as -0, the CSV stores "0".
  return Number.isFinite(n) && String(amount ?? '').trim() !== '' ? (n + 0).toFixed(2) : String(amount ?? '').trim();
}

function normText(text) {
  return String(text ?? '').replace(/[\s"'.,\-]+/g, '').toLowerCase();
}

// Identity of a transaction: identifier + date + amount, never the identifier
// alone (a standing order reuses one identifier for every instalment). Every
// part is normalised so a value from the scraper and the same value read back
// out of the CSV produce the same key.
export function txnKey(identifier, date, amount) {
  return [String(identifier ?? '').trim(), normDate(date), normAmount(amount)].join('|');
}

// Fallback identity for providers whose identifiers are not stable.
export function looseKey(date, amount) {
  return [normDate(date), normAmount(amount)].join('|');
}

// Split one CSV record into its fields, honouring quoted fields.
export function parseCsvLine(line) {
  const text = line.endsWith('\r') ? line.slice(0, -1) : line;
  const fields = [];
  let field = '', inQuotes = false;
  for (let i = 0; i < text.length; i++) {
    const c = text[i];
    if (inQuotes) {
      if (c === '"') {
        if (text[i + 1] === '"') { field += '"'; i++; } else { inQuotes = false; }
      } else { field += c; }
    } else if (c === '"') { inQuotes = true; }
    else if (c === ',') { fields.push(field); field = ''; }
    else { field += c; }
  }
  fields.push(field);
  return fields;
}

// Split CSV text into records without changing a byte: a newline inside a
// quoted field does not end the record, and records.join('\n') gives the
// original text back.
export function splitCsvRecords(text) {
  const records = [];
  let start = 0, inQuotes = false;
  for (let i = 0; i < text.length; i++) {
    const c = text[i];
    if (c === '"') inQuotes = !inQuotes;
    else if (c === '\n' && !inQuotes) { records.push(text.slice(start, i)); start = i + 1; }
  }
  records.push(text.slice(start));
  return records;
}

function isPending(status) {
  return String(status ?? '').trim().toLowerCase() === 'pending';
}

function dateMs(date) {
  const ms = Date.parse(date instanceof Date ? date.toISOString() : String(date ?? '').trim());
  return Number.isNaN(ms) ? null : ms;
}

// One audit line per scrape. It is a "# ..." line, which the Python loaders skip
// (they read with comment='#'): when the scrape ran, the requested window, the
// date range returned, and the found / new / duplicate counts.
function scrapeComment({ found, added, cleared, rows, startDate, now }) {
  const p = n => String(n).padStart(2, '0');
  const ts = `${now.getFullYear()}-${p(now.getMonth() + 1)}-${p(now.getDate())} ${p(now.getHours())}:${p(now.getMinutes())}`;
  const today = now.toISOString().slice(0, 10);
  const reqStart = startDate ? new Date(startDate).toISOString().slice(0, 10) : 'n/a';
  const ds = rows.map(t => dateMs(t.date)).filter(ms => ms !== null);
  const range = ds.length
    ? `${new Date(Math.min(...ds)).toISOString().slice(0, 10)}..${new Date(Math.max(...ds)).toISOString().slice(0, 10)}`
    : 'none';
  const tail = cleared ? ` | ${cleared} pending cleared` : '';
  return `# scrape ${ts} | requested ${reqStart}..${today} | data ${range} | ${found} found, ${added} new, ${found - added} duplicates${tail}`;
}

function toCsvRows(txns) {
  return objToCsv(txns, { fields: FIELDS, header: false, eol: '\n' });
}

// Pair every fetched transaction with at most one stored row that has the same
// key (and passes `ok`, when given). Returns the fetched transactions left over.
function matchOneToOne(fetched, stored, fetchedKey, storedKey, ok) {
  const index = new Map();
  for (const row of stored) {
    if (row.matched) continue;
    const key = storedKey(row);
    if (!index.has(key)) index.set(key, []);
    index.get(key).push(row);
  }
  const rest = [];
  for (const txn of fetched) {
    const candidates = index.get(fetchedKey(txn)) || [];
    const hit = candidates.find(row => !row.matched && (!ok || ok(txn, row)));
    if (hit) hit.matched = true; else rest.push(txn);
  }
  return rest;
}

// Merge `txns` (as returned by israeli-bank-scrapers for one account) into
// `existingText`, the current content of that account's CSV (null when the file
// does not exist yet). `startDate` is the first day that was requested from the
// provider.
//
// Returns the new file content plus the counts for the log line:
//   found          transactions the provider returned
//   added          rows written by this merge
//   duplicates     fetched transactions already on file
//   pendingCleared stored pending rows that the provider no longer lists
//   created        true when the file did not exist
export function mergeAccountFile(existingText, txns, { startDate = null, now = new Date() } = {}) {
  const found = txns.length;
  const header = FIELDS.map(f => `"${f}"`).join(',');

  if (existingText == null || existingText.trim() === '') {
    const comment = scrapeComment({ found, added: found, cleared: 0, rows: txns, startDate, now });
    const text = header + '\n' + comment + (found ? '\n' + toCsvRows(txns) : '');
    return { text, found, added: found, duplicates: 0, pendingCleared: 0, created: existingText == null };
  }

  // --- what is on file -------------------------------------------------------
  const records = splitCsvRecords(existingText).map(raw => ({ raw }));
  let col = { identifier: 0, date: 1, chargedAmount: 2, description: 6, status: 7 };
  let headerSeen = false;
  const stored = [];
  for (const record of records) {
    if (record.raw.trim() === '' || record.raw.startsWith('#')) continue;
    const fields = parseCsvLine(record.raw);
    if (!headerSeen) {
      headerSeen = true;
      const names = fields.map(f => f.trim());
      const at = (name, fallback) => (names.indexOf(name) >= 0 ? names.indexOf(name) : fallback);
      if (names.includes('date')) {
        col = {
          identifier: at('identifier', at('identified', 0)), date: at('date', 1),
          chargedAmount: at('chargedAmount', 2), description: at('description', 6), status: at('status', 7),
        };
        continue;
      }
      // No header line: fall through and treat the record as data.
    }
    Object.assign(record, {
      isRow: true,
      identifier: fields[col.identifier], date: fields[col.date], amount: fields[col.chargedAmount],
      description: fields[col.description], pending: isPending(fields[col.status]), matched: false,
    });
    stored.push(record);
  }
  const storedDone = stored.filter(row => !row.pending);
  const storedPending = stored.filter(row => row.pending);

  // --- pair the fetched transactions with what is on file ---------------------
  const exactOfTxn = t => txnKey(t.identifier, t.date, t.chargedAmount);
  const exactOfRow = r => txnKey(r.identifier, r.date, r.amount);
  const looseOfTxn = t => looseKey(t.date, t.chargedAmount);
  const looseOfRow = r => looseKey(r.date, r.amount);

  let newDone = txns.filter(t => !isPending(t.status));
  newDone = matchOneToOne(newDone, storedDone, exactOfTxn, exactOfRow);
  newDone = matchOneToOne(newDone, storedDone, looseOfTxn, looseOfRow);

  // A fetched pending transaction that is already stored as pending keeps its
  // stored row (so an unchanged pending list adds nothing).
  let newPending = txns.filter(t => isPending(t.status));
  newPending = matchOneToOne(newPending, storedPending, exactOfTxn, exactOfRow);
  newPending = matchOneToOne(newPending, storedPending, looseOfTxn, looseOfRow);
  newPending = matchOneToOne(
    newPending, storedPending,
    t => normAmount(t.chargedAmount) + '|' + normText(t.description),
    r => normAmount(r.amount) + '|' + normText(r.description),
    (t, r) => {
      const a = dateMs(t.date), b = dateMs(r.date);
      return a !== null && b !== null && Math.abs(a - b) <= SAME_PENDING_DAYS * DAY_MS;
    },
  );

  // --- stored pending rows the provider no longer lists -----------------------
  // Only inside the fetched window (one day of slack for time zones): what lies
  // before it was not asked about, so nothing is known about it.
  const startMs = startDate ? dateMs(startDate) : null;
  let pendingCleared = 0;
  if (startMs !== null) {
    for (const row of storedPending) {
      const ms = dateMs(row.date);
      if (!row.matched && ms !== null && ms >= startMs - DAY_MS) { row.removed = true; pendingCleared++; }
    }
  }

  // --- new file content --------------------------------------------------------
  const fresh = new Set([...newDone, ...newPending]);
  const toAdd = txns.filter(t => fresh.has(t));          // keep the provider's order
  const added = toAdd.length;
  const comment = scrapeComment({ found, added, cleared: pendingCleared, rows: txns, startDate, now });
  const kept = records.filter(record => !record.removed).map(record => record.raw).join('\n').replace(/[\r\n]+$/, '');
  const text = kept + '\n' + comment + (added ? '\n' + toCsvRows(toAdd) : '');
  return { text, found, added, duplicates: found - added, pendingCleared, created: false };
}
