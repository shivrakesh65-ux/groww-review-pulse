# Groww Review Pulse

Turns a public app-review export into a one-page weekly note: top 3 themes, 3 real quotes and 3 actions, in 250 words or fewer.

Live: https://groww-review-pulse-x7jb.onrender.com (the free server sleeps when idle, so the first load can take about a minute)

Independent portfolio project. Not affiliated with Groww.

## Two ways it runs

| | Weekly run | This web app |
|---|---|---|
| **Where** | A scheduled task in Claude | Render |
| **Input** | Public Google Play and App Store review pages | A CSV you upload |
| **Theming** | Claude reads each review | Keyword rules in `app/themes.json` |
| **Output** | Google Doc and Gmail draft, through MCP connectors | Note on screen, plus optional MCP delivery |

The two are separate. The weekly run does not update the site: to publish a new pulse, add a JSON file to `data/pulses/`. The site shows the one with the latest file name.

## Run it

```bash
python3 -m venv .venv && source .venv/bin/activate
pip install -r requirements.txt
uvicorn app.main:app --reload     # http://localhost:8000
pytest
```

The CSV needs `date`, `rating` (1-5) and `text`; `title` is optional. Google Play Console column names and UTF-16 files also work. `data/sample_reviews.csv` is made-up data for trying the upload.

## Deploy on Render

New > Blueprint > choose this repo > Apply. `render.yaml` holds the settings, and no secrets are needed for the dashboard.

## Optional MCP delivery

`POST /api/deliver` creates a Google Doc and then a Gmail draft by calling MCP servers. It never sends mail, and the recipient is fixed on the server. It stays off until these are set (see `.env.example`): `DOCS_MCP_URL`, `GMAIL_MCP_URL`, `PULSE_RECIPIENT` and `DELIVER_TOKEN`, plus `DOCS_MCP_TOKEN` and `GMAIL_MCP_TOKEN` if the servers need them.

You need MCP servers that Render can reach. Claude's own connectors cannot be used from outside Claude. This path is tested against a local stand-in MCP server, not against live Google accounts.

## Privacy

- Only date, rating, title and text are read. Username and device columns are ignored.
- Emails, phone numbers, UPI IDs, links, handles, IP addresses, long numbers and mixed letter-number IDs are masked before theming. So are names in common phrasings, such as "my name is" or a sign-off.
- Quotes fail closed: a sentence with a masked item, a long number or an unexpected capitalised word is never quoted. A name typed in lower case can still get through, so read the quotes before you share a note.
- Uploads are not saved. The web framework may hold a file over 1 MB in a temporary file while it is being read, then deletes it.
- Quotes are exact public text, so someone could search the store for one and find the original review.

## Known limits

- The keyword rules agreed with hand labels on 126 of 151 real reviews (83%). The rules were written after reading those reviews, so expect less on new ones.
- The published pulse uses 151 Google Play reviews in "Most relevant" order and 2 App Store reviews. It over-represents complaints: 61% were 1-2 stars against a 4.8 Play Store average.
- The App Store's public page shows only about 10 reviews, and 2 fell in the 12-week window. Apple's review feed is not used because it disallows automated reads.
- Reviews were read from public pages without a login. Neither store offers a full export to people who do not own the app.

## Check the numbers

`data/ratings_2026-12-30.csv` lists the store, date, rating and theme of all 153 reviews, so the counts can be recomputed. Review text and reviewer names are left out on purpose.
