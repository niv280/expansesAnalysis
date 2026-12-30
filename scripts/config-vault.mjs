#!/usr/bin/env node
// Encrypted store for the bank-login config, so the file can live in a synced
// folder (OneDrive) without exposing passwords to whoever can read that folder.
//
//   node scripts/config-vault.mjs init                 create the key file if missing
//   node scripts/config-vault.mjs encrypt <json> <vault>
//   node scripts/config-vault.mjs decrypt <vault>      plain JSON to stdout (for programs, not for people)
//   node scripts/config-vault.mjs edit <vault>         open in $EDITOR, re-encrypt on save
//   node scripts/config-vault.mjs keys <vault>         list provider entries without any secret value
//
// Key: 32 random bytes, base64, in $FINANCE_VAULT_KEY_FILE (default
// ~/.config/finance-dashboard/vault.key) or directly in $FINANCE_VAULT_KEY.
// AES-256-GCM: a wrong key or a modified file fails loudly instead of decrypting to garbage.
import crypto from 'node:crypto';
import fs from 'node:fs';
import os from 'node:os';
import path from 'node:path';
import { spawnSync } from 'node:child_process';

const KEY_FILE = process.env.FINANCE_VAULT_KEY_FILE || path.join(os.homedir(), '.config', 'finance-dashboard', 'vault.key');

function fail(message) { console.error(`config-vault: ${message}`); process.exit(1); }

function loadKey() {
  const raw = process.env.FINANCE_VAULT_KEY || (fs.existsSync(KEY_FILE) ? fs.readFileSync(KEY_FILE, 'utf8') : '');
  const key = Buffer.from(raw.trim(), 'base64');
  if (key.length !== 32) fail(`no usable key (expected 32 bytes, base64) in FINANCE_VAULT_KEY or ${KEY_FILE}; run "init" first`);
  return key;
}

function init() {
  if (fs.existsSync(KEY_FILE)) { console.log(`key already exists: ${KEY_FILE}`); return; }
  fs.mkdirSync(path.dirname(KEY_FILE), { recursive: true, mode: 0o700 });
  fs.writeFileSync(KEY_FILE, crypto.randomBytes(32).toString('base64') + '\n', { mode: 0o600 });
  console.log(`key created: ${KEY_FILE}`);
}

export function encryptText(plain, key) {
  const iv = crypto.randomBytes(12);
  const cipher = crypto.createCipheriv('aes-256-gcm', key, iv);
  const data = Buffer.concat([cipher.update(plain, 'utf8'), cipher.final()]);
  return JSON.stringify({ v: 1, alg: 'aes-256-gcm', iv: iv.toString('base64'), tag: cipher.getAuthTag().toString('base64'), data: data.toString('base64') }) + '\n';
}

export function decryptText(vaultText, key) {
  let box;
  try { box = JSON.parse(vaultText); } catch { fail('the vault file is not valid'); }
  if (box.v !== 1 || box.alg !== 'aes-256-gcm') fail('unsupported vault format');
  const decipher = crypto.createDecipheriv('aes-256-gcm', key, Buffer.from(box.iv, 'base64'));
  decipher.setAuthTag(Buffer.from(box.tag, 'base64'));
  try { return Buffer.concat([decipher.update(Buffer.from(box.data, 'base64')), decipher.final()]).toString('utf8'); }
  catch { fail('cannot decrypt: wrong key, or the vault file was modified'); }
}

function writeAtomic(file, text) {
  const tmp = `${file}.tmp`;
  fs.writeFileSync(tmp, text, { mode: 0o600 });
  fs.renameSync(tmp, file);
}

function encrypt(src, vault) {
  const plain = fs.readFileSync(src, 'utf8');
  try { JSON.parse(plain); } catch { fail(`${src} is not valid JSON; nothing written`); }
  writeAtomic(vault, encryptText(plain, loadKey()));
  if (decryptText(fs.readFileSync(vault, 'utf8'), loadKey()) !== plain) fail('verification after writing failed');
  console.log(`encrypted to ${vault}`);
}

function edit(vault) {
  const key = loadKey();
  const dir = fs.mkdtempSync(path.join(fs.existsSync('/dev/shm') ? '/dev/shm' : os.tmpdir(), 'finance-config-'));
  const tmp = path.join(dir, 'config.json');
  try {
    const before = decryptText(fs.readFileSync(vault, 'utf8'), key);
    fs.writeFileSync(tmp, before, { mode: 0o600 });
    for (;;) {
      const run = spawnSync(process.env.EDITOR || 'nano', [tmp], { stdio: 'inherit' });
      if (run.status !== 0) fail('the editor did not exit cleanly; the vault is unchanged');
      const after = fs.readFileSync(tmp, 'utf8');
      if (after === before) { console.log('no changes'); return; }
      try { JSON.parse(after); } catch (e) {
        console.error(`not valid JSON (${e.message}). Press Enter to edit again, Ctrl+C to discard.`);
        spawnSync('bash', ['-c', 'read -r _'], { stdio: 'inherit' });
        continue;
      }
      writeAtomic(vault, encryptText(after, key));
      console.log('saved (encrypted)');
      return;
    }
  } finally { fs.rmSync(dir, { recursive: true, force: true }); }
}

function keys(vault) {
  const cfg = JSON.parse(decryptText(fs.readFileSync(vault, 'utf8'), loadKey()));
  for (const cred of cfg.credentials || []) console.log(`${cred.companyId || '?'}  fields: ${Object.keys(cred).sort().join(', ')}`);
  console.log(`other top-level keys: ${Object.keys(cfg).filter(k => k !== 'credentials').join(', ') || '-'}`);
}

if (import.meta.url === `file://${process.argv[1]}`) {
  const [cmd, a, b] = process.argv.slice(2);
  if (cmd === 'init') init();
  else if (cmd === 'encrypt' && a && b) encrypt(a, b);
  else if (cmd === 'decrypt' && a) process.stdout.write(decryptText(fs.readFileSync(a, 'utf8'), loadKey()));
  else if (cmd === 'edit' && a) edit(a);
  else if (cmd === 'keys' && a) keys(a);
  else fail('usage: init | encrypt <json> <vault> | decrypt <vault> | edit <vault> | keys <vault>');
}
