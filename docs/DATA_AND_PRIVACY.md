# Voter data: sources, rules, and safety

> Not legal advice. Before loading any voter list, have the chapter's steering
> committee confirm what you're allowed to do with it, with a lawyer if you're unsure.

## Where Massachusetts voter data comes from

- **The statewide voter file** (from the Secretary of the Commonwealth's Elections
  Division) is *not* a public record. The Secretary's office says it is provided only
  to statewide campaigns and political parties. A chapter generally can't request it
  directly — though a **candidate or ballot-question committee the chapter is
  working with** may already have access and be able to share a list for that campaign
  under the same restrictions.
- **City and town clerks** keep local voter registration records and street lists.
  Ask the clerk in each municipality you're organizing (Worcester, Fitchburg,
  Leominster, etc.) what they can provide, in what format, and what use limits apply.
- **Your own data** — petition signers, event sign-ups, members, contacts collected
  while canvassing — can be imported as a CSV too (the voter ID column is optional).

Whatever the source, write down where each list came from and what it may be used
for, and keep that with the chapter's records.

## Rules the app enforces

- Volunteers see **only** voters on lists assigned to them — no browsing the file.
- Everyone accepts a data-use agreement before seeing any voter.
- Only admins can import or export; every view, edit, export, import and print is in
  the audit log.
- "Do not contact" and text-message STOP opt-outs remove people from every future list.
- Wrong numbers are deleted automatically.

## Texting

The text bank is **peer-to-peer**: each message is sent by a volunteer, by hand, from
their own phone. That avoids SMS-vendor costs and carrier registration, but:

- Always include an opt-out line ("Reply STOP to opt out") — the default template does.
- Log STOP replies as **Opted out**; that person is never texted again.
- Don't send bulk or automated texts from this tool. If the chapter grows into mass
  texting, use a vendor with proper 10DLC registration.

## Keeping data safe

- The database lives only on the Pi (`instance/massaction.sqlite3`). **Never commit it
  or any CSV to git** — `.gitignore` blocks `*.csv`, `*.sqlite3` and `instance/`.
- Delete uploaded CSVs from laptops and email after import.
- Offline walk packets are stored on volunteers' phones until the page is cleared.
  Ask canvassers to open the app once with signal after a shift so everything syncs,
  and to tell an organizer immediately if a phone is lost (deactivate their account).
- When a campaign ends, close its lists. When the data-use period ends, delete the
  voters (or the whole database) and keep only what you're allowed to keep.
