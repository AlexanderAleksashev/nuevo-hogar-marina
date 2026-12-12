# 🏠 Pisos para Marina

A personal flat finder: one link Marina opens from WhatsApp, with no account and no app. Every hour, a robot checks the rental portals, keeps only what fits (2 bedrooms, garage, ideally a gated complex with a pool, €1,000–1,300 by default), scores each flat and updates the page. She gets an email when something new appears.

The page is in Spanish and English. It has a price slider, filters, illustrated cards, a quick report per flat, a drawn map of Ensanche de Vallecas, a "before you pay" checklist and a box to send wishes to Alex on WhatsApp.

## Go live (about 20 minutes, one time)

1. **GitHub.** Create a repo named `pisos-para-marina` (private is fine) and upload this folder.
2. **Vercel.** Go to vercel.com → *Add New Project* → import the repo → **Deploy**. There's nothing to configure, because `vercel.json` serves the `site/` folder. Name the project `nuevo-hogar-marina` to get `https://nuevo-hogar-marina.vercel.app`. You can add your own domain later in Vercel → Domains.
3. **Personalise.** At the top of the script in `site/index.html`, set `WHATSAPP` to your number (country code, no +).
4. **Robot secrets.** In GitHub → Settings → Secrets and variables → Actions:
   | Secret | What |
   |---|---|
   | `ANTHROPIC_API_KEY` | turns on the Haiku agent, which searches the web every 2 hours, including Idealista and Fotocasa |
   | `SMTP_USER` / `SMTP_PASS` | a Gmail address and its App Password, used to send alerts |
   | `EMAIL_TO` | `marinachimircova@msn.com,<your email>` |

   Add the variable `SITE_URL` = your Vercel link.
5. **Start it.** Go to Actions → *Hourly flat check* → **Run workflow**. After that it runs every hour by itself. Each run that finds something commits `site/listings.json`, and Vercel redeploys in about 20 seconds.

## Email alerts

New flats are collected and sent as one email with photos, at most every 3 hours (`notify.every_hours` in `config.yaml`). Her address lives only in the GitHub secret, so it never appears in the public page or the code.

## How the robot works

- **Hourly scraper** (`finder/run.py`, free) reads the search-result pages listed in `config.yaml` and extracts price, m², bedrooms, garage, pool, pets and seasonal-contract flags.
- **Haiku agent** (every 2 hours, optional) asks Claude Haiku with web search for fresh listings on the portals that block simple scripts. Cost depends on usage; with 4 searches per run, expect roughly €10–15 a month. Change `every_hours` and `max_searches` in `config.yaml`.
- **Duplicates:** the same flat found on two portals (same street, price and size) becomes one card, labelled "Found on Idealista · also on Fotocasa".
- **Photos:** for each new flat, the robot opens the listing and saves up to 8 photos for the card's swipeable gallery.
- **Judge:** each flat gets a score from 0 to 100 (price vs. target, garage, pool, gated complex, 2 bathrooms, pets, contract type). Duplicates are removed, and a flat is marked gone once it hasn't been seen for 3 days.

## Changing the search

Edit `config.yaml`: price, must-haves (`garage`, `pool`, `pets`), pets mode, areas, and the source pages.

## Getting better data later

- **Idealista API:** Idealista gives partners official API access on request (idealista.com → API). It's the cleanest data source; add it as a source when approved.
- **Portal email alerts:** saved-search alerts from Idealista and Fotocasa can be forwarded into the robot as another free, ToS-friendly source.
- **Facebook groups** can't be read automatically. Check them by hand.

## Roadmap

**Now (v1, this repo)**: hourly robot plus a Haiku agent; Madrid, Valencia and Gandía; duplicate merging; photos; a 3-hour email summary; favourites with comparison and stars; a personal match score that learns from saves and hides; a real map (Leaflet with CARTO tiles).

**Next (v2)**: sync favourites to the robot (Vercel KV), so the email summary also learns her taste · schools and metro distance on each card · price-drop alerts ("this flat just dropped €50") · when the Idealista API is approved, add it as a source.

**Later (v3, could become a product)**: a profile page for each person (family size, pets, budget) so friends can get their own robot · a WhatsApp bot · a "first to call" mode that pings within minutes for 90%+ matches · checks on landlords and agencies.

## Ideas for next versions

Schools and metro distance per card · real photos from each listing · agency reviews · a price history chart · a daily WhatsApp summary via Twilio · a Dutch language option (one more dictionary in `index.html`).
