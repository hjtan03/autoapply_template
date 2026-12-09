# job-radar

Finds new-grad SWE postings within hours of them going live, screens each one against your resume
with Claude, and pings you on Discord with the ones worth acting on. Strong matches also get a tailored
resume draft and outreach notes. A helper then opens your top matches in Chrome and autofills them with
Simplify Copilot. You review each one and click submit.

**Sources**
- **SimplifyJobs New-Grad-Positions**: ~2k active new-grad listings, including Workday/iCIMS companies.
- **Greenhouse, Lever, Ashby public board APIs**: ~1,300 company boards, auto-discovered from Simplify's
  links, plus anything you add to `companies.toml`. Read straight from the company, often before aggregators.

**Pipeline** (GitHub Actions, every ~3 hours): fetch → dedupe → title/location/freshness filter →
fetch description → years-of-experience filter → Claude scores fit 0–100 → alert ≥ 65 (Discord/Slack +
`digests/`) → auto-draft tailoring for ≥ 80 (`tailored/`).

It never auto-submits. Custom ATS questions, CAPTCHAs, and generic submissions make auto-apply
low-yield, and automating LinkedIn gets accounts restricted.

---

## What you need

| Thing | Why | Cost |
|---|---|---|
| GitHub account | hosts your copy and runs the pipeline on a schedule | free (private-repo Actions minutes fit in the free tier) |
| Anthropic API account | scores postings and writes tailored drafts | pay-as-you-go; the default model is cheap, and you should set a spend cap (below) |
| Discord account | alerts on your phone | free (Slack works too; or skip and read `digests/` on GitHub) |
| Python **3.11+** and git on your laptop | local commands, tracker, autofill | free |
| Simplify account + Chrome | autofill (optional) | free |

Check Python with `python3 --version`. If it's older than 3.11, install a newer one (e.g. `brew install python@3.12`).
**Always use `python -m pip`, not `pip`**, so packages go into the same Python you run.

---

## Setup (~20 minutes)

Do these **in order**. Step 2 must be pushed before step 5, or the first run scores everything against
the placeholder resume and marks those jobs as already seen.

### 1. Get your own copy
On the template repo: **Use this template → Create a new repository**, set it to **Private** (it will hold
your resume), then clone it:
```bash
git clone https://github.com/<you>/<your-repo>.git && cd <your-repo>
```

### 2. Fill in your profile
- `profile/resume.md`: replace the whole file with your resume as plain text. Copy-paste from your PDF
  is fine. Scoring and tailoring only use what's here, and tailoring is told never to invent anything.
- `profile/preferences.md`: fill in every `<- EDIT` line. Location and **work authorization** matter most:
  the scorer uses them to judge sponsorship and clearance requirements.
- `config.toml` → `[tailoring]` → `schools = ["Your University", ...]`, used for LinkedIn alumni search links.

```bash
git add -A && git commit -m "add my profile" && git push
```

### 3. Anthropic API key
The API is billed separately from a Claude.ai chat subscription.
1. Sign in at **console.anthropic.com**.
2. **Billing** → add credit ($10 is plenty to start). The key returns errors until there's credit.
3. **Limits** → set a **monthly spend limit** (e.g. $20) so a bug can't run up a bill.
4. **API Keys** → **Create Key** → copy it now (it's shown once).

Spend is bounded in code: at most 150 scores and 5 tailored drafts per run. Check **Usage** after day one.

### 4. Discord webhook
1. In Discord, create a server for this: the **+** in the left sidebar → **Create My Own** → **For me and my friends**.
2. Create a channel like `#job-alerts`, hover it → ⚙️ **Edit Channel** → **Integrations** → **Webhooks**
   → **New Webhook** → **Copy Webhook URL**.
3. Optional: turn on mobile notifications for that channel so you hear about postings within hours.

The webhook URL is a secret: anyone with it can post to your channel.

### 5. Add secrets and start
In your GitHub repo: **Settings → Secrets and variables → Actions → New repository secret**:
- `ANTHROPIC_API_KEY` = the key from step 3
- `DISCORD_WEBHOOK_URL` = the URL from step 4 (or `SLACK_WEBHOOK_URL` for Slack)

Never put either one in a file in the repo. Then: **Actions** tab → enable workflows → **job-radar** →
**Run workflow**.

### 6. Verify the first run
Open the run's log (Actions → the run → *Run radar*). Healthy output looks like:
```
simplify: ~2000 active listings in chosen categories
polling ~1300 ATS boards
... N passed title/location/freshness
scoring 150 with LLM claude-haiku-5-5
alerted 25 via ['discord', 'digests/YYYY-MM-DD.md']
```
- `scoring ... with keyword fallback` → the `ANTHROPIC_API_KEY` secret is missing or misnamed.
- `discord` missing from the `alerted ... via` list → check the `DISCORD_WEBHOOK_URL` secret name.

The first run alerts on the best postings from the last 14 days (25 per run). The remaining backlog
scores ~150 per run, so expect a few big batches the first day, then a trickle.

---

## Daily loop (~30 min)

```bash
git pull --rebase
python -m jobradar.autofill --min 75 --n 8     # or: python -m jobradar open --min 75 --n 8
```
For each tab: let Simplify autofill → answer the custom questions using the alert's "Lead with" point or
the `tailored/` draft → check the autofilled fields (dropdowns and dates sometimes come out wrong) →
submit → log it:
```bash
python -m jobradar mark <key> applied "msg'd J. Doe on LinkedIn"
```
Then message one engineer or the hiring manager at that company. The LinkedIn search links are at the top
of the tailored draft, and a referral beats any amount of automation. Once a day:
```bash
git add tracker && git commit -m "tracker" && git pull --rebase && git push
```
**Git order matters:** commit, then `pull --rebase`, then push. Actions commits to the repo every run,
so your copy is almost always behind.

Weekly: `python -m jobradar tracker` shows your response rate. If it's still near 0 after ~40 targeted
applications, the problem is your resume or targeting, not volume.

---

## Autofill setup (optional, once)

`jobradar/autofill.py` opens your top unapplied matches in Chrome and presses Simplify Copilot's
**Autofill this page** button in each tab. You still review and submit.

1. Create a free account at simplify.jobs and fill in your profile there: resume PDF, work history,
   links, and the standard questions (work authorization, sponsorship, start date, EEO). Copilot fills
   forms from this profile.
2. Install and run setup:
   ```bash
   python -m pip install playwright
   python -m jobradar.autofill --setup
   ```
   This opens a **separate Chrome profile** (`~/.jobradar-chrome`), because Chrome blocks automation of
   your main profile. Install Simplify Copilot there and pin it. In its settings (⚙), turn on
   **Continuously autofill multipage forms** (helps Workday). Then close the window.
3. **Signing in:** Google blocks "Continue with Google" inside automated browsers, so sign in from a
   normal (non-automated) window on that same profile:
   ```bash
   open -na "Google Chrome" --args --user-data-dir="$HOME/.jobradar-chrome"     # macOS
   ```
   Use **email + password** (if your Simplify account was made with Google, use *Forgot your password?*
   to set one) and tick **Remember this device**. Quit with ⌘Q.
4. Test: `python -m jobradar.autofill --n 2`. Each tab prints `autofilled`, or tells you to click manually.

**If Simplify keeps logging you out**, its login is a session cookie that dies when Chrome quits. Keep one
Chrome open all day and attach to it instead:
```bash
open -na "Google Chrome" --args --user-data-dir="$HOME/.jobradar-chrome" --remote-debugging-port=9222
# sign in to Simplify in that window once, leave it open
python -m jobradar.autofill --attach --n 8
```

---

## Commands (run from the repo root after `git pull --rebase`)

```
python -m jobradar top --days 7 --min 70      # best recent matches
python -m jobradar show <key>                  # full posting + Claude's verdict
python -m jobradar tailor <key>                # tailored edits + outreach -> tailored/ (needs ANTHROPIC_API_KEY in your shell)
python -m jobradar open --min 75 --n 10        # open top unapplied matches in your default browser
python -m jobradar.autofill --min 75 --n 8     # same, plus Simplify autofill (see above)
python -m jobradar mark <key> <status> [note]  # applied|referred|oa|interview|offer|rejected|ghosted|skip
python -m jobradar tracker                     # pipeline by status + response rate, writes tracker.csv
python -m jobradar stats                       # funnel counts and last runs
python -m jobradar run --dry-run               # local run without alerts
python -m unittest discover tests              # offline tests
```
`<key>` can be any unique fragment of the key shown in alerts, e.g. the job id.

---

## Tuning (`config.toml`)

- Too many alerts: raise `min_score_to_alert` (65 → 70). Too few: lower it, or loosen `title_include`.
- Hard blockers (e.g. clearance-only roles): add regexes to `drop_patterns`. By default they're only flagged 🚩.
- Sharper judgment: `scoring.model = "claude-sonnet-5-5"` (costs more).
- Companies that aren't auto-discovered: add their board slug to `companies.toml`. Find it in the careers URL,
  e.g. `job-boards.greenhouse.io/<slug>`, `jobs.lever.co/<slug>`, `jobs.ashbyhq.com/<slug>`.
- Run more often: change the cron in `.github/workflows/radar.yml` to `"17 * * * *"` (hourly). GitHub
  delays scheduled runs on free accounts, so real spacing is often longer than the cron says.

---

## Troubleshooting

| Symptom | Cause / fix |
|---|---|
| `git push` rejected ("fetch first") | Actions pushed since your last pull: `git pull --rebase && git push`. |
| `cannot pull with rebase: You have unstaged/uncommitted changes` | Commit first, then pull, then push. |
| `ModuleNotFoundError: playwright` | `pip` and `python` are different installs: use `python -m pip install playwright`. |
| Log says `keyword fallback` | `ANTHROPIC_API_KEY` secret missing/misnamed, or no API credit. |
| Discord gets nothing | Secret name must be exactly `DISCORD_WEBHOOK_URL`; check the `alerted ... via` log line. |
| First run used the placeholder resume | Delete state and rerun: `git rm -r --cached jobs.db digests; rm -rf jobs.db digests; git commit -m reset && git pull --rebase && git push`, then Run workflow. |
| Google says "This browser or app may not be secure" | Expected in the automated window. See Autofill setup, step 3. |
| Autofill prints `no Simplify button found` | Simplify isn't signed in for that profile, or its UI changed. Click Autofill manually. |

## Notes

- Don't commit `jobs.db`, `digests/` or `tailored/` from your laptop. Actions owns them. You commit
  `tracker/`, `profile/` and config.
- Keep the repo **private**: it holds your resume, and the alerts and drafts quote it.
