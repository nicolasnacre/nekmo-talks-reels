import os, sys, json, datetime, zoneinfo, urllib.request, urllib.error

TOKEN = os.environ["LINKEDIN_ACCESS_TOKEN"]
DRY = os.environ.get("DRY_RUN") == "1"
FORCE_DATE = os.environ.get("POST_DATE", "").strip()
today = FORCE_DATE or datetime.datetime.now(zoneinfo.ZoneInfo("Europe/Paris")).date().isoformat()

queue = json.load(open("linkedin_queue.json", encoding="utf-8"))
state = json.load(open("linkedin_state.json", encoding="utf-8"))


def call(url, data=None):
    headers = {"Authorization": "Bearer " + TOKEN, "X-Restli-Protocol-Version": "2.0.0", "Content-Type": "application/json"}
    body = json.dumps(data).encode("utf-8") if data is not None else None
    req = urllib.request.Request(url, data=body, headers=headers)
    try:
        with urllib.request.urlopen(req) as r:
            raw = r.read()
            return json.loads(raw) if raw else {}, r.headers
    except urllib.error.HTTPError as e:
        sys.exit("Erreur LinkedIn %s : %s" % (e.code, e.read().decode()))


post = next((p for p in queue if p["date"] == today), None)
if not post:
    print("Aucun post valide prevu pour", today)
    sys.exit(0)
if today in state["published"] and not DRY:
    print("Deja publie pour", today)
    sys.exit(0)

me, _ = call("https://api.linkedin.com/v2/userinfo")
author = "urn:li:person:" + me["sub"]
print("Auteur OK :", me.get("name", "?"))
print("Texte (%d caracteres) :" % len(post["text"]))
print(post["text"][:300])

if DRY:
    print("DRY_RUN : rien n'est publie.")
    sys.exit(0)

payload = {
    "author": author,
    "lifecycleState": "PUBLISHED",
    "specificContent": {"com.linkedin.ugc.ShareContent": {"shareCommentary": {"text": post["text"]}, "shareMediaCategory": "NONE"}},
    "visibility": {"com.linkedin.ugc.MemberNetworkVisibility": "PUBLIC"},
}
res, headers = call("https://api.linkedin.com/v2/ugcPosts", payload)
print("Publie :", headers.get("x-restli-id") or res.get("id"))
state["published"].append(today)
json.dump(state, open("linkedin_state.json", "w", encoding="utf-8"), indent=1)
