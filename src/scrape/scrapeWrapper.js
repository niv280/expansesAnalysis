import { CompanyTypes, createScraper } from 'israeli-bank-scrapers';
import { parse as objToCsv } from 'json2csv'
import fs from 'fs';


async function scrapeJob(credentials, options, outputDir) {
  const scraperName = credentials.companyId + '_' + credentials.username ;
  console.log(`Working on - ${scraperName}`) ;
  try {
    // Clone options to avoid modifying the shared object
    const jobOptions = { ...options };
    jobOptions.companyId = credentials.companyId;
    jobOptions.args = ['--no-sandbox', '--disable-setuid-sandbox'];
    
    // Use per-credential startDate if available
    if (credentials.startDate) {
      jobOptions.startDate = credentials.startDate;
      console.log(`${scraperName} - Using startDate: ${credentials.startDate.toISOString().split('T')[0]}`);
    }
    
    // Retry a timed-out login — Cal's Angular login can stay occasionally flaky even with
    // the slow-type + blur fix, and a TIMEOUT/GENERIC failure is a transient race, not a bad
    // password. Auth errors (INVALID_PASSWORD / ACCOUNT_BLOCKED / CHANGE_PASSWORD) are NEVER
    // retried, so a wrong credential can't lock the account.
    let scrapeResult;
    const maxAttempts = 3;
    for (let attempt = 1; attempt <= maxAttempts; attempt++) {
      const scraper = createScraper(jobOptions);
      scrapeResult = await scraper.scrape(credentials);
      if (scrapeResult.success) break;
      const retryable = scrapeResult.errorType === 'TIMEOUT' || scrapeResult.errorType === 'GENERIC';
      if (!retryable || attempt === maxAttempts) break;
      console.log(`${scraperName} - attempt ${attempt}/${maxAttempts} failed (${scrapeResult.errorType}); retrying login...`);
    }
    if (scrapeResult.success) {
      scrapeResult.accounts.forEach((account) => {
        let data = account.txns
        
        // Remove installment field from every transactions
        //data.forEach((obj) => {
        //  for (const key in obj) {
        //    if (obj[key] == "") {
        //      obj[key] = "None"
        //    }
        //  }
        //  obj["installments"] = undefined ;
        //}); 

        const fields = ["identifier","date","chargedAmount","originalCurrency","type","category","description","status","memo"]
        const suffix = scraperName + '_' + account.accountNumber
        const filename = outputDir + '/transactions_' + suffix + '.csv'

        // Audit comment written on every scrape. It is a CSV "# ..." line, which the
        // Python loaders skip (they read with comment='#'), so it never touches the
        // data — it just records, per scrape: when it ran, the requested window, the
        // actual date range returned, and found / new / duplicate counts.
        const scrapeComment = (found, added, rows) => {
          const now = new Date();
          const p = n => String(n).padStart(2, '0');
          const ts = `${now.getFullYear()}-${p(now.getMonth() + 1)}-${p(now.getDate())} ${p(now.getHours())}:${p(now.getMinutes())}`;
          const today = now.toISOString().slice(0, 10);
          const reqStart = credentials.startDate ? new Date(credentials.startDate).toISOString().slice(0, 10) : 'n/a';
          const ds = rows.map(t => t.date).filter(Boolean).map(d => new Date(d)).filter(d => !isNaN(d.getTime()));
          const range = ds.length
            ? `${new Date(Math.min(...ds)).toISOString().slice(0, 10)}..${new Date(Math.max(...ds)).toISOString().slice(0, 10)}`
            : 'none';
          return `# scrape ${ts} | requested ${reqStart}..${today} | data ${range} | ${found} found, ${added} new, ${found - added} duplicates`;
        };

        // Deduplication logic: check for existing transactions.
        //
        // The key is identifier + date + amount, never the identifier alone: a
        // standing order reuses one identifier for every instalment, so matching
        // on it would silently discard each new month's rent. Every part is
        // coerced to a string because the scraper yields numeric identifiers and
        // amounts while the CSV yields text -- comparing those directly is how
        // this filter came to never match anything at all.
        if (fs.existsSync(filename)) {
          const existingData = fs.readFileSync(filename, 'utf8');
          const existingKeys = new Set();

          // Parse existing rows honouring quoted fields (descriptions contain
          // commas and newlines); skip the header and any "# ..." audit lines.
          const rows = parseCsvRows(existingData);
          for (let i = 1; i < rows.length; i++) {
            const row = rows[i];
            if (!row.length || row[0].startsWith('#')) continue;
            existingKeys.add(txnKey(row[0], row[1], row[2]));
          }

          // Filter out transactions we already hold.
          const originalCount = data.length;
          const foundData = data;
          data = foundData.filter(
            txn => !existingKeys.has(txnKey(txn.identifier, txn.date, txn.chargedAmount)));
          const newCount = data.length;
          const comment = scrapeComment(originalCount, newCount, foundData);

          if (newCount > 0) {
            // Append: existing data, then the audit comment, then the new transactions.
            let csv = objToCsv(data, { fields });
            csv = csv.split('\n');
            csv.shift(); // remove header
            csv = "\n" + comment + "\n" + csv.join('\n');
            fs.appendFile(filename, csv, (err) => { if (err) { console.error(err); return;}});
            console.log(`${scraperName} - found ${originalCount} transactions for account number ${account.accountNumber} (${newCount} new, ${originalCount - newCount} duplicates skipped)`);
          } else {
            // Still record the scrape (0 new) for the audit trail.
            fs.appendFile(filename, "\n" + comment, (err) => { if (err) { console.error(err); return;}});
            console.log(`${scraperName} - found ${originalCount} transactions for account number ${account.accountNumber} (all duplicates, nothing added)`);
          }
        } else {
          // New file: header, the audit comment, then all transactions.
          let csv = objToCsv(data, { fields });
          const lines = csv.split('\n');
          lines.splice(1, 0, scrapeComment(data.length, data.length, data));
          fs.writeFile(filename, lines.join('\n'), (err) => { if (err) { console.error(err); return;}});
          console.log(`${scraperName} - found ${data.length} transactions for account number ${account.accountNumber} (new file created)`);
        }
      });
    } else {
      throw new Error(`${scrapeResult.errorType}: ${scrapeResult.errorMessage}`);
    }
  } catch(e) {
     console.error(`${scraperName} - scraping failed for the following reason: ${e.message}`);
  }
};

// Identity of a transaction for deduplication: identifier + date + amount.
// Normalised to strings/fixed decimals so a numeric field from the scraper and
// the same value read back out of the CSV produce the same key.
function txnKey(identifier, date, amount) {
  const iso = date instanceof Date ? date.toISOString() : String(date ?? '');
  const n = Number(amount);
  return [
    String(identifier ?? '').trim(),
    iso.trim().replace(/"/g, ''),
    Number.isFinite(n) ? n.toFixed(2) : String(amount ?? '').trim(),
  ].join('|');
}

// Split CSV text into rows of fields, honouring quoted fields that contain
// commas or newlines. Audit lines starting with "#" come back as a single field.
function parseCsvRows(text) {
  const rows = [];
  let row = [], field = '', inQuotes = false;
  for (let i = 0; i < text.length; i++) {
    const c = text[i];
    if (inQuotes) {
      if (c === '"') {
        if (text[i + 1] === '"') { field += '"'; i++; } else { inQuotes = false; }
      } else { field += c; }
    } else if (c === '"') { inQuotes = true; }
    else if (c === ',') { row.push(field); field = ''; }
    else if (c === '\n' || c === '\r') {
      if (c === '\r' && text[i + 1] === '\n') i++;
      row.push(field); field = '';
      if (row.length > 1 || row[0].trim() !== '') rows.push(row);
      row = [];
    } else { field += c; }
  }
  row.push(field);
  if (row.length > 1 || row[0].trim() !== '') rows.push(row);
  return rows;
}

export async function scrapeMaster(config, outputDir) {
    console.log("options:\n", config.options);
    
    // Convert global startDate if it exists (for backward compatibility)
    if ("startDate" in config.options) { 
      config.options.startDate = new Date(config.options.startDate);
    }
    
    // Convert per-credential startDate strings to Date objects
    for (const cred of config.credentials) {
      if ("startDate" in cred) {
        cred.startDate = new Date(cred.startDate);
      } else if ("startDate" in config.options) {
        // Fallback to global startDate if credential doesn't have one
        cred.startDate = config.options.startDate;
      } else {
        // Default: first day of current month
        let date = new Date(); 
        cred.startDate = new Date(date.getFullYear(), date.getMonth(), 1);
      }
    }

    // Scrape accounts ONE AT A TIME. scrapeJob is async and was previously called
    // without await, so every account's Chromium launched at once. The visaCal login
    // fix is timing-sensitive (slow-type each field, then wait for Angular to enable
    // the submit button); under the CPU contention of several parallel browsers — worse
    // when the fetch is triggered from the running dashboard — that race is lost and Cal
    // login hangs again. Serialising gives each scraper the headroom the fix needs.
    for (const cred of config.credentials) {
        await scrapeJob(cred, config.options, outputDir);
    }
}
