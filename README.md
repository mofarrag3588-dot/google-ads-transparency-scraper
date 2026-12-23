# Google Ads Transparency scraper (standard library only)

Pull the ads any advertiser is running on Google from the public [Google Ads Transparency Center](https://adstransparency.google.com/). One row per ad creative: format, first and last shown dates, days active, preview and a link to the ad.

One file, Python 3.9+, no dependencies, no login, no browser.

Independent tool. Not affiliated with, endorsed by, or supported by Google. It reads the public data that the Transparency Center itself serves.

## Quick start

```bash
python3 ads_transparency.py --domain stripe.com --limit 50 --out stripe-ads.csv
python3 ads_transparency.py --advertiser "HubSpot" --limit 20
python3 ads_transparency.py --advertiser-id AR16951989901585285121 --limit 10
```

Without `--out` the rows go to stdout as CSV, so you can pipe them anywhere.

Sample output is in [`sample/stripe-ads-sample.csv`](sample/stripe-ads-sample.csv): 50 creatives Stripe was running on 22 December 2026.

## Output fields

| Field | Meaning |
| --- | --- |
| `query` | What you searched for |
| `query_type` | `domain`, `advertiserName` or `advertiserId` |
| `advertiser_id` | Google advertiser ID (`AR...`) |
| `advertiser_name` | Advertiser name as Google publishes it |
| `matched_domain` | Domain Google matched for this creative |
| `creative_id` | Google creative ID (`CR...`) |
| `ad_format` | `text`, `image` or `video` |
| `first_shown_at` | First date the ad was shown (ISO 8601, UTC) |
| `last_shown_at` | Last date the ad was shown (ISO 8601, UTC) |
| `days_active` | How long the ad has been running |
| `preview_url` | Preview image URL, or the ad script URL for dynamic ads |
| `preview_type` | `image` or `dynamic` |
| `transparency_url` | Link to the ad in the Transparency Center |
| `scraped_at` | When the row was collected |

## Notes and limits

- **Rate limits.** Google throttles repeated requests from one IP: you will see `HTTP 429`. The script retries with a short backoff. If it keeps failing, wait a few minutes or route through a proxy. `urllib` honours the standard `HTTPS_PROXY` environment variable, so `HTTPS_PROXY=http://host:port python3 ads_transparency.py ...` works without code changes.
- **Region.** Results cover all regions the Transparency Center returns for the query. There is no country filter here.
- **Domain matching is fuzzy.** A domain query can return creatives from other advertisers Google matched to that domain. Check `advertiser_id` before you quote numbers.
- **Paging.** Large advertisers are paged until `--limit` is reached.

## Running it on a schedule

Put the command in cron, or use the Apify actor that wraps the same pull and returns the rows as a dataset:

**https://apify.com/mofarrag/google-ads-transparency-ads**

Compare `creative_id` between runs to see which creatives are new.
