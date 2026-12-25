"""python3 test_post_next.py : runs the posting script against a stand-in for Instagram and GitHub. Nothing leaves this machine."""
import base64, contextlib, datetime as dt, io, json, os, threading, unittest, urllib.parse
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

TOKEN = "secret-token"


class Fake(BaseHTTPRequestHandler):
    def log_message(self, *a): pass

    def send(self, body, code=200):
        body = body if isinstance(body, bytes) else json.dumps(body).encode()
        self.send_response(code); self.send_header("Content-Length", str(len(body))); self.end_headers(); self.wfile.write(body)

    def do_GET(self): self.go("GET")
    def do_POST(self): self.go("POST")
    def do_PUT(self): self.go("PUT")
    def do_HEAD(self): self.send(b"", 200 if W.public and urllib.parse.unquote(self.path).removeprefix("/o/r/main/") in W.files else 404)

    def go(self, m):
        w, u = W, urllib.parse.urlsplit(self.path); body = self.rfile.read(int(self.headers.get("Content-Length") or 0)); p = u.path
        if p.startswith("/repos/"):
            f = p.split("/contents/")[1]
            if m == "PUT":
                d = json.loads(body)
                if d["branch"] != "main" or d.get("sha") != w.sha(f): return self.send({"message": "conflict"}, 409)
                if w.fail_log_after is not None and w.puts >= w.fail_log_after: return self.send({"message": "down"}, 500)
                w.puts += 1; w.files[f] = base64.b64decode(d["content"]); return self.send({"content": {"sha": w.sha(f)}})
            if f not in w.files: return self.send({"message": "Not Found"}, 404)
            return self.send(w.files[f] if "raw" in self.headers["Accept"] else {"sha": w.sha(f), "content": base64.b64encode(w.files[f]).decode()})
        if self.headers["Authorization"] != "Bearer " + TOKEN: return self.send({"error": "bad token"}, 401)
        if p.startswith("/" + ("ig" if w.unified else "fb")): return self.send({"error": "bad token"}, 400)
        q = dict(urllib.parse.parse_qsl(body.decode() if m == "POST" else u.query)); p = p.split("/v27.0/")[1]
        if p == "me/assigned_instagram_accounts": return self.send({"data": [{"id": "5", "username": "other"}, {"id": "77", "username": "nyxBOT"}]})
        if p == "me": return self.send({"data": [{"user_id": "77", "username": "nyxBOT"}]} if w.wrapped else {"user_id": "77", "username": "nyxBOT"})
        if p == "77/media": w.container = f"c{len(w.made)}"; w.made.append(q); return self.send({"id": w.container})
        if p == "77/media_publish":
            if w.publish == "fail": return self.send({"error": "no"}, 500)
            w.live.append(q["creation_id"]); return self.send({"error": "lost"}, 500) if w.publish == "lost" else self.send({"id": "m1"})
        return self.send({"status_code": "PUBLISHED" if p in w.live else w.status.pop(0) if len(w.status) > 1 else w.status[0], "status": "x"})


class World:
    def __init__(self):
        reel = lambda n, ai=False: dict(order=n, id=f"r{n}", video=f"videos/r{n}.mp4", caption=f"Caption {n} “hi”\n\n#a", cover_ms=900 + n, ai_voice=ai)
        self.files = {"POSTING.json": json.dumps([reel(3), reel(2, ai=True)]).encode(), "videos/r2.mp4": b"two", "videos/r3.mp4": b"three"}
        self.made, self.live, self.status, self.public, self.wrapped, self.unified = [], [], ["IN_PROGRESS", "FINISHED"], True, False, True
        self.container, self.publish, self.puts, self.fail_log_after = None, "ok", 0, None

    def sha(self, f): return str(hash(self.files[f])) if f in self.files else None
    def log(self): return [(x["id"], x["status"]) for x in json.loads(self.files.get("POSTED.json", b"[]"))]


server = ThreadingHTTPServer(("127.0.0.1", 0), Fake); threading.Thread(target=server.serve_forever, daemon=True).start()
base = f"http://127.0.0.1:{server.server_port}"
os.environ.update(UNIFIED_URL=base + "/fb/v27.0", INSTAGRAM_URL=base + "/ig/v27.0", RAW_URL=base, GITHUB_API_URL=base, POLL_SECONDS="0", IG_ACCESS_TOKEN=TOKEN, IG_USERNAME="@nyxBOT", GITHUB_TOKEN="gh", GITHUB_REPOSITORY="o/r")
import post_next as pn


def run(mode, now=None):
    out = io.StringIO()
    with contextlib.redirect_stdout(out): pn.main(mode, now)
    assert TOKEN not in out.getvalue()
    return out.getvalue()


class Tests(unittest.TestCase):
    def setUp(self):
        global W
        W = World(); os.environ["IG_USERNAME"] = "@nyxBOT"

    def test_check_posts_nothing(self):
        out = run("check"); self.assertIn("Next: r2", out); self.assertIn("accepted", out); self.assertEqual((len(W.made), W.live, W.puts), (1, [], 0))

    def test_posts_in_order_then_stops(self):
        run("once"); run("once"); self.assertIn("Nothing left", run("once"))
        self.assertEqual(W.log(), [("r2", "posted"), ("r3", "posted")]); self.assertEqual(W.live, ["c0", "c1"])
        self.assertEqual(W.made[0], dict(media_type="REELS", video_url=base + "/o/r/main/videos/r2.mp4", share_to_feed="true", caption="Caption 2 “hi”\n\n#a", thumb_offset="902", is_ai_generated="true")); self.assertNotIn("is_ai_generated", W.made[1])

    def test_schedule_waits_for_the_start_date(self):
        os.environ["START_DATE"] = "2026-12-26"
        try:
            self.assertIn("starts on", run("schedule", dt.datetime(2026, 12, 25, 16, 3, tzinfo=pn.ZONE))); self.assertEqual(W.live, [])
            run("schedule", dt.datetime(2026, 12, 26, 8, 3, tzinfo=pn.ZONE)); self.assertEqual(len(W.live), 1)
        finally: del os.environ["START_DATE"]

    def test_schedule_fills_each_slot_once(self):
        now = dt.datetime.now(pn.ZONE); pn.SLOTS, old = (now.hour,), pn.SLOTS
        try:
            run("schedule", now); self.assertIn("already filled", run("schedule", now)); self.assertEqual(len(W.live), 1)
        finally: pn.SLOTS = old

    def test_slots_follow_toronto_clock(self):
        for day in ((2026, 1, 5), (2026, 7, 6)):
            at = lambda h, m: pn.open_slot(dt.datetime(*day, h, m, tzinfo=pn.ZONE))
            self.assertIsNone(at(7, 59)); self.assertEqual(at(8, 3).hour, 8); self.assertEqual(at(9, 40).hour, 8); self.assertEqual(at(10, 3).hour, 10); self.assertEqual(at(17, 0).hour, 16); self.assertIsNone(at(18, 0))

    def test_answer_lost_after_publishing_is_not_posted_twice(self):
        W.publish = "lost"
        with self.assertRaises(pn.Stop): run("once")
        self.assertEqual(W.log(), [("r2", "publishing")]); W.publish = "ok"; run("once")
        self.assertEqual(W.live, ["c0", "c1"]); self.assertEqual(W.log(), [("r2", "posted"), ("r3", "posted")])

    def test_unclear_publish_stops_instead_of_guessing(self):
        W.publish = "fail"
        with self.assertRaises(pn.Stop): run("once")
        W.publish = "ok"
        with self.assertRaisesRegex(pn.Stop, "half way"): run("once")
        self.assertEqual(W.live, [])

    def test_no_log_means_no_post(self):
        W.fail_log_after = 0
        with self.assertRaises(pn.Stop): run("once")
        self.assertEqual(W.live, [])

    def test_bad_video_posts_nothing(self):
        W.status = ["ERROR"]
        with self.assertRaises(pn.Stop): run("once")
        self.assertEqual((W.live, W.log()), ([], []))

    def test_private_repository_is_explained(self):
        W.public = False
        with self.assertRaisesRegex(pn.Stop, "public"): run("once")
        self.assertEqual(W.made, [])

    def test_both_account_answer_shapes(self):
        W.unified = False; run("once"); W.wrapped = True; run("once"); self.assertEqual(W.live, ["c0", "c1"])

    def test_bad_token_is_explained(self):
        os.environ["IG_ACCESS_TOKEN"] = "expired"
        try:
            with self.assertRaisesRegex(pn.Stop, "not accepted"): run("once")
        finally: os.environ["IG_ACCESS_TOKEN"] = TOKEN

    def test_wrong_account_is_refused(self):
        os.environ["IG_USERNAME"] = "someone_else"
        with self.assertRaisesRegex(pn.Stop, "IG_USERNAME says"): run("once")
        self.assertEqual(W.made, [])


if __name__ == "__main__": unittest.main()
