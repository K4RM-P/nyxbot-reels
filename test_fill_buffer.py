"""python3 test_fill_buffer.py : runs the queue script against a stand-in for Buffer and GitHub. Nothing leaves this machine."""
import base64, contextlib, datetime as dt, io, json, os, threading, unittest, urllib.parse
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

KEY = "secret-key"
NOW = dt.datetime(2027, 1, 5, 14, 30, tzinfo=dt.timezone.utc)  # 9:30 in Toronto


class Fake(BaseHTTPRequestHandler):
    def log_message(self, *a): pass

    def send(self, body, code=200):
        body = body if isinstance(body, bytes) else json.dumps(body).encode()
        self.send_response(code); self.send_header("Content-Length", str(len(body))); self.end_headers(); self.wfile.write(body)

    def do_GET(self): self.go("GET")
    def do_POST(self): self.go("POST")
    def do_PUT(self): self.go("PUT")

    def go(self, m):
        w, p = W, urllib.parse.unquote(urllib.parse.urlsplit(self.path).path); body = self.rfile.read(int(self.headers.get("Content-Length") or 0))
        if p.startswith("/repos/"):
            f = p.split("/contents/")[1]
            if m == "PUT":
                d = json.loads(body)
                if w.log_down or d["branch"] != "main" or d.get("sha") != w.sha(f): return self.send({"message": "conflict"}, 409)
                w.puts += 1; w.files[f] = base64.b64decode(d["content"]); return self.send({"content": {"sha": w.sha(f)}})
            if f not in w.files: return self.send({"message": "Not Found"}, 404)
            return self.send(w.files[f] if "raw" in self.headers["Accept"] else {"sha": w.sha(f), "content": base64.b64encode(w.files[f]).decode()})
        if self.headers["Authorization"] != "Bearer " + KEY: return self.send({"errors": [{"message": "no"}]}, 401)
        if p == "/uploads":
            meta = dict(x.split(" ") for x in self.headers["Upload-Metadata"].split(","))
            assert int(self.headers["Upload-Length"]) == len(body) and base64.b64decode(meta["organizationId"]) == b"o1"
            w.uploads.append(base64.b64decode(meta["filename"]).decode()); return self.send({"id": "a-" + w.uploads[-1]}, 201)
        d = json.loads(body); q, v = d["query"], d["variables"]
        if "organizations" in q: return self.send({"data": {"account": {"organizations": [{"id": "o1", "limits": {"scheduledPosts": w.limit}}]}}})
        if "channels(" in q: return self.send({"data": {"channels": w.channels}})
        if "posts(" in q:
            f = v["i"]["filter"]; hits = [x for x in w.posts if x["channelId"] in f["channelIds"] and x["status"] in f["status"]]; at = int(v["a"] or 0)
            return self.send({"data": {"posts": {"pageInfo": {"hasNextPage": at + 4 < len(hits), "endCursor": str(at + 4)}, "edges": [{"node": x} for x in hits[at:at + 4]]}}})
        i = v["i"]
        if w.create == "refuse" and len(w.made) >= w.after: return self.send({"data": {"createPost": {"message": "Video too long"}}})
        if w.create == "down" and len(w.made) >= w.after: return self.send({"errors": [{"message": "UNEXPECTED"}]})
        w.made.append(i); w.posts.append({"id": f"p{len(w.made)}", "text": i["text"], "dueAt": i["dueAt"].replace(".000Z", "Z"), "status": "scheduled", "error": None, "channelId": i["channelId"]})
        if w.create == "lost" and len(w.made) > w.after: return self.send({"error": "gateway"}, 502)
        self.send({"data": {"createPost": {"post": {"id": f"p{len(w.made)}"}}}})


def channel(service, name="nyx", **more):
    return {"id": "ch-" + service, "name": name, "service": service, "type": "business", "isDisconnected": False, "isLocked": False, "isQueuePaused": False, **more}


class World:
    def __init__(self):
        reel = lambda n: dict(order=n, id=f"r{n:02}", video=f"videos/r{n:02}.mp4", caption=f"Caption {n} “hi”\n\n#a", cover_ms=900 + n, ai_voice=n == 2)
        self.files = {"POSTING.json": json.dumps([reel(n) for n in range(15, 0, -1)]).encode(), "POSTED.json": b'[{"id": "r01"}]', **{f"videos/r{n:02}.mp4": b"v" * n for n in range(1, 16)}}
        self.channels, self.posts, self.made, self.uploads = [channel("instagram")], [], [], []
        self.limit, self.puts, self.create, self.after, self.log_down = 10, 0, "ok", 0, False

    def sha(self, f): return str(hash(self.files[f])) if f in self.files else None
    def log(self): return json.loads(self.files.get("SCHEDULED.json", b"[]"))


server = ThreadingHTTPServer(("127.0.0.1", 0), Fake); threading.Thread(target=server.serve_forever, daemon=True).start()
base = f"http://127.0.0.1:{server.server_port}"
os.environ.update(BUFFER_API_URL=base + "/", BUFFER_UPLOAD_URL=base + "/uploads", GITHUB_API_URL=base, BUFFER_API_KEY=KEY, IG_USERNAME="@Nyx", GITHUB_TOKEN="gh", GITHUB_REPOSITORY="o/r")
import fill_buffer as fb


def run(mode, now=NOW):
    out = io.StringIO()
    with contextlib.redirect_stdout(out): fb.main(mode, now)
    assert KEY not in out.getvalue()
    return out.getvalue()


class Tests(unittest.TestCase):
    def setUp(self):
        global W
        W = World(); os.environ.update(BUFFER_API_KEY=KEY, IG_USERNAME="@Nyx")

    def test_check_changes_nothing(self):
        out = run("check"); self.assertIn("adding 10", out); self.assertIn("r02  (AI label)", out); self.assertEqual((W.made, W.uploads, W.puts), ([], [], 0))

    def test_fill_queues_ten_in_order_on_toronto_times(self):
        run("fill")
        self.assertEqual([r["id"] for r in W.log()], [f"r{n:02}" for n in range(2, 12)])  # r01 went out before Buffer
        self.assertEqual([m["dueAt"][5:16] for m in W.made[:5]], ["01-05T15:00", "01-05T17:00", "01-05T19:00", "01-05T21:00", "01-06T13:00"])
        self.assertEqual({r["status"] for r in W.log()}, {"scheduled"})
        self.assertEqual(W.made[0], {"channelId": "ch-instagram", "text": "Caption 2 “hi”\n\n#a", "schedulingType": "automatic", "mode": "customScheduled", "dueAt": "2027-01-05T15:00:00.000Z", "needsApproval": False,
            "assets": [{"video": {"id": "a-r02.mp4", "metadata": {"thumbnailOffset": 902}}}], "metadata": {"instagram": {"type": "reel", "shouldShareToFeed": True, "isAiGenerated": True}}})

    def test_second_fill_adds_nothing_then_tops_up(self):
        run("fill"); run("fill"); self.assertEqual(len(W.made), 10)
        for p in W.posts[:4]: p["status"] = "sent"
        self.assertIn("published r02", run("check")); self.assertEqual(W.log()[0]["status"], "scheduled")
        run("fill", NOW + dt.timedelta(days=1)); self.assertEqual(len(W.made), 14)
        self.assertEqual(len({m["dueAt"] for m in W.made}), 14); self.assertEqual(len({m["text"] for m in W.made}), 14)
        self.assertEqual([r["status"] for r in W.log()][:5], ["sent"] * 4 + ["scheduled"])

    def test_own_posts_in_buffer_keep_their_place(self):
        W.posts.append({"id": "x", "text": "mine", "dueAt": "2027-01-05T15:00:00Z", "status": "scheduled", "error": None, "channelId": "ch-instagram"})
        run("fill"); self.assertEqual(len(W.made), 9); self.assertEqual(W.made[0]["dueAt"][11:16], "17:00")

    def test_once_is_one_reel_on_instagram(self):
        W.channels.append(channel("tiktok")); run("once"); self.assertEqual([(m["channelId"], m["dueAt"][11:16]) for m in W.made], [("ch-instagram", "14:40")])

    def test_each_channel_has_its_own_list_and_files_go_up_once(self):
        W.channels += [channel("tiktok"), channel("youtube"), channel("facebook")]; run("fill")
        self.assertEqual(len(W.made), 30); self.assertEqual(len(W.uploads), len(set(W.uploads)))
        yt = next(m for m in W.made if m["channelId"] == "ch-youtube")
        self.assertEqual(yt["metadata"]["youtube"], {"type": "short", "title": "Caption 1 “hi”", "categoryId": "24", "isAiGenerated": False}); self.assertNotIn("metadata", yt["assets"][0]["video"])

    def test_lost_answer_is_not_posted_twice(self):
        W.create, W.after = "lost", 2
        with self.assertRaises(fb.Stop): run("fill")
        self.assertEqual([r["status"] for r in W.log()], ["scheduled", "scheduled", "creating"]); W.create = "ok"; run("fill")
        self.assertEqual(len(W.made), 10); self.assertEqual(len({m["text"] for m in W.made}), 10); self.assertEqual({r["status"] for r in W.log()}, {"scheduled"})

    def test_failed_create_is_tried_again(self):
        W.create, W.after = "down", 1
        with self.assertRaises(fb.Stop): run("fill")
        W.create = "ok"; run("fill"); self.assertEqual(sorted(m["text"] for m in W.made), sorted({m["text"] for m in W.made})); self.assertEqual(len(W.made), 10)

    def test_refusal_is_explained_and_leaves_no_trace(self):
        W.create = "refuse"
        with self.assertRaisesRegex(fb.Stop, "Video too long"): run("fill")
        self.assertEqual(W.log(), [])

    def test_no_log_means_no_post(self):
        W.log_down = True
        with self.assertRaises(fb.Stop): run("fill")
        self.assertEqual(W.made, [])

    def test_failed_publish_is_reported_once_and_not_repeated(self):
        run("fill"); W.posts[0].update(status="error", error={"message": "bad login"})
        with self.assertRaisesRegex(fb.Stop, "bad login"): run("fill")
        n = len(W.made); run("fill"); self.assertEqual(len(W.made), n); self.assertEqual(W.log()[0]["status"], "failed")

    def test_post_deleted_in_buffer_is_mentioned_and_not_repeated(self):
        run("once"); W.posts.clear(); self.assertIn("r02 is missing", run("fill")); self.assertEqual(sum("Caption 2 " in m["text"] for m in W.made), 1)

    def test_one_bad_channel_does_not_stop_the_others(self):
        W.channels = [channel("instagram", isDisconnected=True), channel("tiktok")]
        with self.assertRaisesRegex(fb.Stop, "Reconnect"): run("fill")
        self.assertEqual({m["channelId"] for m in W.made}, {"ch-tiktok"})

    def test_wrong_or_personal_instagram_is_refused(self):
        for c, why in ((channel("instagram", "someone"), "left alone"), (channel("instagram", type="profile"), "reminders"), (channel("instagram", isQueuePaused=True), "paused")):
            W.channels = [c]
            with self.assertRaisesRegex(fb.Stop, why): run("fill")
        self.assertEqual(W.made, [])

    def test_missing_or_wrong_key(self):
        for key, why in (("", "BUFFER_API_KEY"), ("nope", "401")):
            os.environ["BUFFER_API_KEY"] = key
            with self.assertRaisesRegex(fb.Stop, why): run("fill")

    def test_winter_and_summer_time(self):
        for day, hour in ((dt.datetime(2027, 1, 5, 5, tzinfo=dt.timezone.utc), "13"), (dt.datetime(2027, 7, 5, 5, tzinfo=dt.timezone.utc), "12")):
            self.assertEqual(fb.stamp(fb.free_slots(day, [], 1)[0])[11:13], hour)

    def test_titles_fit_youtube(self):
        t = fb.title("word " * 60); self.assertLessEqual(len(t), 100); self.assertTrue(t.endswith("word…"))


if __name__ == "__main__": unittest.main()
