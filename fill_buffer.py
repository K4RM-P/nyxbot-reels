"""Keeps Buffer's queue full from POSTING.json. Buffer publishes each Reel at its time. Needs only the Python standard library.

fill_buffer.py check   show the connected channels and what would be scheduled; changes nothing
fill_buffer.py once    schedule one Reel on Instagram, ten minutes from now
fill_buffer.py fill    top up every connected channel

Needs: BUFFER_API_KEY (secret), IG_USERNAME, GITHUB_TOKEN, GITHUB_REPOSITORY.
"""
import base64, datetime as dt, json, os, sys, urllib.error, urllib.parse, urllib.request
from zoneinfo import ZoneInfo

ZONE, SLOTS = ZoneInfo("America/Toronto"), (8, 10, 12, 14, 16)
SERVICES = ("instagram", "tiktok", "youtube")
MAX_QUEUE = 10  # Buffer's free plan holds this many scheduled posts per channel
LEAD = dt.timedelta(minutes=20)  # never schedule closer than this
API = os.environ.get("BUFFER_API_URL", "https://api.buffer.com")
UPLOADS = os.environ.get("BUFFER_UPLOAD_URL", "https://uploads.buffer.com/uploads")
GITHUB = os.environ.get("GITHUB_API_URL", "https://api.github.com")
LOG, OLD_LOG, BRANCH = "SCHEDULED.json", "POSTED.json", "main"


class Stop(Exception):
    code = 0


class Refused(Stop):
    """Buffer answered and did not create the post."""


def call(method, url, headers=None, data=None, raw=False):
    req = urllib.request.Request(url, data=data, method=method, headers=headers or {})
    where = urllib.parse.urlsplit(url).netloc + urllib.parse.urlsplit(url).path
    try:
        with urllib.request.urlopen(req, timeout=300) as r:
            body = r.read()
    except urllib.error.HTTPError as e:
        err = Stop(f"{method} {where} answered {e.code}: {e.read().decode('utf-8', 'replace')[:400]}")
        err.code = e.code
        raise err from None
    except OSError as e:
        raise Stop(f"{method} {where} failed: {e}") from None
    return body if raw else json.loads(body)


# GitHub: files are read from and written to the main branch

def repo(path):
    return f"{GITHUB}/repos/{os.environ['GITHUB_REPOSITORY']}/contents/{urllib.parse.quote(path)}"


def gh_head(raw=False):
    return {"Authorization": "Bearer " + os.environ["GITHUB_TOKEN"], "Accept": "application/vnd.github." + ("raw+json" if raw else "json")}


def read_file(path):
    return call("GET", repo(path) + "?ref=" + BRANCH, gh_head(True), raw=True)


class Log:
    def __init__(self):
        try:
            d = call("GET", repo(LOG) + "?ref=" + BRANCH, gh_head())
            self.rows, self.sha = json.loads(base64.b64decode(d["content"])), d["sha"]
        except Stop as e:
            if e.code != 404:
                raise
            self.rows, self.sha = [], None
        self.saved = json.dumps(self.rows)

    def save(self, message):
        if json.dumps(self.rows) == self.saved:
            return
        body = {"message": message, "branch": BRANCH, "content": base64.b64encode((json.dumps(self.rows, indent=1) + "\n").encode()).decode()}
        if self.sha:
            body["sha"] = self.sha
        self.sha = call("PUT", repo(LOG), gh_head(), json.dumps(body).encode())["content"]["sha"]
        self.saved = json.dumps(self.rows)


# Buffer

def key():
    return {"Authorization": "Bearer " + os.environ["BUFFER_API_KEY"].strip()}


def ask(query, **variables):
    d = call("POST", API, {**key(), "Content-Type": "application/json"}, json.dumps({"query": query, "variables": variables}).encode())
    if d.get("errors"):
        raise Stop("Buffer: " + "; ".join(e["message"] for e in d["errors"])[:400])
    return d["data"]


def find_channels():
    """The organization and its usable channels, plus what is wrong with the others."""
    want, found, wrong = os.environ.get("IG_USERNAME", "").lstrip("@").lower(), [], []
    for org in ask("query { account { organizations { id limits { scheduledPosts } } } }")["account"]["organizations"]:
        q = "query($o: OrganizationId!) { channels(input: {organizationId: $o}) { id name service type isDisconnected isLocked isQueuePaused } }"
        for c in ask(q, o=org["id"])["channels"]:
            if c["service"] not in SERVICES:
                continue
            label = f"{c['service']} ({c['name']})"
            if c["service"] == "instagram" and c["name"].lstrip("@").lower() != want:
                wrong.append(f"{label}: IG_USERNAME says {want or 'nothing'}, so this account is left alone.")
            elif c["service"] == "instagram" and c["type"] == "profile":
                wrong.append(f"{label}: a personal account only gets reminders. Switch it to a creator or business account, then reconnect it in Buffer.")
            elif c["isDisconnected"] or c["isLocked"]:
                wrong.append(f"{label}: disconnected or locked. Reconnect it in Buffer.")
            elif c["isQueuePaused"]:
                wrong.append(f"{label}: the queue is paused in Buffer.")
            elif any(x["service"] == c["service"] for x in found):
                wrong.append(f"{label}: a second {c['service']} channel. Only the first one is used.")
            else:
                found.append({**c, "org": org["id"], "room": min(MAX_QUEUE, org["limits"]["scheduledPosts"])})
    return found, wrong


def buffer_posts(channel, status):
    q = """query($i: PostsInput!, $a: String) { posts(first: 50, after: $a, input: $i) {
        pageInfo { hasNextPage endCursor } edges { node { id text dueAt status externalLink error { message } } } } }"""
    where, after, out = {"channelIds": [channel["id"]], "status": status}, None, []
    while True:
        d = ask(q, i={"organizationId": channel["org"], "filter": where}, a=after)["posts"]
        out += [e["node"] for e in d["edges"]]
        if not d["pageInfo"]["hasNextPage"]:
            return out
        after = d["pageInfo"]["endCursor"]


def upload(org, path):
    data, b64 = read_file(path), lambda s: base64.b64encode(s.encode()).decode()
    head = {**key(), "Tus-Resumable": "1.0.0", "Content-Type": "application/offset+octet-stream", "Upload-Length": str(len(data)),
            "Upload-Metadata": f"filename {b64(os.path.basename(path))},organizationId {b64(org)}"}
    return call("POST", UPLOADS, head, data)["id"]


def title(caption):
    """YouTube wants a title of at most 100 characters: the first line of the caption."""
    line = caption.split("\n")[0].replace("<", "").replace(">", "").strip()
    return line if len(line) <= 95 else line[:94].rsplit(" ", 1)[0] + "…"


def post_input(channel, reel, due, asset):
    ai, service = bool(reel["ai_voice"]), channel["service"]
    extra = {"instagram": {"type": "reel", "shouldShareToFeed": True, "isAiGenerated": ai},
             "tiktok": {"isAiGenerated": ai},
             "youtube": {"type": "short", "title": title(reel["caption"]), "categoryId": "24", "isAiGenerated": ai}}[service]
    video = {"id": asset}
    if service != "youtube":  # YouTube does not take a cover moment
        video["metadata"] = {"thumbnailOffset": reel["cover_ms"]}
    return {"channelId": channel["id"], "text": reel["caption"], "schedulingType": "automatic", "mode": "customScheduled",
            "dueAt": due, "assets": [{"video": video}], "metadata": {service: extra}, "needsApproval": False}


def create(channel, reel, due, asset):
    q = """mutation($i: CreatePostInput!) { createPost(input: $i) {
        ... on PostActionSuccess { post { id } } ... on MutationError { message } } }"""
    d = ask(q, i=post_input(channel, reel, due, asset))["createPost"]
    if not d.get("post"):
        raise Refused(f"Buffer refused {reel['id']}: {d.get('message')}")
    return d["post"]["id"]


# Planning

def stamp(when):
    return when.astimezone(dt.timezone.utc).strftime("%Y-%m-%dT%H:%M:%S.000Z")


def moment(text):
    return dt.datetime.fromisoformat(text.replace("Z", "+00:00"))


def free_slots(now, taken, count):
    """The next free posting times on the Toronto clock."""
    taken, out, day = {moment(t) for t in taken}, [], now.astimezone(ZONE).date()
    while len(out) < count:
        for h in SLOTS:
            slot = dt.datetime(day.year, day.month, day.day, h, tzinfo=ZONE)
            if slot >= now + LEAD and slot not in taken and len(out) < count:
                out.append(slot)
        day += dt.timedelta(days=1)
    return out


def settle(log, channel, now, problems):
    """Match the log with what Buffer really has. Returns the posts still waiting in Buffer."""
    waiting = buffer_posts(channel, ["scheduled", "sending"])
    mine = [r for r in log.rows if r["service"] == channel["service"]]
    active = [r for r in mine if r["status"] in ("creating", "scheduled")]
    # No date filter: Buffer's startDate hid a post that had just gone out.
    seen = waiting + (buffer_posts(channel, ["sent", "error", "draft", "needs_approval"]) if active else [])
    for r in active:
        if r["status"] == "creating":  # a run died before it heard back
            hit = next((p for p in seen if p["dueAt"] and moment(p["dueAt"]) == moment(r["due"])), None)
            if not hit:
                log.rows.remove(r)
                continue
            r.update(status="scheduled", post=hit["id"])
        p = next((p for p in seen if p["id"] == r["post"]), None)
        if not p or p["status"] not in ("scheduled", "sending", "sent", "error"):
            print(f"{channel['service']}: {r['id']} is {'a ' + p['status'] if p else 'missing'} in Buffer (post {r['post']}). It is not scheduled again.")
        if p and p["status"] == "sent":
            r["status"] = "sent"
            print(f"{channel['service']}: published {r['id']} {p.get('externalLink') or ''}")
        elif p and p["status"] == "error":
            r["status"] = "failed"
            problems.append(f"{channel['service']}: {r['id']} was not published: {(p['error'] or {}).get('message')}. To try again, delete its entry in {LOG}.")
    return waiting


def plan(posting, log, old, channel, waiting, now, mode):
    service = channel["service"]
    used = {r["id"] for r in log.rows if r["service"] == service} | ({r["id"] for r in old} if service == "instagram" else set())
    left = [r for r in sorted(posting, key=lambda r: r["order"]) if r["id"] not in used]
    room = max(0, channel["room"] - len(waiting))
    if mode == "once":
        soon = (now + dt.timedelta(minutes=10)).replace(second=0, microsecond=0)
        return list(zip(left[:min(1, room)], [soon])), len(left)
    taken = [p["dueAt"] for p in waiting if p["dueAt"]]
    return list(zip(left, free_slots(now, taken, min(room, len(left))))), len(left)


def schedule(log, channel, todo, assets):
    """Write the plan down first, then create the posts, so a run that dies cannot cause a double post."""
    service, rows = channel["service"], []
    for reel, due in todo:
        rows.append(dict(id=reel["id"], service=service, due=stamp(due), status="creating", post=None))
    log.rows += rows
    log.save(f"Queue: {len(rows)} for {service}")
    try:
        for i, ((reel, due), row) in enumerate(zip(todo, rows)):
            sent = False
            try:
                if reel["id"] not in assets:
                    assets[reel["id"]] = upload(channel["org"], reel["video"])
                sent = True
                row["post"] = create(channel, reel, row["due"], assets[reel["id"]])
            except BaseException as e:
                # Keep "creating" only if Buffer may have made the post without us hearing back.
                keep = i + 1 if sent and not isinstance(e, Refused) else i
                for r in rows[keep:]:
                    log.rows.remove(r)
                raise
            row["status"] = "scheduled"
            print(f"  {due.astimezone(ZONE):%a %d %b %H:%M}  {reel['id']}")
    finally:
        log.save(f"Queue: {service} updated")


def main(mode, now=None):
    now = now or dt.datetime.now(dt.timezone.utc)
    if not os.environ.get("BUFFER_API_KEY", "").strip():
        raise Stop("Add the secret BUFFER_API_KEY first (see README.md).")
    channels, problems = find_channels()
    log, posting = Log(), json.loads(read_file("POSTING.json"))
    old = json.loads(read_file(OLD_LOG))
    if mode == "once":
        channels = [c for c in channels if c["service"] == "instagram"]
    if not channels:
        raise Stop("No usable channel in Buffer. " + " ".join(problems))
    assets = {}
    for c in channels:
        try:
            waiting = settle(log, c, now, problems)
            todo, left = plan(posting, log, old, c, waiting, now, mode)
            print(f"{c['service']} ({c['name']}): {len(waiting)} waiting in Buffer, {left} not scheduled yet, adding {len(todo)}")
            if mode == "check":
                for reel, due in todo:
                    print(f"  {due.astimezone(ZONE):%a %d %b %H:%M}  {reel['id']}{'  (AI label)' if reel['ai_voice'] else ''}")
            elif todo:
                schedule(log, c, todo, assets)
            else:
                log.save(f"Queue: {c['service']} updated")
        except Stop as e:
            problems.append(f"{c['service']}: {e}")
    if mode == "check":
        print("Nothing was changed.")
    if problems:
        raise Stop("\n".join(problems))


if __name__ == "__main__":
    try:
        main(sys.argv[1])
    except Stop as e:
        sys.exit(f"Needs attention: {e}")
