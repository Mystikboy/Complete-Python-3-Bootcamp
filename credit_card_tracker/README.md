# Card & Budget Tracker

A household expense tracker built around how Singapore credit cards actually
earn rewards. For each purchase it tells you which card to use. It tracks every
card's spend window, bonus caps and minimum spend. It reminds you to ask for
annual-fee waivers in time and keeps the household budget on track. You and your
spouse share one data folder in OneDrive, or skip the computer entirely and use
the [phone-only version](#phone-only-version-no-computer-needed).

> **Assumptions:** Singapore dollars, Singapore public holidays and Singapore
> card terms (Citi, DBS, UOB, HSBC, OCBC, Maybank). The currency label is
> hard-coded as `S$`. Holidays and every card rule can be changed: see
> [Settings](#settings-reference) and [Card terms](#keeping-card-terms-current).

---

## Phone-only version (no computer needed)

`phone/` is the same tracker as a single web page that Claude hosts. It's
published to your Claude account as **Card Tracker**: find it in your
Claude artifacts list. Open it on your phone and add it to your home screen.
Nothing to install, no OneDrive, no GitHub.

- **Same answers as the desktop app.** `phone/engine.js` is a line-by-line port
  of `tracker/`. `tests/test_phone_parity.py` runs both engines on the same
  ten-card household on four different dates. The cards cover every rule type:
  spend and cashback caps, minimum spend, chosen categories, and
  transaction-date windows with grace days. The data also includes refunds,
  foreign spend and public holidays. The test checks that every reward,
  window, warning, alert, review verdict and calendar entry matches exactly.
- **Shared with your spouse.** On claude.ai open the page, tap **Share**, add
  your spouse's email with **Contributor** access. You both see and edit the
  same cards and spending, live. Each of you picks "which one am I" (private to
  you), so new spending is marked as yours.
- **Ask Claude** on the *Which card?* screen suggests the MCC for a merchant the
  built-in list doesn't know. Claude can't browse from the page, so treat it as
  a best guess and confirm on your statement. "Remember for this merchant"
  saves the answer for both of you.
- **Backups.** *Setup → Save a backup* writes a `.json` file in the same format as
  the desktop app's export, so you can move data either way. *Restore or import*
  reads a desktop backup too. Fees and Setup can also save a calendar (`.ics`)
  with annual-fee, payment and welcome-offer reminders.
- **Card terms.** The page uses the catalog in `tracker/data/cards.yaml`. To
  refresh terms, ask Claude in a chat to check the latest T&Cs and update the
  Card Tracker page. Claude can save corrected rules into the page's own data.
  *Card terms → Edit rules* does the same by hand.
- **Not in the phone version:** bank CSV import, the daily email digest, the
  T&C page-change monitor and the app password (Claude's sharing controls
  who can open it).

When you change anything in `tracker/data/`, rebuild the page's data file and
republish:

```bash
python scripts/build_phone_data.py          # writes phone/data.js
python -m pytest tests/test_phone_parity.py # needs Node.js; JS == Python
node tests/phone_e2e.js backup.json shots/  # phone-sized browser test (needs Playwright)
```

---

## What it does

| # | You asked for | Where it lives |
|---|---|---|
| 1 | Track expenses | **Transactions**: add by hand, edit in a grid, or import your bank's CSV. Each entry records who spent it, the card, the MCC, the channel and whether it has posted. |
| 2 | Check min/max spend thresholds | **Cards & limits** and **Dashboard** show every bonus cap and minimum spend for the current window: used, pending and remaining. You can also set your own minimum/maximum per card (e.g. "keep UOB Lady's under S$1,000"). |
| 3 | Track each card by its own spend window | Each card is tracked by its own window: calendar month, statement month, quarter or card year. Spend is placed by **posting date** or **transaction date**, depending on what that bank's T&Cs say. |
| 4 | Enter a purchase, find the MCC, see which cards work | **Which card?** looks up the likely MCC from the merchant name. It then checks every card's rules, exclusions, caps, minimums and the likely posting date, and ranks the cards by what each one earns. It warns you when a card is excluded, a cap is full, a minimum is unmet, or the purchase may post in the next window. |
| 5 | Annual fee alerts for waivers | **Fees & payments**: a countdown to each annual fee with the bank's waiver tip. Log each outcome; the next date moves forward a year. Alerts start 30 days ahead (adjustable). There is also a calendar (.ics) export with reminders. |
| 6 | Overall budget | **Budget**: a monthly budget with category budgets and per-month overrides. Shows month-end projection, safe daily spend, spend by person and by card, and a 12-month history. |
| 7 | Share with your spouse via OneDrive | All data lives in a shared OneDrive folder. Both computers read and write it, and edits made at the same time are merged record by record. See [Sharing with your spouse](#sharing-with-your-spouse-onedrive). |
| 8 | Accurate posting dates | Posting dates count business days and skip weekends and SG public holidays. Each bank has its own typical and late posting delay. Once you've logged a few posted transactions, your own history replaces those bank averages. Purchases that may slip into the next window are flagged, with the last safe day to buy. |
| 9 | Keep up with the latest T&Cs | Three ways: a monthly research task updates `tracker/data/cards.yaml` and logs every change in `TERMS_CHANGELOG.md`; **Card terms** has a "has the T&C page changed?" check; and alerts flag terms that haven't been verified in 90 days. |
| 10 | Recommend which cards to keep or drop | **Card review** works out each card's *incremental value*: what you'd lose if its purchases went to your next-best card. It weighs that against the fee and your waiver history to give KEEP / KEEP IF WAIVED / DROP. It also suggests catalog cards that would earn more on your actual spending. The verdict also appears in each annual-fee alert, and there is a reminder at the start of each quarter. |
| 11 | Extras | Payment-due reminders, welcome-offer tracking, credit-limit warnings, foreign-currency fee estimates, learned merchant→MCC mappings shared by the household, optional AI merchant lookup, a daily email digest, backup/restore, and an optional app password. |

---

## Quick start

You need **Python 3.10 or newer** ([python.org](https://www.python.org/downloads/); on
Windows tick *Add python.exe to PATH*).

**Windows:** double-click `run_tracker.bat`.
**macOS / Linux:** run `./run_tracker.sh`.

The first run creates a `.venv` folder and installs the packages. After that the
app opens in your browser. If it doesn't, go to <http://localhost:8501>.

To do the same thing by hand:

```bash
cd credit_card_tracker
python -m venv .venv
# Windows: .venv\Scripts\activate     macOS/Linux: source .venv/bin/activate
pip install -r requirements.txt
streamlit run app.py
```

### Try it with demo data first

```bash
python scripts/seed_demo.py demo_data          # 5 cards, ~6 months of spending
TRACKER_DATA_DIR=demo_data streamlit run app.py   # Windows: set TRACKER_DATA_DIR=demo_data
```

### First-time setup

1. **Settings**: enter the household's names, mile/point values and reminder lead times.
2. **Settings → Where the data lives**: point the app at your shared OneDrive folder (below).
3. **Cards & limits → Add a card**: enter each card's statement date (on your
   statement) and next annual-fee date (usually the month the card was approved).
   Fill in the chosen categories if the card has them (UOB Lady's).
4. **Budget**: set the monthly budget and category budgets.
5. Add transactions as you go, or import a statement CSV each month.

---

## Sharing with your spouse (OneDrive)

The simplest setup is to run the app on each of your computers and keep the
data in a OneDrive folder you both sync. The app saves to JSON files in that
folder, and OneDrive copies them between you.

1. Go to [onedrive.live.com](https://onedrive.live.com) and create a folder,
   e.g. `CardTracker`.
2. **Share** it with your spouse's Microsoft account and choose **Can edit**.
3. On their side: open **Shared**, right-click the folder and choose **Add
   shortcut to My files**. The folder now syncs to their computer as well.
4. On each computer, right-click the folder in File Explorer / Finder and choose
   **Always keep on this device**. This avoids delays from files-on-demand.
5. In the app, open **Settings → Where the data lives**. The app lists the
   OneDrive folders it finds; pick `CardTracker`, then click **Use this folder**.
   - The first person ticks *Copy the current data into the new folder*.
   - The second person leaves it unticked.
   This choice is saved per computer in `~/.credit_card_tracker.json`.

Use **Reload shared data** in the sidebar to pull in the other person's changes.

**Simultaneous edits are safe.** Every record (transaction, card, setting) has
its own id and timestamp. If you both save around the same time, OneDrive keeps
a "conflict copy" (e.g. `transactions-LAPTOP-1.json`). The app merges it record
by record on the next load, so nothing is lost, and moves the copy into
`_merged_conflict_copies/`. Deletions are kept as tombstones, so a deleted
transaction doesn't come back.

### Using it on your phones (anywhere)

Leave the app running on a home computer and reach it from your phones through
[Tailscale](https://tailscale.com), a free private network that links only your
own devices. Nothing is opened to the internet. The data stays in your OneDrive
folder exactly as above.

1. **On the home computer:**
   - Install Tailscale from [tailscale.com/download](https://tailscale.com/download)
     and sign in (Google, Microsoft or Apple account).
   - Note the computer's name on the Tailscale *Machines* page, e.g. `home-pc`.
2. **Start the tracker** (`run_tracker.bat` / `run_tracker.sh`) and leave the
   window open. If Windows asks whether Python may use the network, tick
   **Private networks** and click **Allow** (on a Mac, click **Allow** for
   incoming connections).
3. **On each phone:**
   - Install the Tailscale app (App Store / Google Play).
   - Sign in: you with the same account as on the computer. For your spouse,
     send an invite from the Tailscale admin console (*Users → Invite external
     users*); they accept it and sign in with their own account.
   - Switch Tailscale **on**.
4. **On each phone, open the app in the browser:**
   - Go to `http://home-pc:8501/?me=Me` (or `?me=Spouse`, using the names on
     Settings). The app then opens as that person.
   - Add it to the home screen: iPhone Safari → Share → **Add to Home Screen**;
     Android Chrome → ⋮ → **Add to Home screen**.
   - The page menu is behind **»** at the top left.
5. **Keep the computer available:**
   - Stop it sleeping while plugged in:
     - Windows: Settings → System → Power & battery → *Screen and sleep* →
       sleep *Never* when plugged in.
     - Mac: System Settings → Battery (or Energy) → *Prevent automatic sleeping…*
   - To start the tracker automatically: on Windows, press Win+R, type
     `shell:startup` and put a shortcut to `run_tracker.bat` in that folder; on
     a Mac, copy `run_tracker.sh` to `run_tracker.command` and add that to
     System Settings → General → *Login Items*.

If the phone can't connect, check that Tailscale is switched on on both the
phone and the computer. On Windows, also open Settings → Network & internet and
make sure the *Tailscale* network is set to **Private**.

Only on home Wi-Fi? Skip Tailscale: Streamlit prints a *Network URL*
(e.g. `http://192.168.1.20:8501`) that phones on the same Wi-Fi can open.

### Optional: hosted web app (Streamlit Community Cloud + OneDrive API)

In this mode one hosted copy of the app talks to OneDrive directly through
Microsoft Graph. You both open the same web address, and no computer has to stay
on. The trade-offs:
- free Community Cloud apps sleep after about 12 hours without visitors, and
  take a little while to wake;
- after each restart someone signs in to OneDrive again;
- Microsoft requires a free Azure account (with its own directory) to register
  the app.

1. **Register an app with Microsoft** (free; needs a free Azure account).
   - Go to [portal.azure.com](https://portal.azure.com) → *Microsoft Entra ID* → *App registrations* → *New registration*.
   - Name: `Card tracker`. Supported account types: *Personal Microsoft accounts only*. No redirect URI.
   - *Authentication* → **Allow public client flows: Yes**.
   - *API permissions* → *Microsoft Graph* → *Delegated* → `Files.ReadWrite`.
   - Copy the **Application (client) ID**.
2. **Deploy.** Push this folder to a GitHub repo (private is fine; no personal
   data is in the code). Then at [share.streamlit.io](https://share.streamlit.io),
   create an app with main file `credit_card_tracker/app.py`.
3. **Secrets.** In the app's *Settings → Secrets*:

   ```toml
   [tracker]
   backend = "onedrive"
   onedrive_client_id = "your-application-client-id"
   onedrive_folder = "CardTracker"        # path inside the owner's OneDrive
   app_password = "a-long-passphrase-you-both-know"

   # optional, for the "Ask Claude" MCC lookup
   ANTHROPIC_API_KEY = "sk-ant-..."
   ```

   Put `ANTHROPIC_API_KEY` at the top level of the secrets, *outside* the
   `[tracker]` section, so Streamlit exposes it as an environment variable.
4. Open the app, enter the password, and click **Sign in to OneDrive**. Visit
   <https://microsoft.com/devicelogin>, enter the code, and sign in with **the
   account that owns the folder**. When the hosted app restarts after sleeping,
   sign in again the same way.

Writes use OneDrive's eTags. If both of you save at once, the second save
re-reads the file, merges and retries, so neither change is lost.

> The Graph backend has been tested against a simulated OneDrive API, not a live
> account. If you hit a problem, the synced-folder setup above is the proven path.

---

## How the numbers are worked out

### Spend windows

Each card in the catalog states its period and basis:

- **Period:** `calendar_month`, `statement_month` (statement date + 1 to the
  next statement date), `calendar_quarter`, `card_year` (from the approval date)
  or `calendar_year`.
- **Basis:** `posting_date` (most banks) or `transaction_date`. In this catalog,
  DBS Woman's World and the Maybank XL cards use transaction date.

### Spend tiers, monthly fees and debit cards

- **Spend tiers.** Some cards pay more once the whole card reaches a bigger
  monthly spend. For example, Maybank Family & Friends pays 6% at S$800 and 8%
  at S$1,600. The catalog lists the top tier first. If a tier's minimum isn't
  met, the next tier is tried. The tier is decided by the card's total for the
  month, so a purchase early in the month is upgraded when later spending
  reaches the next tier. **Which card** tells you how much more spend would
  lift a purchase to the next tier.
- **Monthly fees.** DCS Ultimate charges S$10.90 in any calendar month without
  8 transactions or S$800 spend. **Cards & limits** shows how far you are this
  month, and an alert appears in the last 10 days if the fee is about to apply.
  **Card review** counts the months the fee would have applied and adds them to
  the card's fee. The first 12 months are free from the card's approval date.
- **Debit cards** (DBS TravelLah!) have no annual fee and no payment due date.
  They still appear in **Which card**, which is useful abroad: no FX fee can beat
  a card that earns less than its 3.25% fee.

The basis matters at month end. Under posting-date rules, a purchase on the 30th
that posts on the 2nd counts toward next month's cap.

### Posting dates

- The estimate counts **business days** from the purchase, skipping weekends and
  Singapore public holidays (from the [`holidays`](https://pypi.org/project/holidays/)
  package).
- The delay depends on the bank and the channel: local in-person, online or
  foreign currency.
- Each estimate has a *typical* date (median) and a *late* date (90th
  percentile). Starting values come from `tracker/data/banks.yaml`.
- Mark transactions as posted (with the posted date) on the **Transactions**
  grid. After 5 posted transactions, that card's own median and 90th percentile
  replace the bank averages. Until then, the bank's history across your cards is
  used. The source in use is shown on **Cards & limits** and in the advisor.
- If a purchase could post in either of two windows, the advisor shows the last
  purchase date that safely lands in the current window.

### MCC lookup

The merchant category code (MCC) decides which bonus a purchase earns. **Which
card?** tries, in order:

1. **Your household's confirmed mappings.** Tick *MCC confirmed* on a
   transaction once you've seen the MCC (in your bank app or HeyMax/Kaligo
   trackers) and it's remembered for both of you.
2. **A curated list of ~85 common Singapore merchants** with known MCC quirks
   (e.g. Grab, Shopee, Agoda, NTUC, Watsons), in `tracker/data/merchants.yaml`.
3. **Airline, hotel and car-rental brand codes** (MCC 3000–3999).
4. **Keyword rules** (e.g. "pharmacy" → 5912).
5. **Ask Claude (optional):** a web search for how the merchant codes in
   Singapore. See below.

Every result shows its confidence and alternative codes. You can always choose
an MCC manually from the full list of 921 ISO 18245 codes.

### Rewards

- Each card's earn rate uses the bank's own rounding: UOB, DBS and OCBC round
  down per S$5, Citi and HSBC per S$1, and cashback is exact.
- Bonus rules are checked in order and the first match wins.
- Caps can be shared between rules, and minimum spends can apply to one rule,
  a group of rules or the whole card.
- Miles and points are converted to dollars at the values set on **Settings**
  (default 1.5¢ a mile, 0.5¢ a point), so cashback and miles cards can be
  compared directly.

---

## Keeping card terms current

The built-in catalog (`tracker/data/cards.yaml`) holds 20 Singapore cards plus a
"generic" card. Each card lists its sources, a `last_verified` date and a
`confidence` level:

- **High:** DBS Woman's World, Citi Cash Back+, DBS TravelLah! (debit)
- **Medium:** Citi Rewards, Citi PremierMiles, UOB Preferred Visa (the old
  Preferred Platinum), UOB Visa Signature, UOB Lady's, UOB Lady's Solitaire,
  UOB PRVI Miles, HSBC Revolution, Maybank Family & Friends, Maybank XL
  Cashback, DBS Live Fresh, DCS Ultimate Platinum Mastercard, Mari Credit Card
- **Low (please check against the official T&Cs):** Maybank XL Rewards, OCBC
  Rewards, DBS Altitude, Citi Cash Back

There are three ways the terms stay current:

1. **Monthly research task.** A scheduled Claude Code task runs on the 1st of
   each month.
   - It researches each card's current T&Cs, updates `cards.yaml` and appends
     the changes and sources to `TERMS_CHANGELOG.md`.
   - It runs the tests and pushes the result to a new branch for you to review.
   - It also notes new cards or promotions worth a look. Merge the branch to
     pick up the changes.
2. **"Has the T&C page changed?"** on **Card terms** fingerprints each card's
   source pages. It tells you when a page has changed since the last check, and
   the fingerprints are shared with your spouse. Some bank sites block automated
   requests; the app says so when that happens.
3. **Your own corrections.** **Card terms → Correct this card's terms** lets you
   edit any card's definition in place, in the same format as `cards.yaml`.
   Corrections are saved in your shared folder and take priority over the
   built-in catalog. Add a card that isn't in the catalog by starting from
   "Other card".

---

## Alerts and reminders

- **Dashboard** lists everything that needs attention, most urgent first:
  - annual fees, with the bank's waiver tip and the Card review verdict;
  - payment due dates;
  - minimum spends still short and caps nearly full;
  - your own limits;
  - pending purchases that may post in the next window;
  - budget overruns;
  - out-of-date terms;
  - the quarterly review reminder.
- **Calendar:** **Fees & payments → Download calendar (.ics)**. Import it into
  Outlook or Google Calendar for annual-fee reminders (30 and 7 days ahead),
  welcome-offer deadlines and payment due dates. *Save calendar into the shared
  folder* puts a copy in OneDrive for your spouse.
- **Daily email digest:**

  ```bash
  python scripts/daily_digest.py           # print today's alerts
  python scripts/daily_digest.py --email   # and email them
  ```

  Set `TRACKER_SMTP_HOST` (default `smtp.office365.com`), `TRACKER_SMTP_PORT`
  (587), `TRACKER_SMTP_USER`, `TRACKER_SMTP_PASSWORD` (an app password) and
  `TRACKER_DIGEST_TO` (comma-separated). Schedule it with Windows Task Scheduler
  or cron (e.g. `7 8 * * *`).

---

## Optional: "Ask Claude" merchant lookup

When the built-in layers aren't sure of a merchant's MCC, **Ask Claude** runs a
web search for how that merchant codes in Singapore (forum reports, tracker
sites). It returns the most likely MCC, the alternatives and its sources. You
can save the answer as a household mapping.

1. `pip install anthropic` (already in `requirements.txt`).
2. On your computer, sign in with `ant auth login` (opens the browser; uses a
   Claude Console account, separate from claude.ai). Or set `ANTHROPIC_API_KEY`
   instead.
   - In the hosted app, use the `ANTHROPIC_API_KEY` secret shown above.

Each lookup is a paid API call with web search, billed to your Anthropic
Console account. It only runs when you click the button.

---

## Settings reference

The app finds its configuration in this order (first match wins):

1. environment variables;
2. the `[tracker]` section of `.streamlit/secrets.toml`;
3. `~/.credit_card_tracker.json`, which the Settings page writes;
4. defaults.

| Setting | Environment variable | Default |
|---|---|---|
| Storage backend (`local` / `onedrive`) | `TRACKER_BACKEND` | `local` |
| Data folder (local backend) | `TRACKER_DATA_DIR` | `credit_card_tracker/user_data` |
| OneDrive app client id | `TRACKER_ONEDRIVE_CLIENT_ID` | - |
| OneDrive folder path | `TRACKER_ONEDRIVE_FOLDER` | `CardTracker` |
| Microsoft sign-in authority | `TRACKER_ONEDRIVE_AUTHORITY` | `consumers` (personal accounts) |
| Sign-in token cache file | `TRACKER_ONEDRIVE_TOKEN_CACHE` | `~/.credit_card_tracker_msal.json` |
| App password (blank = none) | `TRACKER_APP_PASSWORD` | - |
| Model for the AI lookup | `TRACKER_ANTHROPIC_MODEL` | see `tracker/config.py` |
| Location of the per-computer config file | `TRACKER_CONFIG_FILE` | `~/.credit_card_tracker.json` |

Household settings are stored in the shared folder, so both of you see the same
values. They include names, mile/point values, the holiday calendar country,
reminder lead times and budgets.

---

## Project layout

```
credit_card_tracker/
├── app.py                 Streamlit entry point (navigation, password, storage)
├── ui/                    one module per page
├── tracker/               the engine - no Streamlit imports, fully testable
│   ├── models.py          Transaction, WalletCard, FeeEvent, settings
│   ├── storage.py         OneDrive folder + Microsoft Graph backends, merging
│   ├── reference.py       card catalog parser and reward maths
│   ├── periods.py         spend windows
│   ├── posting.py         business-day posting estimator with learning
│   ├── ledger.py          per-card replay of caps / minimums; purchase evaluation
│   ├── engine.py          ties it together; ranks cards for a purchase
│   ├── thresholds.py, budget.py, fees.py, review.py, alerts.py, ics.py
│   ├── mcc_lookup.py, ai_lookup.py, importer.py, tnc_monitor.py
│   └── data/              cards.yaml, banks.yaml, merchants.yaml, categories.yaml, mcc_codes.csv
├── phone/                 the phone-only page: index.html, app.js (screens), engine.js (port of tracker/), data.js (generated)
├── scripts/               seed_demo.py, daily_digest.py, build_mcc_table.py, build_phone_data.py
├── tests/                 pytest suite (engine + every page through Streamlit's AppTest)
├── TERMS_CHANGELOG.md     every catalog change and its source
└── THIRD_PARTY_NOTICES.md
```

Run the tests with:

```bash
pip install -r requirements-dev.txt
python -m pytest tests
```

---

## Limits worth knowing

- **Card terms change, and some sources disagree.** The catalog is a careful
  reading of issuer pages and reputable reviews as of 7 Dec 2026, not legal
  advice. Your bank's T&Cs and statements are the final word. Cards marked
  *low* confidence especially need checking.
- **MCCs can't be known for certain before you pay.** The same merchant can
  code differently by outlet, terminal or payment page. Confirm MCCs on posted
  transactions so the household list improves over time.
- **Posting dates are estimates until you've logged some.** The window-risk
  warning is deliberately cautious and uses the late (90th-percentile) estimate.
- **The hosted OneDrive (Graph) backend hasn't been tested against a live
  account.** The synced-folder setup has.
