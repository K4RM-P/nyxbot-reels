# nyxBOT Reels

The Reels for nyxBOT's Instagram, and the schedule that posts them: 8am, 10am, 12pm, 2pm and 4pm Toronto time.

* `videos/`: the Reels the schedule posts
* `waiting/` and `WAITING.json`: Reels the schedule does not post, with the reason for each
* `POSTING.json`: posting order, captions and cover moments
* `POSTED.json`: what has gone out. A Reel in there is never posted again.
* `post_next.py`: posts the next one. `python3 test_post_next.py` tests it without touching Instagram.

## Settings
In Settings, Secrets and variables, Actions:

| Kind | Name | Value |
|---|---|---|
| Secret | `IG_ACCESS_TOKEN` | the Instagram access token, valid for 60 days |
| Variable | `IG_USERNAME` | the Instagram name |
| Variable | `POSTING` | `on` to run the schedule, `off` to pause |

To try it: Actions, Post Reels, Run workflow. `check` publishes nothing, `once` posts one Reel.
