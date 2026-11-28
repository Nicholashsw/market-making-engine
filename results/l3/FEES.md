# CME FX futures (6E, 6J) cost model inputs, 2024

Exchange fees are published by CME. All-in costs add NFA and brokerage, which are estimates for planning only.

## Per-side totals (USD per contract per side)
| Scenario | Exchange | Clearing | NFA | Brokerage | Total | Confidence |
|---|---|---|---|---|---|---|
| exchange_member | 0.34 | 0 | 0.011 | 0 | 0.351 | medium |
| exchange_mm_discounted (computed) | 0.17 | 0 | 0.011 | 0 | 0.181 | low-medium |
| exchange_nonmember | 1.60 | 0 | 0.011 | 0 | 1.611 | medium-high |
| all_in_low | 0.34 | 0 | 0.011 | 0.10 est | 0.451 | low |
| all_in_retail | 1.60 | 0 | 0.011 | 0.85 | 2.461 | medium |
| all_in_high | 1.60 | 0.05 | 0.02 | 0.85 | 2.52 | low |

Tick value is 6.25 USD, so a non-member retail round trip (about 4.9) costs most of a tick; a member round trip (about 0.7) is about 11 percent of a tick.

## Exchange fees vs all-in
Exchange fees are what CME charges (rows exchange_*). All-in rows add NFA and a broker commission, and the broker numbers are estimates, not exchange data.

## Sources and dates
- CME Foreign Exchange Product Fee Schedule as of 2024-10-28: https://www.cmegroup.com/company/files/cme-fee-schedule-2024-10-28.pdf
  Globex FX futures per side: Individual Members and Clearing Equity Member Firms 0.34; Rule 106.D lessees 0.52 (other member classes 0.44-0.54, row mapping uncertain); IIP/IVIP participants 1.09; Members outside division (ETH) 0.85; Non-Members 1.60. FX Link: members 0.40, non-members 0.80.
  Member volume discount (FX plus E-mini FX combined ADV, sides): 7,501-15,000 gives 0.13 off, above 15,000 gives 0.17 off.
  Notes: fees are per side; CME does not assess an NFA fee; give-up exchange fees go to the clearing firm; Globex fees depend on combined membership of operator and account owner.
- SER-9295R dated 2024-01-30, changes effective 2024-02-01 (FX volume discounts, FX options fees): https://www.cmegroup.com/notices/ser/2024/01/SER-9295R.pdf. Could not read the body.
- IBKR CME exchange fee recovery page (read 2026-11-28, undated): https://www.interactivebrokers.com/en/accounts/fees/CME.php. FX futures non-member 1.60, regulatory (NFA) 0.011, give-up 0.05.
- IBKR futures commissions page (read 2026-11-28): https://www.interactivebrokers.com/en/pricing/commissions-futures.php. USD 0.85 fixed; tiered 0.85/0.65/0.45/0.25.
- Secondary only, from search snippets: CME filing says the International Cross-Asset Volume Incentive Program gives full-size FX futures an all-in 0.54 per side from 2024-02-01; CTA/Hedge Fund programme offers FX discounts, lower of 1.20 or ADV-based rate (https://www.cmegroup.com/company/membership/files/CTA_Hedge_FundPPQxA.pdf). Neither was read in full and neither is in the CSV totals.

## Uncertain or not found
- The Jan-Mar 2024 and Jul-Aug 2024 schedules were not retrieved. cmegroup.com blocked automated downloads, and I was then access-denied after probing archive URLs. The 2024-10-28 schedule is the nearest dated one found; 2024-10-01 and 2025 schedules exist at the same path pattern but were not read. Check the 6E/6J member rate for the actual trade dates.
- A dedicated CME market-maker rebate for 6E/6J was not found. exchange_mm_discounted is only the ADV discount applied to the member rate, and still needs member status.
- NFA: the sourced figure is 0.011 per side at IBKR (current page). The 0.02 you cited is unverified. Treat NFA as a minor term.
- IBKR commissions and fee pages were read in Nov 2026, not 2024. Institutional brokerage (0.10) is my estimate, with no source.
- Clearing: CME shows one all-in Exchange Fee, so clearing is 0 here. A clearing firm may add its own charges inside brokerage.
