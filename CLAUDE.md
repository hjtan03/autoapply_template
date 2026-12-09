# Instructions for AI assistants helping someone set up job-radar

The user wants to get this repo running for their own job search. README.md is the source of truth:
walk them through **Setup steps 1–6 in order**, then the optional **Autofill setup**. Do the parts you can,
and give exact clicks for the parts only they can do.

## Things only the user can do (guide, don't attempt)
- Click **Use this template** and create their **private** repo.
- Anthropic Console: add billing credit, set a monthly spend limit, create the API key.
- Discord: create the server/channel and webhook.
- GitHub Settings → Secrets: paste `ANTHROPIC_API_KEY` and `DISCORD_WEBHOOK_URL`.
- Sign in to Simplify, and paste their resume text.

## Rules
- **Never write secrets (API key, webhook URL) into any file, commit, or command history.** They go only
  into GitHub repo secrets, or a shell `export` for local `tailor` runs.
- Profile before first run: `profile/resume.md`, `profile/preferences.md` (every `<- EDIT` line) and
  `[tailoring].schools` in `config.toml` must be filled in and pushed **before** the first workflow run.
- Help write `resume.md` only from the user's actual resume. Never invent experience, metrics or skills.
- Don't commit `jobs.db`, `digests/` or `tailored/` from the user's machine. GitHub Actions owns them.
- Git order: commit → `git pull --rebase` → push. Actions commits every run, so pushes otherwise get rejected.
- Use `python -m pip`, not bare `pip`. Python must be 3.11+ (`tomllib`).
- After the first run, have the user paste the *Run radar* log and check it against README step 6.
- Use README → Troubleshooting before guessing at fixes.

## Repo map
- `jobradar/pipeline.py`: the run (fetch → filter → score → alert → tailor). `sources.py`: Simplify + ATS APIs.
  `filters.py`: title/location/YoE rules. `scorer.py` / `tailor.py`: Claude prompts. `notify.py`: Discord/Slack/digests.
- `jobradar/__main__.py`: CLI (`top`, `show`, `tailor`, `open`, `mark`, `tracker`, `stats`, `run`).
- `jobradar/autofill.py`: Playwright + Simplify Copilot autofill (optional, local only).
- `config.toml`: all tuning. `companies.toml`: extra company boards. `.github/workflows/radar.yml`: schedule.
- Tests: `python -m unittest discover tests` (offline).
