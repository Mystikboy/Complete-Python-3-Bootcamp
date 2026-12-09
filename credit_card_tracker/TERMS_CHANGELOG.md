# Card terms change log

Every change to `tracker/data/cards.yaml` is recorded here, newest first, with
the source that justified it. The monthly T&C research task appends to this file.

## 2026-12-09 - the household's own cards

Added the six cards in the household's wallet that weren't in the catalog, and
re-checked the three UOB cards already there. Issuer and review sites couldn't
be fetched directly from the research environment, so the facts below come from
search results that quote them. Each card's `sources` lists the pages to check.

- **Maybank Family & Friends** (new, medium): from 1 Jan 2026, two tiers by total card spend per calendar month. S$800+ earns 6% on 5 chosen categories (cap S$20 per category, S$120 in all); S$1,600+ earns 8% (cap S$30 per category, S$180 in all). Groceries earn 6% at both tiers; the base rate is 0.22%. Nine categories are modelled; the tenth and the MYR/IDR category aren't. MCCs for Commute, Automotive and Groceries come from Maybank; the rest are best guesses. Sources: Maybank card page, T&Cs and FAQ; SuiteSmile (28 Nov 2025); Sethisfy.
- **Maybank XL Cashback** (new, medium): 5% on Dine, Shop, Travel, Play and all foreign-currency spend after S$500 of spend in the calendar month, capped at S$80 cashback; base 0.2%. Annual fee S$87.20 (2 years free, then waived at S$6,000 a year). The Shop MCCs and the posting rule are copied from XL Rewards. Sources: SuiteSmile review (23 Nov 2026), MoneySmart, Sethisfy.
- **DBS Live Fresh** (new, medium): 6% (0.3% + 5.7%) on Shopping and Transport after S$800 of spend in the calendar month. The bonus is capped at S$50 / S$20, modelled as S$877 / S$350 spend caps. The shopping MCC list is a best guess. Reportedly closed to new applicants from 7 Sep 2026. Sources: DBS T&Cs (16 Jan 2026), Sum.sg, The Money Bees.
- **DBS TravelLah! Debit Card** (new, high): debit card with no rewards, no FX or DCC fee, and free overseas ATM withdrawals. Sources: DBS, MileLion (7 Sep 2026).
- **DCS Ultimate Platinum Mastercard** (new, medium): 2% on all eligible spend, capped at S$200 a calendar month; AXS excluded. From 1 Aug 2026 the annual fee became a S$10.90 monthly fee, waived with 8 transactions or S$800 spend in the month, and free for the first 12 months. The 3.25% FX fee is unconfirmed. Sources: DCS T&Cs, SuiteSmile (28 May 2026), Lobang Sis.
- **Mari Credit Card** (new, medium): no annual fee and no FX fee (since 1 Jan 2026). 1.5% on local spend with no cap. 1.5% on foreign-currency spend up to S$1,500 a month, a promotion with a conflicting end date (31 Dec 2026 or 2027). Sources: MariBank, SuiteSmile (23 Dec 2025, 22 Nov 2026), The Kopi Notes.
- **UOB Lady's Solitaire** (low → medium): S$750 per category (S$1,500 total, not pooled) confirmed by MileLion (Aug 2026) and MainlyMiles (Oct 2026). The S$2,000 shared cap applies to the Solitaire Metal card.
- UOB Preferred Visa (formerly Preferred Platinum) and UOB Visa Signature are unchanged.

New catalog fields: `card_type` (debit cards have no payment due date) and
`monthly_fee`. Bonus rules now fall through to the next matching rule when a
minimum isn't met, which is how spend tiers are written.

## 2026-12-07 - initial catalog

Seeded 14 Singapore cards from issuer pages and 2025-2026 reviews (MileLion,
MainlyMiles, SingSaver, MoneySmart). Highlights that affect the calculations:

- DBS Woman's World: 4 mpd online cap S$1,000 per calendar month (cut from S$1,500 on 1 Aug 2025); tracked by transaction date.
- UOB Preferred Visa (renamed from Preferred Platinum Visa, 10 Mar 2026): two S$600 sub-caps (mobile contactless, selected online) per calendar month since 1 Oct 2025; posting date.
- UOB Visa Signature: two buckets (FCY; local contactless + petrol + SimplyGo), each S$1,000 minimum and S$1,200 cap per statement month.
- HSBC Revolution: from 1 Apr 2026 cap S$1,000 per calendar month; 8 mpd tier (cap S$1,200) with S$50k in an HSBC EGA.
- Citi Rewards: 4 mpd online (excl. travel, in-app wallets) and apparel/department stores, S$1,000 per statement month; Visa version discontinued 15 Oct 2026.
- UOB Lady's / Solitaire: S$1,000 per calendar month (Lady's); Solitaire S$750 per category - sources conflict (S$2,000 shared), marked low confidence.

Entries marked `confidence: low` (Maybank XL, OCBC Rewards, DBS Altitude, Citi
Cash Back, Lady's Solitaire) need checking against the official T&Cs.
