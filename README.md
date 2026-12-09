# job-radar

Finds new-grad SWE postings within hours of them going live, screens them against your resume,
and pings you with the ones worth acting on, along with a tailored resume draft and outreach notes for the best ones.
Runs on GitHub Actions every 3 hours. Pure Python stdlib, no dependencies.

**Sources**
- **SimplifyJobs New-Grad-Positions**: ~2k active new-grad listings, including Workday/iCIMS companies.
- **Greenhouse, Lever, Ashby public board APIs**: ~1,200 company boards, auto-discovered from Simplify's links,
  plus anything you add to `companies.toml`. These are read straight from the company, often before aggregators.

**Pipeline:** fetch → dedupe → title/location/freshness filter → fetch description → years-of-experience filter
→ Claude scores fit 0–100 → alert ≥ 65 (Discord/Slack + `digests/`) → auto-draft tailoring for ≥ 85 (`tailored/`).

It does **not** auto-submit applications. That's deliberate: custom ATS questions, CAPTCHAs, and generic
submissions make auto-apply low-yield, and automating LinkedIn gets accounts restricted. You click submit.

## Setup (~10 minutes)

1. **Get your own copy.** On the template repo, click **Use this template → Create a new repository**,
   and make it **private** (it will hold your resume). Then clone it.
2. **Fill in your profile.** Replace `profile/resume.md` with your real resume as text, fill in the
   `<- EDIT` lines in `profile/preferences.md`, and set `schools` under `[tailoring]` in `config.toml`
   (used for alumni search links). Commit and push **before the first run**, or it scores everything
   against the placeholder resume and marks those jobs as seen.
3. **Add repo secrets** (Settings → Secrets and variables → Actions → New repository secret):
   - `ANTHROPIC_API_KEY`: from console.anthropic.com. Without it, scoring falls back to crude keyword matching.
   - `DISCORD_WEBHOOK_URL`: in Discord, Server → channel ⚙️ → Integrations → Webhooks → New → Copy URL.
     (Or `SLACK_WEBHOOK_URL`. Or neither: matches still land in `digests/` in the repo.)
4. **Start it.** Actions tab → enable workflows → *job-radar* → **Run workflow**. After that it runs every 3 hours.
   The first run records the existing ~2k listings and alerts only on the last 14 days, best first.

## Daily loop (≈30 min)

1. Check Discord. For each alert ≥ 75 you want, open its `tailored/` draft (auto-made for ≥ 85, or run
   `python -m jobradar tailor <key>` locally).
2. Apply on the company site with the tailored bullets.
3. Send the outreach note to one engineer and/or the hiring manager (LinkedIn search links are at the top of the draft).
4. Log it: `git pull && python -m jobradar mark <key> applied "msg'd J. Doe"`, then commit `tracker/status.csv`.
5. Weekly: `python -m jobradar tracker` shows your response rate. If it's still near 0 after ~40 targeted
   applications, the problem is your resume or targeting, not volume.

## Commands (run from the repo root after `git pull`)

```
python -m jobradar top --days 7 --min 70     # best recent matches
python -m jobradar show <key>                 # full posting + verdict
python -m jobradar tailor <key>               # tailored edits + outreach -> tailored/
python -m jobradar mark <key> <status> [note] # applied|referred|oa|interview|offer|rejected|ghosted|skip
python -m jobradar tracker                    # pipeline by status + response rate, writes tracker.csv
python -m jobradar stats                      # funnel counts and last runs
python -m jobradar run --dry-run              # local run without alerts
python -m unittest discover tests             # offline tests
```
`<key>` can be any unique fragment, e.g. the job id.

## Tuning (`config.toml`)

- Too many alerts: raise `min_score_to_alert`. Too few: lower it, or loosen `title_include`.
- Hard blockers (e.g. clearance-only roles): add patterns to `drop_patterns`. By default they're only flagged 🚩.
- Sharper judgment: set `scoring.model = "claude-sonnet-5-5"` (costs more).
- Companies you care about that aren't auto-discovered: add their slug to `companies.toml`.
  `python -m jobradar stats` and the Actions log list slugs that didn't resolve.

## Notes

- Don't commit `jobs.db` from your laptop. Actions owns it, and you'd only create merge noise.
  You only commit `tracker/status.csv`, `profile/`, and config.
- Private-repo Actions minutes: each run takes a few minutes, which fits well inside the free tier at 8 runs/day.
- API spend is bounded: at most 150 scores and 5 tailoring drafts per run, on a cheap model by default.
  Check your usage page after the first day.
