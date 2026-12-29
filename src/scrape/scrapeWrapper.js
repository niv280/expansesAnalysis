import { CompanyTypes, createScraper } from 'israeli-bank-scrapers';
import fs from 'fs';
import { mergeAccountFile } from './mergeTransactions.js';
import puppeteer from 'puppeteer';

// --- Cloudflare workaround, amex / isracard ONLY -------------------------------
// he.americanexpress.co.il (and Isracard, same backend) sit behind Cloudflare bot
// protection. The login PAGE loads fine, but every POST to
// /services/ProxyRequestHandler.ashx — the first one being ValidateIdData, before
// the password is ever sent — is answered with the "Sorry, you have been blocked"
// HTML page when the browser admits to being automated (navigator.webdriver ===
// true). The library (6.13.3) only renames "HeadlessChrome" in the user agent,
// which is not enough; a visible browser (showBrowser) is blocked just the same.
// Upstream: eshaham/israeli-bank-scrapers issue #1181, PRs #1186 / #1199 / #1159
// (all still open). Until one is released we launch the browser for these two
// providers ourselves, without Chrome's automation markers, and hand it to the
// library. Every other provider keeps the library's own, unmodified launch.
const CLOUDFLARE_GUARDED = new Set(['amex', 'isracard']);

export async function launchUnflaggedBrowser(options, args) {
  return puppeteer.launch({
    headless: !options.showBrowser,
    executablePath: options.executablePath,
    timeout: options.timeout,
    ignoreDefaultArgs: ['--enable-automation'],
    args: [...args, '--disable-blink-features=AutomationControlled'],
  });
}

export async function unflaggedPreparePage(page) {
  await page.evaluateOnNewDocument(() => {
    Object.defineProperty(navigator, 'webdriver', { get: () => false });
  });
  await page.setExtraHTTPHeaders({ 'accept-language': 'he-IL,he;q=0.9,en-US;q=0.8,en;q=0.7' });
}

// The library's fetchPostWithinPage puts the whole request body into its parse-error
// message — for a login call that is the ID number, the card digits and the password.
// Never let that reach the console / fetch log.
function redactRequestData(message) {
  return String(message).replace(/, data: \{.*?\}, extraHeaders: /s, ', data: [redacted], extraHeaders: ');
}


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
      let ownBrowser = null;
      const attemptOptions = { ...jobOptions };
      if (CLOUDFLARE_GUARDED.has(credentials.companyId)) {
        ownBrowser = await launchUnflaggedBrowser(options, jobOptions.args);
        attemptOptions.browser = ownBrowser;   // the library closes it when the scrape ends
        attemptOptions.preparePage = unflaggedPreparePage;
        // Cloudflare occasionally answers the first page load with a 403 check page.
        attemptOptions.navigationRetryCount = 2;
      }
      try {
        const scraper = createScraper(attemptOptions);
        scrapeResult = await scraper.scrape(credentials);
      } finally {
        // Safety net: if the library threw before its own cleanup, don't leak a Chrome.
        if (ownBrowser && ownBrowser.connected) await ownBrowser.close().catch(() => {});
      }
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
      throw new Error(`${scrapeResult.errorType}: ${redactRequestData(scrapeResult.errorMessage)}`);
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
