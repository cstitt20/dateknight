# Date Knight ♞

Curated date packages for couples — Denver, Castle Rock, and the Colorado Front Range.
*(Successor to the DatePlace / D8Night concept; the `../Sandbox` folder is the earlier MVP.)*

**Not a dating app.** The audience is couples (or people working toward being one). We curate
venues, chain them into multi-stop "date packages," and the couple just follows the plan.

## The business model (from the 2022 project brief, updated)

- **Packages are B2B inventory.** Paid-category packages are hand-curated; venues are partners
  (contact person, deal terms, and notes live in the venue CRM fields). The **Free** category
  can be AI-drafted.
- **Membership tiers:** Free → Plus ($14.99/mo) → Date Box ($39.99/mo) → Concierge.
- **Back-of-house users:** admins plus a team of designers (salespeople, influencers, content
  creators) who each get their own login to the Package Designer.

## Running it

```bash
pip install -r requirements.txt
python server.py
```

- Customer site → http://localhost:5175
- Designer portal → http://localhost:5175/admin

On first run the database is created and, if `../Sandbox/dateplace.db` exists, its venues and
packages are migrated in automatically.

**Seed logins:** on first run, an admin and a demo-designer account are created with
random passwords printed to the console (shown only once — save them, then change them
in the portal's Team tab).

The AI features (venue enrichment, deep dive, package drafting, and **AI Intake**) need
`ANTHROPIC_API_KEY` in a `.env` file here (it also falls back to `../Sandbox/.env`).

## Live demo & deploys

- **Static demo (GitHub Pages):** https://cstitt20.github.io/dateknight/ — the customer
  experience with demo data baked in (no accounts/AI). Rebuild after publishing new
  packages with `python build_demo.py`, then commit `docs/`.
- **Full app (Render):** `render.yaml` is a Render blueprint — New → Blueprint → pick this
  repo. Free tier; DB is ephemeral there (re-seeds from `seed_data.json` each deploy).

## What's built

- **Designer portal** (multi-user, role-gated): venue database with partner-CRM fields,
  address auto-geocoding, AI venue enrichment ("Complete with AI" / photo scrape / deep dive),
  drag-and-drop package designer with auto-suggested cost & duration, prep checklist, seasonal
  flags, indoor/outdoor setting, package duplication, and an AI package drafter (defaulting to
  the Free category). The **AI Intake** tab is an additive companion: parse a screenshot, flyer,
  idea, pasted text, or event link into a staged review, clean the fields, then explicitly save
  locations only, an unpublished draft package only, or both. Nothing enters `locations` or
  `packages` until that commit. Admins manage the team (add designers, reset passwords, deactivate).
- **Customer site**: light editorial design from the D8NIGHT brand deck (signature red
  #e8112d, red-duotone photography, night-sky hero), category + budget/setting/length/season
  filters, "Surprise Us" picker, shareable package links (`/#/date/N`), detail pages with a
  numbered route map, one-tap navigation to each stop (Google Maps / Apple Maps / Waze) plus a
  full-route Google Maps link, prep checklist, and **couples mode** — sign up, link with your
  partner via an invite code, and share one saved-dates list (Airbnb-wishlist style).
- **Featured reel**: the homepage shows one package at a time in a swipeable full-width
  showcase. Each slide plays that package's **≤30-second video clip** (muted, looping, only
  while in view) — sourced from partner influencers, stock, or AI — with the duotone still as
  fallback. Designers paste the clip URL in the Package Designer ("Featured Reel Video URL");
  the field checks the clip loads and warns if it's over 30 seconds. Three packages currently
  carry Pexels stock placeholders — swap in real influencer clips as they come in.

## Roadmap (next)

1. Payments + membership gating (Free tier sees 1 package/month; Plus sees all)
2. Reservations / ticket links per stop; ride-share deep links (Uber/Lyft) per stop
3. Region expansion — venues and packages already carry a `region` field
4. Date Box tier: physical box SKUs tied to packages (`../DateBox` has the 2018 box ideas)
5. Concierge role: chat between concierge and member, per-date project view
6. Deploy: move off Flask dev server (waitress/gunicorn), HTTPS, private GitHub repo
   (`.env`, `.secret_key`, and `*.db` must stay out of git — see `.gitignore`)
