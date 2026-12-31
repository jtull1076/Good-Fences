# Fayetteville Property Watch

Neighbors pick addresses on a map. Each morning a GitHub Action searches the
city's Civic Access (EnerGov) portal **once per address**, and emails everyone
watching an address when its permits, plans, code cases or inspections change.
Everyone also gets a monthly summary (they can turn it off).

```
docs/            the web page (GitHub Pages, free)
supabase/        database setup (Supabase free tier)
checker/         the daily checker (GitHub Actions, free)
.github/workflows/property-watch.yml
```

Cost: $0. You need a GitHub account, a Supabase account, and a Gmail account
(or any email account with SMTP) to send from.

---

## 1. Supabase (database + sign-in)

1. Create a project at supabase.com (free tier).
2. **SQL Editor → New query**: paste all of `supabase/schema.sql`, run it.
3. Add the invite list (new query, run whenever someone joins):
   ```sql
   insert into public.allowed_emails (email) values
     ('you@example.com'),
     ('neighbor@example.com')
   on conflict do nothing;
   ```
   Only these emails can create an account. You can also add rows in
   **Table Editor → allowed_emails**.
4. **Authentication → Emails → SMTP Settings**: turn on custom SMTP using the
   same Gmail account and App Password as step 3 below. Supabase's built-in
   sender is meant for testing only and won't reliably reach your neighbors.
5. **Project Settings → API**: copy the **Project URL**, the **anon** key, and
   the **service_role** key. (After step 2 you'll also set the site URL.)

## 2. GitHub (page + daily checker)

1. Create a **public** repo (free GitHub Pages requires public) and upload this
   folder. The code is public; your data and keys are not. They live in
   Supabase and in GitHub secrets.
2. Edit `docs/config.js`: put in the Project URL and **anon** key.
   (The anon key is meant to be public. Never put the service_role key here.)
3. **Settings → Pages**: Source "Deploy from a branch", branch `main`, folder
   `/docs`. Your page will be at `https://YOURNAME.github.io/REPO/`.
4. Back in Supabase: **Authentication → URL Configuration**: set **Site URL**
   to that page address and add it under **Redirect URLs** too.

## 3. Email sender

For Gmail: turn on 2-Step Verification, then create an **App Password**
(Google Account → Security → App passwords). Gmail allows about 500
emails/day, plenty for this.

## 4. GitHub secrets

**Settings → Secrets and variables → Actions → New repository secret**

| Secret | Value |
|---|---|
| `SUPABASE_URL` | Project URL |
| `SUPABASE_SERVICE_KEY` | **service_role** key |
| `SMTP_HOST` | `smtp.gmail.com` |
| `SMTP_PORT` | `587` |
| `SMTP_USER` | the Gmail address |
| `SMTP_PASS` | the App Password |
| `EMAIL_FROM` | optional, e.g. `Property Watch <you@gmail.com>` |
| `SITE_URL` | the GitHub Pages address (linked in every email) |
| `ENERGOV_TENANT_NAME` | only if needed (see Troubleshooting) |

## 5. Test, then invite

1. **Actions → Property watch → Run workflow → "dump one address"**, with an
   address you know has permits, written the way the city writes it
   (e.g. `113 W MOUNTAIN ST`). The log should list records. **Do this first.**
   If it fails, see Troubleshooting. Nothing else works until this does.
2. Open the page on your phone, sign in, and add an address.
3. Run the workflow with **"check"**. The first check of a new address saves
   its current records without emailing. After that, changes are emailed.
4. Run **"dry run"** any time to see what would be sent without sending.
5. Add your neighbors' emails to the allowlist and send them the link.

## How it behaves

- Runs daily at 6:47 AM Central (7:47 during daylight time). Edit the `cron`
  line to change it.
- At most one email per person per day, combining all their changed addresses.
- Monthly summary on the 1st: each address marked "changed" or "no changes".
- Up to 25 addresses per person. Removing the last watcher of an address
  deletes it.
- If a search fails or suddenly returns nothing, that address is skipped (no
  false "no longer listed" emails) and the run is marked failed, so **GitHub
  emails you**, the repo owner. Neighbors aren't emailed about errors.
- A tiny commit on the 1st keeps GitHub from turning off the schedule (it
  disables schedules in public repos after 60 days without commits).

## Troubleshooting

**"dump one address" errors or returns nothing.** The portal request may need
different settings. On a computer, open the portal, press F12 → Network, search
an address, and click the request named `search`:
- If its **Headers** include `tenantName`, add that value as the
  `ENERGOV_TENANT_NAME` secret.
- If its **Payload** looks different from `SEARCH_BODY` in `checker/watch.py`,
  paste it there (change `true/false/null` to `True/False/None`).

**403 or timeouts from the portal.** The city may block cloud servers. Use a
self-hosted runner: install GitHub's runner on a computer at home
(Settings → Actions → Runners) and change `runs-on: ubuntu-latest` to
`runs-on: self-hosted`.

**The map search says "City map server returned…" or shows no results.** The
page reads addresses from the city's EnerGov address layer. If the city blocks
requests from other websites, tell me and I'll switch the page to a copy of
the address list served from your own site.

**Sign-in link says "not on the invite list".** Add the email (lowercase) to
`allowed_emails`.
