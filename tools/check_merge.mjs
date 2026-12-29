// Offline checks for src/scrape/mergeTransactions.js (synthetic data only; no
// network, no browser, no files).  Run:  node tools/check_merge.mjs
import test from 'node:test';
import assert from 'node:assert/strict';
import { mergeAccountFile, splitCsvRecords, parseCsvLine, txnKey, FIELDS } from '../src/scrape/mergeTransactions.js';

const NOW = new Date('2030-03-20T10:00:00Z');
const START = new Date('2030-03-01T00:00:00Z');
const opts = { startDate: START, now: NOW };

const txn = (identifier, date, chargedAmount, description, status = 'completed', memo = '') => ({
  identifier, date, chargedAmount, originalCurrency: 'ILS', type: 'normal', category: 'misc', description, status, memo,
});

// Data rows of a CSV text as objects (audit lines and the header skipped).
function rows(text) {
  return splitCsvRecords(text)
    .filter(r => r.trim() !== '' && !r.startsWith('#'))
    .slice(1)
    .map(r => Object.fromEntries(parseCsvLine(r).map((v, i) => [FIELDS[i], v])));
}
const build = txns => mergeAccountFile(null, txns, { startDate: START, now: new Date('2030-03-10T10:00:00Z') }).text;

test('a new file gets a header, an audit line and every row', () => {
  const m = mergeAccountFile(null, [txn(1, '2030-03-02T10:00:00.000Z', -10, 'Shop')], opts);
  assert.equal(m.created, true);
  assert.equal(m.added, 1);
  const lines = m.text.split('\n');
  assert.equal(lines[0], FIELDS.map(f => `"${f}"`).join(','));
  assert.match(lines[1], /^# scrape 2030-03-20 \d\d:\d\d \| requested 2030-03-01\.\.2030-03-20 \| data 2030-03-02\.\.2030-03-02 \| 1 found, 1 new, 0 duplicates$/);
  assert.equal(rows(m.text).length, 1);
});

test('nothing fetched: the existing text is kept byte for byte, one audit line added', () => {
  const before = 'identifier,date,chargedAmount,originalCurrency,type,category,description,status,memo\n'
    + '# an older audit line\n'
    + '7,2030-02-01T10:00:00.000Z,-5,ILS,normal,,"Quoted, with comma\nand a line break",completed,"say ""hi"""\r\n'
    + ',2030-02-03T10:00:00.000Z,-6.5,ILS,normal,,Plain,completed,';
  const m = mergeAccountFile(before, [], opts);
  assert.ok(m.text.startsWith(before + '\n# scrape '));
  assert.equal(m.text.slice(before.length + 1).includes('\n'), false);
  assert.deepEqual([m.found, m.added, m.duplicates, m.pendingCleared], [0, 0, 0, 0]);
});

test('re-fetching the same transactions adds nothing (also on a second run)', () => {
  const txns = [txn(1, '2030-03-02T10:00:00.000Z', -10, 'Shop'), txn(2, '2030-03-03T11:00:00.000Z', -20.5, 'Cafe, "Corner"')];
  const first = mergeAccountFile(build(txns), txns, opts);
  assert.deepEqual([first.found, first.added, first.duplicates], [2, 0, 2]);
  const second = mergeAccountFile(first.text, txns, opts);
  assert.equal(second.added, 0);
  assert.equal(rows(second.text).length, 2);
});

test('a re-issued identifier does not create a duplicate', () => {
  const disk = build([txn(111, '2030-03-02T10:00:00.000Z', -10, 'Shop')]);
  const m = mergeAccountFile(disk, [txn(999, '2030-03-02T10:00:00.000Z', -10, 'Shop')], opts);
  assert.equal(m.added, 0);
  assert.equal(rows(m.text).length, 1);
});

test('matching is one to one: equal date and amount twice means two transactions', () => {
  const same = id => txn(id, '2030-03-02T21:00:00.000Z', -3250, 'Kindergarten');
  const disk = build([same(1), same(2)]);
  assert.equal(mergeAccountFile(disk, [same(8), same(9)], opts).added, 0);
  const m = mergeAccountFile(disk, [same(7), same(8), same(9)], opts);
  assert.equal(m.added, 1);
  assert.equal(rows(m.text).length, 3);
  // an exact match is not "used up" by a row that only matches loosely
  const m2 = mergeAccountFile(build([same(2)]), [same(1), same(2)], opts);
  assert.equal(m2.added, 1);
  assert.deepEqual(rows(m2.text).map(r => r.identifier).sort(), ['1', '2']);
});

test('a settled transaction replaces its pending row (other date, identifier and amount)', () => {
  const disk = build([
    txn(1, '2030-03-02T10:00:00.000Z', -10, 'Shop'),
    txn(undefined, '2030-03-05T13:55:14.000Z', -215, 'MOBILE CO', 'pending', 'amount not final'),
  ]);
  const m = mergeAccountFile(disk, [
    txn(1, '2030-03-02T10:00:00.000Z', -10, 'Shop'),
    txn(5551, '2030-03-09T11:58:10.000Z', -214.9, 'MOBILE CO'),
  ], opts);
  assert.deepEqual([m.found, m.added, m.duplicates, m.pendingCleared], [2, 1, 1, 1]);
  const after = rows(m.text);
  assert.equal(after.length, 2);
  assert.equal(after.filter(r => r.status === 'pending').length, 0);
  assert.equal(after.filter(r => r.description === 'MOBILE CO').length, 1);
  assert.match(m.text, /1 duplicates \| 1 pending cleared$/m);
});

test('a transaction that is still pending keeps its stored row', () => {
  const pending = txn(undefined, '2030-03-18T09:00:00.000Z', -40, 'Bakery', 'pending');
  const disk = build([pending]);
  const m = mergeAccountFile(disk, [pending], opts);
  assert.deepEqual([m.added, m.duplicates, m.pendingCleared], [0, 1, 0]);
  assert.equal(rows(m.text).length, 1);
});

test('a pending row re-stamped with the scrape time is stored once', () => {
  // Leumi: the same identifier and a fresh timestamp on every scrape.
  let text = build([txn(105, '2030-03-18T06:17:59.000Z', -723.64, 'Card bill', 'pending')]);
  for (const stamp of ['2030-03-18T06:21:26.000Z', '2030-03-18T10:31:14.000Z', '2030-03-19T07:00:00.000Z']) {
    const m = mergeAccountFile(text, [txn(105, stamp, -723.64, 'Card bill', 'pending')], opts);
    assert.equal(m.added, 0);
    text = m.text;
  }
  assert.equal(rows(text).length, 1);
  // ...and once it has settled, the pending row goes and the final one comes in.
  const settled = mergeAccountFile(text, [txn(105, '2030-03-17T22:00:00.000Z', -723.64, 'Card bill')], opts);
  assert.deepEqual([settled.added, settled.pendingCleared], [1, 1]);
  assert.deepEqual(rows(settled.text).map(r => r.status), ['completed']);
});

test('pending rows older than the fetched window are left alone', () => {
  const disk = build([
    txn(undefined, '2030-01-10T09:00:00.000Z', -99, 'Long ago', 'pending'),
    txn(undefined, '2030-03-10T09:00:00.000Z', -40, 'Recent', 'pending'),
  ]);
  const m = mergeAccountFile(disk, [], opts);
  assert.equal(m.pendingCleared, 1);
  assert.deepEqual(rows(m.text).map(r => r.description), ['Long ago']);
});

test('a new pending row next to an identical completed one is still added', () => {
  const disk = build([txn(1, '2030-03-10T21:00:00.000Z', 276, 'Allowance')]);
  const m = mergeAccountFile(disk, [
    txn(1, '2030-03-10T21:00:00.000Z', 276, 'Allowance'),
    txn(undefined, '2030-03-10T21:00:00.000Z', 276, 'Allowance', 'pending'),
  ], opts);
  assert.equal(m.added, 1);
  assert.deepEqual(rows(m.text).map(r => r.status), ['completed', 'pending']);
});

test('a zero charge reported as -0 matches the stored 0', () => {
  const disk = build([txn(undefined, '2030-03-04T09:00:00.000Z', 0, 'Refunded', 'completed')]);
  assert.equal(mergeAccountFile(disk, [txn(undefined, '2030-03-04T09:00:00.000Z', -0, 'Refunded')], opts).added, 0);
  assert.equal(txnKey('', '2030-03-04T09:00:00.000Z', -0), txnKey(undefined, '"2030-03-04T09:00:00.000Z"', '0'));
});

test('rows written by the merge parse back to the same values', () => {
  const tricky = txn(42, '2030-03-06T08:00:00.000Z', -12.34, 'He said "hi", twice\nnext line', 'completed', 'memo, with comma');
  const after = rows(mergeAccountFile(build([txn(1, '2030-03-02T10:00:00.000Z', -10, 'Shop')]), [tricky], opts).text);
  assert.equal(after.length, 2);
  assert.equal(after[1].description, tricky.description);
  assert.equal(after[1].memo, tricky.memo);
  assert.equal(after[1].chargedAmount, '-12.34');
});
