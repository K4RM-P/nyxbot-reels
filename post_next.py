"""Posts the next Reel from POSTING.json to Instagram. Runs on GitHub Actions, needs only the Python standard library.

post_next.py check      let Instagram load the next Reel, but do not publish it
post_next.py once       post the next Reel now
post_next.py schedule   post the next Reel if the current time slot is still empty

Needs: IG_ACCESS_TOKEN (secret), IG_USERNAME, GITHUB_TOKEN, GITHUB_REPOSITORY. The repository must be public, because
Instagram fetches the video from its link.
"""
import base64, datetime as dt, json, os, sys, time, urllib.error, urllib.parse, urllib.request
from zoneinfo import ZoneInfo

ZONE, SLOTS, SLOT_OPEN = ZoneInfo("America/Toronto"), (8, 10, 12, 14, 16), dt.timedelta(minutes=110)
# Tokens from "API setup with Unified login" work on the first address, tokens from "Instagram login" on the second.
UNIFIED = os.environ.get("UNIFIED_URL", "https://graph.facebook.com/v27.0")
INSTAGRAM = os.environ.get("INSTAGRAM_URL", "https://graph.instagram.com/v27.0")
GRAPH = UNIFIED  # account() picks the right one
RAW = os.environ.get("RAW_URL", "https://raw.githubusercontent.com")
GITHUB = os.environ.get("GITHUB_API_URL", "https://api.github.com")
POLL = float(os.environ.get("POLL_SECONDS", "20"))
LOG, BRANCH = "POSTED.json", "main"


class Stop(Exception):
    pass


def call(method, url, headers=None, data=None, raw=False):
    req = urllib.request.Request(url, data=data, method=method, headers=headers or {})
    try:
        with urllib.request.urlopen(req, timeout=300) as r:
            body = r.read()
    except urllib.error.HTTPError as e:
        text = e.read().decode("utf-8", "replace")[:500]
        err = Stop(f"{method} {urllib.parse.urlsplit(url).path} answered {e.code}: {text}")
        err.code = e.code
        raise err from None
    return body if raw else json.loads(body)


def graph(method, path, **params):
    head = {"Authorization": "Bearer " + os.environ["IG_ACCESS_TOKEN"]}
    q = urllib.parse.urlencode(params)
    if method == "GET":
        return call("GET", f"{GRAPH}/{path}?{q}", head)
    return call("POST", f"{GRAPH}/{path}", head, q.encode())


def repo(path):
    return f"{GITHUB}/repos/{os.environ['GITHUB_REPOSITORY']}/contents/{urllib.parse.quote(path)}"


def gh_head(raw=False):
    kind = "application/vnd.github.raw+json" if raw else "application/vnd.github+json"
    return {"Authorization": "Bearer " + os.environ["GITHUB_TOKEN"], "Accept": kind}


def read_file(path):
    return call("GET", repo(path) + "?ref=" + BRANCH, gh_head(True), raw=True)


def read_log():
    try:
        d = call("GET", repo(LOG) + "?ref=" + BRANCH, gh_head())
    except Stop as e:
        if getattr(e, "code", 0) == 404:
            return [], None
        raise
    return json.loads(base64.b64decode(d["content"])), d["sha"]


def write_log(log, sha, message):
    body = {"message": message, "branch": BRANCH, "content": base64.b64encode((json.dumps(log, indent=1) + "\n").encode()).decode()}
    if sha:
        body["sha"] = sha
    return call("PUT", repo(LOG), gh_head(), json.dumps(body).encode())["content"]["sha"]


def account():
    want = os.environ.get("IG_USERNAME", "").lstrip("@").lower()
    if not want:
        raise Stop("Set the IG_USERNAME variable to the Instagram name to post to.")
    global GRAPH
    found, errors = {}, []
    for GRAPH, path, fields in ((UNIFIED, "me/assigned_instagram_accounts", "id,username"), (INSTAGRAM, "me", "user_id,username")):
        try:
            d = graph("GET", path, fields=fields)
        except Stop as e:
            errors.append(str(e))
            continue
        for a in d["data"] if "data" in d else [d]:
            found[a["username"].lower()] = a.get("user_id") or a["id"]
        if want in found:
            return found[want], want
    if found:
        raise Stop(f"The access token reaches @{', @'.join(sorted(found))}, but IG_USERNAME says @{want}.")
    raise Stop("The access token was not accepted. " + " | ".join(errors))


def link(reel):
    url = f"{RAW}/{os.environ['GITHUB_REPOSITORY']}/{BRANCH}/{urllib.parse.quote(reel['video'])}"
    try:
        with urllib.request.urlopen(urllib.request.Request(url, method="HEAD"), timeout=60):
            return url
    except urllib.error.HTTPError as e:
        raise Stop(f"Instagram could not open the video link ({e.code}). Is the repository public?") from None


def open_slot(now):
    """The time slot we are in, or None."""
    past = [s for s in (now.replace(hour=h, minute=0, second=0, microsecond=0) for h in SLOTS) if s <= now]
    return past[-1] if past and now - past[-1] < SLOT_OPEN else None


def next_reel(posting, log):
    used = {x["id"] for x in log}
    return next((r for r in sorted(posting, key=lambda r: r["order"]) if r["id"] not in used), None)


def wait_until_ready(container):
    for _ in range(45):
        s = graph("GET", container, fields="status_code,status")
        if s["status_code"] in ("FINISHED", "PUBLISHED"):
            return s["status_code"]
        if s["status_code"] in ("ERROR", "EXPIRED"):
            raise Stop(f"Instagram could not process the video: {s.get('status')}")
        time.sleep(POLL)
    raise Stop("Instagram is still processing the video. Nothing was posted.")


def now_text():
    return dt.datetime.now(dt.timezone.utc).isoformat(timespec="seconds")


def settle(log, sha):
    """A run that died while publishing leaves 'publishing' behind. Ask Instagram what happened, so nothing goes out twice."""
    last = log[-1] if log else None
    if not last or last["status"] != "publishing":
        return log, sha
    code = graph("GET", last["container"], fields="status_code")["status_code"]
    if code == "PUBLISHED":
        last["status"] = "posted"
    elif code in ("ERROR", "EXPIRED"):
        log = log[:-1]
    else:
        raise Stop(f"{last['id']} is half way through publishing ({code}). Check Instagram, then set its status in {LOG} to posted, or delete its entry to post it again.")
    return log, write_log(log, sha, f"Reel log: settle {last['id']}")


def load(ig, reel):
    """Hand the video to Instagram. Nothing is public until media_publish."""
    options = dict(media_type="REELS", video_url=link(reel), caption=reel["caption"], thumb_offset=reel["cover_ms"], share_to_feed="true")
    if reel["ai_voice"]:
        options["is_ai_generated"] = "true"
    container = graph("POST", f"{ig}/media", **options)["id"]
    wait_until_ready(container)
    return container


def post(ig, reel, log, sha):
    container = load(ig, reel)
    entry = dict(id=reel["id"], order=reel["order"], status="publishing", container=container, at=now_text())
    log = log + [entry]
    sha = write_log(log, sha, f"Reel log: publishing {reel['id']}")
    entry["media_id"] = graph("POST", f"{ig}/media_publish", creation_id=container)["id"]
    entry.update(status="posted", at=now_text())
    write_log(log, sha, f"Reel log: posted {reel['id']}")
    print(f"Posted {reel['id']}.")


def main(mode, now=None):
    now = now or dt.datetime.now(ZONE)
    slot = open_slot(now)
    if mode == "schedule" and not slot:
        return print("No time slot is open now.")
    if mode == "schedule" and f"{now:%Y-%m-%d}" < os.environ.get("START_DATE", ""):
        return print(f"The schedule starts on {os.environ['START_DATE']}.")
    log, sha = read_log()
    if mode == "schedule" and any(dt.datetime.fromisoformat(x["at"]) >= slot for x in log if x["status"] == "posted"):
        return print(f"The {slot:%H:%M} slot is already filled.")
    posting = json.loads(read_file("POSTING.json"))
    ig, name = account()
    if mode == "check":
        used, reel = {x["id"] for x in log}, next_reel(posting, log)
        print(f"Account: @{name}\nPosted so far: {len(log)}\nLeft to post: {sum(r['id'] not in used for r in posting)}\nNext: {reel['id'] if reel else 'nothing'}")
        if reel:
            load(ig, reel)
            print(f"Instagram accepted the video.\nCaption:\n{reel['caption']}")
        return print("Nothing was published.")
    log, sha = settle(log, sha)
    reel = next_reel(posting, log)
    if not reel:
        return print("Nothing left to post.")
    post(ig, reel, log, sha)


if __name__ == "__main__":
    try:
        main(sys.argv[1])
    except Stop as e:
        sys.exit(f"Stopped: {e}")
