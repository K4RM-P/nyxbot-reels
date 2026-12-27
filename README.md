# nyxBOT Reels

The Reels for nyxBOT and the script that keeps Buffer's queue full. Buffer publishes them at 8am, 10am, 12pm, 2pm and 4pm Toronto time.

* `videos/` and `POSTING.json`: the Reels, their order, captions and cover moments
* `waiting/` and `WAITING.json`: Reels that are not posted, with the reason for each
* `SCHEDULED.json`: what has been handed to Buffer, per channel. A Reel in there is never scheduled again on that channel.
* `POSTED.json`: what went out on Instagram before Buffer
* `fill_buffer.py`: fills the queue. `python3 test_fill_buffer.py` tests it without touching Buffer.

## Settings
In Settings, Secrets and variables, Actions:

| Kind | Name | Value |
|---|---|---|
| Secret | `BUFFER_API_KEY` | from https://publish.buffer.com/settings/api, allowed to read the account, read and write posts, and read and write assets |
| Variable | `IG_USERNAME` | the Instagram name |

It runs by itself four times a day. To run it by hand: Actions, Fill Buffer, Run workflow. `check` changes nothing, `once` schedules one Reel, `fill` tops up every channel.
To stop posting: pause the queue in Buffer, and disable the Fill Buffer workflow.
