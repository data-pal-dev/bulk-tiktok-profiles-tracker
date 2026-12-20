---

## name: bulk-tiktok-profiles-tracker
description: >-
  Track TikTok profiles in bulk with the Datapal API. Each day it reports how
  many followers every profile gained or lost, plus how many likes each
  profile's latest video gained since the previous snapshot. Use when the user
  asks to track, monitor, compare, or get daily updates on public TikTok
  profiles or creators.

# Bulk TikTok Profiles Tracker

Give the agent TikTok profiles once. Every day it reports, for each profile:

- **Followers gained/lost** since the previous snapshot
- **Likes gained** on that profile's latest video since the previous snapshot

Python 3.9+ standard library only. No HTML scraping; it uses the Datapal API.

## Setup

- `DATAPAL_API_KEY` must be exported in the shell. If it is missing, ask the user to export it (create one at https://datapal.dev/dashboard/keys). Never ask for the key in chat, and never print or log it.
- `DATAPAL_API_URL` overrides the API base URL (default `https://api.datapal.dev`).
- History lives in `--data-dir` (default `.tiktok-tracker`). Always reuse the same data directory so daily deltas work.

## Workflow

1. **Parse the profiles** from the user's message. Keep their order. Accept `name`, `@name`, `https://www.tiktok.com/@name` (profile or video URLs), or a list file. Strip prose and punctuation.
2. **Run the tracker** with `$SKILL_DIR` set to this skill's folder:
   ```bash
    python3 "$SKILL_DIR/scripts/track.py" track @khaby.lame @charlidamelio ... --data-dir .tiktok-tracker
   ```

    Or pass a list file: `python3 "$SKILL_DIR/scripts/track.py" track profiles.txt`.
    Use `--dry-run` to preview the profiles and the two batch calls without a key or network.
3. **Read stdout and reply briefly**:
   - **First run:** say the baseline is saved for N profiles and that tomorrow's run will show followers gained/lost and likes gained on each latest video.
   - **Later runs:** summarize the biggest follower gains/losses and the latest videos with the most likes gained. Mention any `new video` rows and any missing profiles.
   - Point to the saved report if useful. Do not paste huge raw output.
4. **Daily use:** run the same command against the same `--data-dir` each day. The script does not schedule itself; offer a daily reminder, cron entry, or GitHub Actions workflow if the user wants automation.

## What it calls

Two batched calls to the Datapal API for the whole list:

1. `POST /v1/tiktok/profiles/info` — follower count per profile
2. `POST /v1/tiktok/profiles/videos` with `tab=latest`, `pages=1` — latest video and its likes per profile

If a batch is still running, it polls `GET /v1/batches/{batch_id}`. It never re-sends a POST.

## Report columns

`Profile | Followers | Gained/Lost | Last video | Likes | Likes gained`

- **Followers** — current follower count.
- **Gained/Lost** — followers today minus the previous snapshot (`+125`, `-60`, `0`).
- **Last video** — newest video on the profile's latest feed.
- **Likes** — current likes on that video.
- **Likes gained** — likes on the same video since the previous snapshot (`+220`). Shows `new video` if the latest video changed, and `—` on a baseline or when no previous video was saved.

The report prints to stdout and is saved under `<data-dir>/reports/run-NNNN.md`.

## Errors

| Symptom | What to do |
|---|---|
| Missing `DATAPAL_API_KEY` (exit 2) | Ask the user to export it in their shell. Never ask for the key in chat. |
| `unauthorized` (exit 1) | Key is invalid for that API URL. Ask the user to check it. Do not retry automatically. |
| Network or `poll_timeout` (exit 1) | Check connectivity and retry later. On `poll_timeout`, do not re-send the POST; poll `GET /v1/batches/{batch_id}` instead. |
| Profile shows `error (not_found)` | That handle was not found. Other profiles still update; confirm the handle with the user and update the list. |
| `videos unavailable` | Follower counts are saved; latest-video likes appear on the next successful run. |
| Invalid input (exit 2) | Fix the listed handle or file. Short `vm.tiktok.com` links must be resolved to the `@username` first. |

## Files

- `scripts/track.py` — the tracker and report renderer.
- `examples/profiles.txt`, `examples/prompt-15-profiles.txt` — 15-profile demo list and prompt.
- `examples/sample-reports/` — captured baseline and daily reports.
- `README.md` — prompt, daily output and the two API calls.
- `tests/test_tracker.py` — offline tests (`python3 -m unittest discover -s tests`).
