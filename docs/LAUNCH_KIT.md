# Launch kit — 100 real users, $0 (2026-12-06)

Numbers below are live as of 2026-12-06. Re-check `/arena` and `/model` before posting.
Every link carries a utm tag; `/admin` → Traffic (people only) shows what each one brought.

What we can honestly say:
- Arena: 822 earnings reports, every forecast sealed before the report and timestamped in Bitcoin.
  SignAlpha ML Brier 0.2405 vs base rate 0.2488 (skill CI excludes zero). GPT-oss-120B and
  Qwen3 are indistinguishable from the base rate.
- Breakout flags: on 300 real reports, flagged names moved beyond their usual move 75.7% of the
  time vs 54.2% for the rest.
- Not to claim: "beats the options market" (our implied-move measure runs high; out of sample
  the model adds only +0.011 AUC over options, CI includes 0), or any trading return.

## 1. Hacker News — Show HN (Justin posts, Tue–Thu 8–10am ET)

Title: `Show HN: We had LLMs forecast 822 earnings reports and sealed every call in Bitcoin`
URL: `https://signalpha.app/arena?utm_source=hn`

First comment:
> I built SignAlpha to answer one question per earnings report: will the stock move more than
> it usually does? Before each report, every forecaster — two open LLMs (GPT-oss-120B, Qwen3),
> a small gradient-boosted model, the options market and a base rate — gets the same facts
> sheet and seals a probability. Calls are SHA-256 hashed and the batch is timestamped in
> Bitcoin via OpenTimestamps, so nothing can be edited after the fact. Graded on the first
> close after the report (Brier).
>
> After 822 reports: the small ML model beats the base rate (0.2405 vs 0.2488, CI excludes 0);
> both LLMs are indistinguishable from guessing. Voided calls are listed with the reason —
> e.g. 105 calls on dates the Nasdaq calendar re-listed week after week, which were never reports.
>
> Free, no card. Happy to answer anything about the method.

## 2. Reddit (Justin posts from his own account; read each sub's rules first)

- r/algotrading — methodology post, no link in title; link in comments if allowed.
  Title: `Graded 822 earnings-move forecasts (LLMs vs a small GBM vs base rate), all sealed before the report — results`
- r/options — `How often does a stock beat its usual earnings move? Data from 3,000 reports this season`
  (the 75.7% vs 54.2% table; link to /model?utm_source=reddit_options)
- r/SideProject, r/indiehackers — the build story; `?utm_source=reddit_side`
- Weekly: answer earnings questions in the daily threads of r/stocks / r/investing with the
  actual number for that ticker; link only when it is the answer.

## 3. Directories (Claude can submit from Justin's Google login once he approves each one)

Free route confirmed by guides — verify on the site before submitting:
Product Hunt (launch Tue 00:01 PT), Peerlist Launchpad (weekly, Mondays UTC), Uneed (free queue),
MicroLaunch, SaaSHub, DevHunt, Launching Next, Indie Hackers product page, AlternativeTo
(as alternative to Earnings Whispers / Market Chameleon). BetaList: may be paid — check.

Tagline (60 chars): `Will this earnings report move the stock more than usual?`
Description:
> SignAlpha gives every upcoming earnings report one probability: will the stock move more than
> it usually does? Every call is sealed before the report and graded after — 822 so far, scored
> against LLMs, the options market and the base rate. Follow your stocks and get an evening
> email before and after each of their reports. Free.

## 4. Always-on (free, compounding)

- Telegram @signalphaa already gets the weekday digest. Add Bluesky and Mastodon (free APIs)
  — needs Justin to create the accounts; Claude wires the auto-post.
- Stocktwits: one post per flagged report with the cashtag, before the open.
- Monthly write-up on Substack / Medium: "What N sealed earnings calls taught us this month".
- SEO: 3,264 pages in the sitemap; expect months, not weeks.

## Targets

| channel | realistic people | signups at 5% |
|---|---|---|
| Show HN (if it reaches front page) | 2,000–10,000 | 100–500 |
| Show HN (if it doesn't) | 30–100 | 2–5 |
| Reddit, 3 subs | 300–1,500 | 15–75 |
| Product Hunt + 8 directories | 200–800 | 10–40 |
