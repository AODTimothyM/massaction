# MassAction

A self-hosted voter contact tool for chapter field campaigns — the core of what
VAN/VoteBuilder does, sized for a volunteer chapter and runnable on a Raspberry Pi.

Built for **Central Mass DSA** but nothing is chapter-specific (set `MASSACTION_CHAPTER`).

## What it does

| Area | Features |
|---|---|
| **Voter file** | CSV import with column matching (handles comma/pipe/tab files and MA-style headers), re-import updates by voter ID, vote-history import, tags, notes, do-not-contact, household grouping |
| **Search & targeting** | Name/street/phone, city, ward, precinct, ZIP, party, age, turf, tags, voted-in election, vote frequency, contact history, support score |
| **Turf cutting** | Draw polygons on a map over geocoded households; search and build lists by turf |
| **Door canvassing** | Walk lists sorted in walking order (odd side up, even side back), split into packets per canvasser, **works offline** — results are saved on the phone and sync when signal returns. Map with your location, directions per door, "nobody home" in one tap, printable paper walk sheets |
| **Phone banking** | One voter at a time, tap-to-call, script + survey, claim system so two callers never get the same person, wrong numbers cleaned automatically |
| **Text banking** | Peer-to-peer: opens the volunteer's own messaging app with the script filled in. No SMS vendor or fees. STOP replies → opt-out |
| **Surveys & scripts** | Script with `{first_name}` `{volunteer}` `{chapter}` placeholders, multiple-choice / 1–5 scale / free-text questions |
| **Volunteers & shifts** | Accounts with roles, shift sign-ups with capacity, attendance, auto-access to the shift's list |
| **Reports** | Daily doors/calls/texts/conversations, survey results, volunteer leaderboard, ward/precinct breakdown |
| **Test & demo data** | Admins create fake voters for any of 12 central MA towns (with vote history and sample canvass results) from More → Test data, and remove them in one tap. Fake phones use the 555-01xx fiction range |
| **Easy to use** | Dark mode (automatic, light or dark) and large text in Settings; a getting-started checklist; layouts built for phones first, with tables that turn into cards on small screens |
| **Safeguards** | Volunteers only see voters on lists assigned to them; data-use agreement on first login; audit log of views, edits, imports, exports, prints; CSRF protection; login throttling; exports admin-only |

**Roles:** *volunteer* (works assigned lists) → *organizer* (search, turf, lists, shifts, surveys) → *admin* (import/export, accounts, audit log).

## Stack

Python 3.11+ · Flask · SQLite (WAL) · vanilla JS · Leaflet + OpenStreetMap.
Installable as a phone app (PWA) — no app store. Two Python dependencies total.

SQLite is deliberate: one file, trivial backups, and plenty fast for a few hundred
thousand voters and dozens of simultaneous volunteers on a Pi 4/5.

## Quick start (your laptop)

```bash
python3 -m venv .venv && . .venv/bin/activate
pip install -r requirements.txt
export MASSACTION_INSECURE_COOKIES=1          # local http only
flask --app massaction init-db
flask --app massaction create-admin
flask --app massaction demo-data --voters 1000 --town Worcester --activity   # FAKE voters to play with
flask --app massaction run --debug
```

Open http://localhost:5000.

## Deploying on the Pi

See **[docs/DEPLOY_PI.md](docs/DEPLOY_PI.md)** — systemd service, HTTPS via Cloudflare
Tunnel or Tailscale, nightly backups. Runs on port 8088 alongside other services.

## Getting voter data

See **[docs/DATA_AND_PRIVACY.md](docs/DATA_AND_PRIVACY.md)** — where Massachusetts voter
lists come from, the limits on using them, and how to keep them safe.

## Test and demo data

Admins can fill the app with pretend voters to try features, train volunteers, or
demo MassAction at a meeting, without touching real people's information.

- **In the app:** More → *Test data*, pick towns and a number, tap *Create test data*.
- **From the Pi's terminal:**
  ```bash
  .venv/bin/flask --app massaction demo-data --voters 2000 --town Worcester --town Fitchburg --activity
  .venv/bin/flask --app massaction demo-clear      # removes only fake data
  ```

Fake voters carry a **DEMO** label, voter IDs starting `DEMO-`, invented house
positions, and phone numbers in the 555-0100–0199 range reserved for fiction.
"Remove all test data" deletes them along with their contact history, the demo
volunteers and the demo survey; real voters are untouched. Voter search has a
*Data* filter (More filters) to show real voters only.

## Typical campaign workflow

1. **Admin** imports the voter list (More → Import voters), then runs `scripts/geocode.py` on the Pi. (No list yet? Use More → Test data.)
2. **Organizer** writes a script & survey (More → Scripts & surveys).
3. Cut turf on the map (Lists → Cut turf).
4. Search voters (e.g. turf = Main South A, party D + U, never contacted) → *Make a list* → walk list, split into 6 packets.
5. Create a Saturday shift linked to the list; volunteers sign up from their phones.
6. At the launch, mark attendance → each volunteer gets their packet. They open it **before leaving wifi** so it's saved offline.
7. Watch results come in under Reports; "Second pass" re-opens the not-homes.

## Tests

```bash
pip install pytest && python -m pytest -q
```

## Roadmap ideas

- SMS through a vendor (e.g. Twilio) with 10DLC registration, for mass texting
- Event check-in by QR code
- Membership/dues sync from the national DSA roster export
- Relational organizing (volunteers match their own contacts against the file)
