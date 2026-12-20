# Bulk TikTok Profiles Tracker👤👤👤👤

An OpenCode / agent skill that tracks public TikTok profiles in bulk with the [Datapal API](https://datapal.dev).

Give your agent 15 profiles once. Every day it tells you, for each profile:

- **Followers gained/lost** since the previous snapshot
- **Likes gained** on that profile's latest video since the previous snapshot

No HTML scraping, no dependencies (Python 3.9+ standard library only).

---

## The prompt

```text
track this tiktok profiles:
@khaby.lame
@charlidamelio
@mrbeast
@nasa
@natgeo
@gymshark
@chipotle
@duolingo
@selenagomez
@nike
@fentybeauty
@redbull
@netflix
@nytimes
@roblox
```

That's all you say. The agent runs `scripts/track.py`, which makes two batched API calls and saves a snapshot. Run the same command the next day and it compares against the previous snapshot.

## Day 1

First run saves the baseline (followers and latest-video likes for all 15 profiles):

**TikTok Daily Report — 2026-12-20**

**15 profiles** · Baseline snapshot saved. Run the same command again tomorrow to see followers gained/lost and likes gained on each profile's latest video.

| Profile | Followers | Gained/Lost | Last video | Likes | Likes gained |
|---|---:|---:|---|---:|---:|
| [@khaby.lame](https://www.tiktok.com/@khaby.lame) | 162,943,477 | — | [Less explaining. More creating. Try @adobef…](https://www.tiktok.com/@khaby.lame/video/7715566325514489118) | 100,300 | — |
| [@charlidamelio](https://www.tiktok.com/@charlidamelio) | 160,849,371 | — | [@Gemma Huck](https://www.tiktok.com/@charlidamelio/video/7721077586360569102) | 18,900 | — |
| [@mrbeast](https://www.tiktok.com/@mrbeast) | 150,567,927 | — | [How do you pronounce the last one 😭 BEAST G…](https://www.tiktok.com/@mrbeast/video/7720003025216998670) | 665,600 | — |
| [@selenagomez](https://www.tiktok.com/@selenagomez) | 58,603,067 | — | [😎 thanks for having me!!](https://www.tiktok.com/@selenagomez/video/7710102395228867853) | 568,000 | — |
| [@gymshark](https://www.tiktok.com/@gymshark) | 6,792,106 | — | [show up everyday. #mindset #cbum #cbumedit…](https://www.tiktok.com/@gymshark/video/7720721475501608214) | 2,763 | — |
| [@chipotle](https://www.tiktok.com/@chipotle) | 3,000,882 | — | [Video](https://www.tiktok.com/@chipotle/photo/7720767609674779918) | 17,300 | — |
| [@duolingo](https://www.tiktok.com/@duolingo) | 18,739,307 | — | [DUOSDAY. IS. HERE. go see Marvel Studios #A…](https://www.tiktok.com/@duolingo/video/7720725787279740190) | 3,177 | — |
| [@nike](https://www.tiktok.com/@nike) | 9,536,829 | — | [Remote roads. Freezing temperatures. No gua…](https://www.tiktok.com/@nike/video/7721030084617866509) | 499 | — |
| [@fentybeauty](https://www.tiktok.com/@fentybeauty) | 3,671,945 | — | [Swipe to sparkle ✨ Dot to play 🩷 Shake up y…](https://www.tiktok.com/@fentybeauty/video/7721079456122637599) | 380 | — |
| [@redbull](https://www.tiktok.com/@redbull) | 24,482,613 | — | [when the runway doesn’t sit still 😳 ✈️: Dar…](https://www.tiktok.com/@redbull/video/7719833203053235478) | 411 | — |
| [@netflix](https://www.tiktok.com/@netflix) | 54,612,670 | — | [well she *did* ask… #UnaccustomedEarthNetfl…](https://www.tiktok.com/@netflix/video/7720686112884280590) | 936 | — |
| [@roblox](https://www.tiktok.com/@roblox) | 35,933,070 | — | [Go from the RIVALS lobby to the ENC27 Final…](https://www.tiktok.com/@roblox/photo/7721062729645083917) | 2,268 | — |
| [@nasa](https://www.tiktok.com/@nasa) | 2,727,957 | — | [NASA is closing out 2026 with plenty to cel…](https://www.tiktok.com/@nasa/video/7720719284049022221) | 13,600 | — |
| [@natgeo](https://www.tiktok.com/@natgeo) | 9,740,202 | — | [El Niño is a recurring climate phenomenon t…](https://www.tiktok.com/@natgeo/video/7721019892278807821) | 131 | — |
| [@nytimes](https://www.tiktok.com/@nytimes) | 4,042,823 | — | [“Dune: Part Three” director Denis Villeneuv…](https://www.tiktok.com/@nytimes/video/7720726256181873934) | 282 | — |

## Day 2: followers and likes gained

Next run compares each profile with the previous snapshot:

**TikTok Daily Report: 2026-12-20**

Compared with 2026-12-20 · **15 profiles** · followers **+227** overall (+15 min difference for the test)

| Profile                                                 | Followers   | Gained/Lost | Last video                                                                                                     | Likes   | Likes gained |
| ------------------------------------------------------- | ----------: | ----------: | -------------------------------------------------------------------------------------------------------------- | ------: | -----------: |
| [@khaby.lame](https://www.tiktok.com/@khaby.lame)       | 162,943,479 | +2          | [Less explaining. More creating. Try @adobef…](https://www.tiktok.com/@khaby.lame/video/7715566325514489118)   | 100,300 | 0            |
| [@charlidamelio](https://www.tiktok.com/@charlidamelio) | 160,849,523 | +152        | [@Gemma Huck](https://www.tiktok.com/@charlidamelio/video/7721077586360569102)                                 | 19,020  | +120         |
| [@mrbeast](https://www.tiktok.com/@mrbeast)             | 150,567,962 | +35         | [How do you pronounce the last one 😭 BEAST G…](https://www.tiktok.com/@mrbeast/video/7720003025216998670)     | 665,700 | +100         |
| [@selenagomez](https://www.tiktok.com/@selenagomez)     | 58,603,066  | -1          | [😎 thanks for having me!!](https://www.tiktok.com/@selenagomez/video/7710102395228867853)                     | 568,000 | 0            |
| [@gymshark](https://www.tiktok.com/@gymshark)           | 6,792,106   | 0           | [show up everyday. #mindset #cbum #cbumedit…](https://www.tiktok.com/@gymshark/video/7720721475501608214)      | 2,763   | 0            |
| [@chipotle](https://www.tiktok.com/@chipotle)           | 3,000,883   | +1          | [Video](https://www.tiktok.com/@chipotle/photo/7720767609674779918)                                            | 17,300  | 0            |
| [@duolingo](https://www.tiktok.com/@duolingo)           | 18,739,307  | 0           | [DUOSDAY. IS. HERE. go see Marvel Studios #A…](https://www.tiktok.com/@duolingo/video/7720725787279740190)     | 3,177   | 0            |
| [@nike](https://www.tiktok.com/@nike)                   | 9,536,830   | +1          | [Remote roads. Freezing temperatures. No gua…](https://www.tiktok.com/@nike/video/7721030084617866509)         | 499     | 0            |
| [@fentybeauty](https://www.tiktok.com/@fentybeauty)     | 3,671,945   | 0           | [Swipe to sparkle ✨ Dot to play 🩷 Shake up y…](https://www.tiktok.com/@fentybeauty/video/7721079456122637599) | 380     | 0            |
| [@redbull](https://www.tiktok.com/@redbull)             | 24,482,625  | +12         | [when the runway doesn’t sit still 😳 ✈️: Dar…](https://www.tiktok.com/@redbull/video/7719833203053235478)     | 439     | +28          |
| [@netflix](https://www.tiktok.com/@netflix)             | 54,612,674  | +4          | [well she *did* ask… #UnaccustomedEarthNetfl…](https://www.tiktok.com/@netflix/video/7720686112884280590)      | 976     | +40          |
| [@roblox](https://www.tiktok.com/@roblox)               | 35,933,087  | +17         | [Go from the RIVALS lobby to the ENC27 Final…](https://www.tiktok.com/@roblox/photo/7721062729645083917)       | 2,269   | +1           |
| [@nasa](https://www.tiktok.com/@nasa)                   | 2,727,962   | +5          | [NASA is closing out 2026 with plenty to cel…](https://www.tiktok.com/@nasa/video/7720719284049022221)         | 13,600  | 0            |
| [@natgeo](https://www.tiktok.com/@natgeo)               | 9,740,201   | -1          | [El Niño is a recurring climate phenomenon t…](https://www.tiktok.com/@natgeo/video/7721019892278807821)       | 131     | 0            |
| [@nytimes](https://www.tiktok.com/@nytimes)             | 4,042,823   | 0           | [“Dune: Part Three” director Denis Villeneuv…](https://www.tiktok.com/@nytimes/video/7720726256181873934)      | 284     | +2           |

How to read the columns: **Gained/Lost** is followers today minus the previous snapshot. **Likes gained** is likes on the same latest video since the previous snapshot. If the profile posted a new latest video, the cell says `new video` instead of a number. A baseline run (or a profile with no previous video) shows `—`.

## The two calls behind it

For the whole list, the tracker makes **one batched** `POST` **per endpoint**:

### 1. `POST /v1/tiktok/profiles/info`

Follower count for each profile.

```http
POST https://api.datapal.dev/v1/tiktok/profiles/info
Authorization: Bearer $DATAPAL_API_KEY
Content-Type: application/json

[
  {"username": "khaby.lame"},
  {"username": "charlidamelio"},
  {"username": "mrbeast"},
  {"username": "nasa"},
  {"username": "natgeo"},
  {"username": "gymshark"},
  {"username": "chipotle"},
  ...
]
```

Returns one item per input:

```json
{
  "status": "completed",
  "batch_id": "…",
  "items": [
    {
      "index": 0,
      "input": {"username": "khaby.lame"},
      "status": "ok",
      "data": {
        "username": "khaby.lame",
        "url": "https://www.tiktok.com/@khaby.lame",
        "stats": {"followerCount": 162943479}
      }
    },
    {
      "index": 1,
      "input": {"username": "charlidamelio"},
      "status": "error",
      "error": {"code": "not_found", "message": "Page Not Found"}
    }
  ]
}
```

### 2. `POST /v1/tiktok/profiles/videos`

Latest video for each profile ( default is `tab=latest`, `pages=1, so query params are not necessary`).

```http
POST https://api.datapal.dev/v1/tiktok/profiles/videos
Authorization: Bearer $DATAPAL_API_KEY
Content-Type: application/json

[
  {"username": "khaby.lame"},
  {"username": "charlidamelio"},
  {"username": "mrbeast"},
  {"username": "nasa"},
  {"username": "natgeo"},
  {"username": "gymshark"},
  {"username": "chipotle"},
  ...
]
```

Returns the latest videos, newest first:

```json
{
  "status": "completed",
  "batch_id": "…",
  "items": [
    {
      "index": 0,
      "input": {"username": "khaby.lame", "tab": "latest", "pages": 1},
      "status": "ok",
      "data": {
        "videos": [
          {
            "videoId": "7715566325514489118",
            "url": "https://www.tiktok.com/@khaby.lame/video/7715566325514489118",
            "description": "Less explaining. More creating. Try @adobe…",
            "createdAt": "2026-12-18T…",
            "stats": {"likeCount": 100300}
          }
        ]
      }
    }
  ]
}
```

## Setup

```bash
export DATAPAL_API_KEY=...   # create one at https://datapal.dev/dashboard/keys

python3 scripts/track.py track \
  @khaby.lame @charlidamelio @mrbeast @nasa @natgeo @gymshark @chipotle @duolingo \
  @selenagomez @nike @fentybeauty @redbull @netflix @nytimes @roblox \
  --data-dir .tiktok-tracker
```

- Python 3.9+ only, no `pip install`.
- Accepts `name`, `@name`, TikTok profile/video URLs, a list file (see [`examples/profiles.txt`](examples/profiles.txt)), or `-` for stdin.
- Snapshots live in `<data-dir>/tracker.sqlite3`. The report is printed to stdout and saved to `<data-dir>/reports/run-NNNN.md`.
- `--dry-run` previews the profiles and the two calls without a key or network.
- `DATAPAL_API_URL` overrides the API base URL (default `https://api.datapal.dev`).
- The API key is read from `DATAPAL_API_KEY` only and is never written to the database, reports, or error messages.
- Handles that look like filenames (e.g. `user.txt`) are treated as list files; prefix them with `@` (`@user.txt`) to force a handle.

## Day-to-day

- Run the same command with the same `--data-dir` every day (cron, GitHub Actions, or a reminder).
- A profile the API can't find shows `error (not_found)` and is listed under `## Failures`; the other profiles still update.
- If the videos call fails, follower counts are still saved and latest-video likes appear on the next successful run.
- Full captured reports: [`examples/sample-reports/day-1-baseline.md`](examples/sample-reports/day-1-baseline.md) and [`examples/sample-reports/day-2.md`](examples/sample-reports/day-2.md). Both were captured from a live Datapal API run on 2026-12-20.

## Using it as a skill

Copy this folder into your agent's skills directory so it can load [`SKILL.md`](SKILL.md). The skill tells the agent how to parse the prompt, run the tracker, and summarize the daily report.

## Files

- [`SKILL.md`](SKILL.md) — agent instructions
- [`scripts/track.py`](scripts/track.py) — tracker and report renderer
- [`examples/profiles.txt`](examples/profiles.txt) — the 15 profiles
- [`examples/prompt-15-profiles.txt`](examples/prompt-15-profiles.txt) — the prompt above
- [`examples/sample-reports/`](examples/sample-reports/) — captured day 1 and day 2 reports
- [`tests/test_tracker.py`](tests/test_tracker.py) — offline tests (`python3 -m unittest discover -s tests`)

## Contributing

Contributions are welcome: bug reports, ideas and pull requests.

1. Open an issue first for anything bigger than a small fix, so we can agree on the approach.
2. Fork the repo and create a branch from `main`.
3. Keep it dependency-free (Python 3.9+ standard library only).
4. Add or update tests in [`tests/test_tracker.py`](tests/test_tracker.py) and make sure they pass offline:
   ```bash
    python3 -m unittest discover -s tests
   ```
5. Open a pull request describing what changed and why.

Never commit API keys, snapshots (`.tiktok-tracker/`) or real reports with private data.

## Notes

- Public profiles only. Data comes from the Datapal API, not HTML scraping.
- Tested live on 2026-12-20: 15 profiles in one info batch + one videos batch, report in ~16–17 seconds.
