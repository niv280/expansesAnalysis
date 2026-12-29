import { CompanyTypes, createScraper } from 'israeli-bank-scrapers';
import fs from 'fs';
import { mergeAccountFile } from './mergeTransactions.js';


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
        const suffix = scraperName + '_' + account.accountNumber
        const filename = outputDir + '/transactions_' + suffix + '.csv'

        // All the bookkeeping (duplicates, pending rows, the "# scrape ..." audit
        // line) lives in mergeTransactions.js, which works on text only.
        const exists = fs.existsSync(filename);
        const merged = mergeAccountFile(
          exists ? fs.readFileSync(filename, 'utf8') : null,
          account.txns,
          { startDate: credentials.startDate });

        // Write the whole file to a sibling and rename it into place, so a crash
        // half-way never leaves a truncated CSV behind.
        const tmp = filename + '.tmp';
        fs.writeFileSync(tmp, merged.text, exists ? { mode: fs.statSync(filename).mode } : {});
        fs.renameSync(tmp, filename);

        // dashboard/scraper.py parses these lines for the Fetch summary pop-up;
        // keep the wording in step with its regexes.
        const cleared = merged.pendingCleared ? `, ${merged.pendingCleared} pending cleared` : '';
        let outcome;
        if (merged.created) outcome = 'new file created';
        else if (merged.added > 0) outcome = `${merged.added} new, ${merged.duplicates} duplicates skipped${cleared}`;
        else outcome = `all duplicates, nothing added${cleared}`;
        console.log(`${scraperName} - found ${merged.found} transactions for account number ${account.accountNumber} (${outcome})`);
      });
    } else {
      throw new Error(`${scrapeResult.errorType}: ${scrapeResult.errorMessage}`);
    }
  } catch(e) {
     console.error(`${scraperName} - scraping failed for the following reason: ${e.message}`);
  }
};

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
