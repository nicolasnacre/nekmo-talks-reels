"""Publie le prochain Reel de queue.json sur Instagram (API Instagram Login)."""
import json, os, sys, time, subprocess, zipfile, shutil, datetime, re, zoneinfo
import requests

DRY = os.environ.get("DRY_RUN", "false").lower() == "true"
TOKEN = os.environ.get("IG_ACCESS_TOKEN", "")
REPO = os.environ["GITHUB_REPOSITORY"]
DROPBOX = os.environ["DROPBOX_FOLDER_URL"]  # lien partagé du dossier, avec dl=1
API = "https://graph.instagram.com/v23.0"

queue = json.load(open("queue.json", encoding="utf-8"))
state = json.load(open("state.json"))

# un seul Reel par jour : Google lance vers 18h, le planning GitHub sert de secours
if state["published"] and not DRY:
    last = datetime.datetime.fromisoformat(state["published"][-1]["at"].rstrip("Z"))
    hours = (datetime.datetime.utcnow() - last).total_seconds() / 3600
    # même jour à Paris : évite un second Reel le soir après une publication du matin
    paris = zoneinfo.ZoneInfo("Europe/Paris")
    utc = datetime.timezone.utc
    same_day = (last.replace(tzinfo=utc).astimezone(paris).date()
                == datetime.datetime.now(utc).astimezone(paris).date())
    if hours < 12 or same_day:
        print(f"Déjà un Reel publié il y a {hours:.1f} h, rien à faire.")
        sys.exit(0)

# prochain élément non ignoré
i = state["next"]
while i < len(queue) and queue[i]["skip"]:
    i += 1
if i >= len(queue):
    print("File d'attente terminée.")
    sys.exit(0)
item = queue[i]
print(f"Prochaine vidéo : #{item['n']} {item['file']}")

# 1) renouveler le token (60 jours) à chaque exécution
if TOKEN:
    r = requests.get("https://graph.instagram.com/refresh_access_token",
                     params={"grant_type": "ig_refresh_token", "access_token": TOKEN}, timeout=60)
    print("refresh token:", r.status_code)

# 2) télécharger le dossier Dropbox (zip) et extraire la vidéo du jour
os.makedirs("work", exist_ok=True)
zpath = "work/folder.zip"
with requests.get(DROPBOX, stream=True, timeout=600, allow_redirects=True) as r:
    r.raise_for_status()
    with open(zpath, "wb") as f:
        for chunk in r.iter_content(1 << 20):
            f.write(chunk)
out = f"work/reel_{item['n']:02d}.mp4"
with zipfile.ZipFile(zpath) as z:
    match = [m for m in z.namelist() if m.split("/")[-1] == item["file"]]
    if not match:
        sys.exit(f"Fichier introuvable dans le zip : {item['file']}")
    with z.open(match[0]) as src, open(out, "wb") as dst:
        shutil.copyfileobj(src, dst)
os.remove(zpath)
print("vidéo extraite :", os.path.getsize(out), "octets")

# 2bis) retouche : début modifié (zoom + couleurs sur les INTRO premières secondes)
#       et fin coupée de TRIM secondes
TRIM = float(os.environ.get("TRIM_END", "3"))
INTRO = float(os.environ.get("INTRO_FX_SECONDS", "5"))
if "sans retouche" in item["note"]:  # vidéo publiée telle quelle
    TRIM = INTRO = 0
subprocess.run([sys.executable, "-m", "pip", "install", "-q", "imageio-ffmpeg"], check=True)
ff = subprocess.check_output([sys.executable, "-c", "import imageio_ffmpeg; print(imageio_ffmpeg.get_ffmpeg_exe())"]).decode().strip()
info = subprocess.run([ff, "-i", out], capture_output=True, text=True).stderr
m = re.search(r"Duration: (\d+):(\d+):([\d.]+)", info)
dur = int(m.group(1)) * 3600 + int(m.group(2)) * 60 + float(m.group(3)) if m else 0
sz = re.search(r"Video:.*?(\d{3,4})x(\d{3,4})", info)
W, H = (int(sz.group(1)), int(sz.group(2))) if sz else (0, 0)
cmd = [ff, "-y", "-i", out]
if INTRO > 0 and W and H:
    cw, ch = int(W / 1.12) // 2 * 2, int(H / 1.12) // 2 * 2
    fx = (f"[0:v]split[a][b];[a]crop={cw}:{ch},scale={W}:{H},"
          f"eq=contrast=1.1:saturation=1.25:brightness=0.03[z];"
          f"[b][z]overlay=enable='lt(t,{INTRO})',format=yuv420p[v]")
    cmd += ["-filter_complex", fx, "-map", "[v]", "-map", "0:a?"]
if TRIM > 0 and dur > TRIM + 5:
    cmd += ["-t", f"{dur - TRIM:.2f}"]
cmd += ["-c:v", "libx264", "-crf", "23", "-preset", "fast", "-c:a", "aac", "-b:a", "128k",
        "-movflags", "+faststart", out + ".t.mp4"]
subprocess.run(cmd, check=True)
os.replace(out + ".t.mp4", out)
print(f"retouche OK : {dur:.1f}s, taille {os.path.getsize(out)} octets")
if os.path.getsize(out) > 90_000_000:
    subprocess.run([ff, "-y", "-i", out, "-c:v", "libx264", "-crf", "26", "-preset", "fast", "-c:a", "aac", "-b:a", "128k", "-movflags", "+faststart", out + ".s.mp4"], check=True)
    os.replace(out + ".s.mp4", out)
    print("video compressee :", os.path.getsize(out))

# 3) héberger temporairement la vidéo sur la branche orpheline "media"
def sh(*a):
    subprocess.run(a, check=True)
sh("git", "config", "user.name", "reels-bot")
sh("git", "config", "user.email", "reels-bot@users.noreply.github.com")
sh("git", "checkout", "--orphan", "media")
sh("git", "rm", "-rf", "--cached", ".")
sh("git", "add", "-f", out)
sh("git", "commit", "-m", f"media {item['n']}")
sh("git", "push", "-f", "origin", "media")
video_url = f"https://raw.githubusercontent.com/{REPO}/media/{out}"
print("URL vidéo :", video_url)
sh("git", "checkout", "-f", "main")

if DRY:
    print("DRY_RUN : arrêt avant l'appel Instagram.")
    sys.exit(0)

# 4) créer le conteneur Reel (classique, ou d'essai si "trial": true dans queue.json),
#    attendre le traitement, publier
trial = bool(item.get("trial"))
params = {"media_type": "REELS", "video_url": video_url,
          "caption": item["caption"], "access_token": TOKEN}
if trial:
    # essai : montré aux non-abonnés, partagé à tous par Instagram s'il marche bien
    r = requests.post(f"{API}/me/media", data={
        **params, "trial_params": json.dumps({"graduation_strategy": "SS_PERFORMANCE"})}, timeout=120)
    if r.status_code == 400:
        print("Essai refusé par Instagram, publication en Reel classique :", r.text)
        trial = False
if not trial:
    r = requests.post(f"{API}/me/media", data={**params, "share_to_feed": "true"}, timeout=120)
print("mode :", "essai" if trial else "classique", r.status_code, r.text)
r.raise_for_status()
cid = r.json()["id"]
for _ in range(60):
    s = requests.get(f"{API}/{cid}", params={"fields": "status_code,status", "access_token": TOKEN}, timeout=60).json()
    print(s)
    if s.get("status_code") == "FINISHED":
        break
    if s.get("status_code") in ("ERROR", "EXPIRED"):
        sys.exit(f"Échec du traitement : {s}")
    time.sleep(20)
else:
    sys.exit("Délai dépassé pendant le traitement vidéo")
r = requests.post(f"{API}/me/media_publish", data={"creation_id": cid, "access_token": TOKEN}, timeout=120)
print(r.status_code, r.text)
r.raise_for_status()

state["next"] = i + 1
state["published"].append({"n": item["n"], "id": r.json().get("id"), "trial": trial,
                           "at": datetime.datetime.utcnow().isoformat() + "Z"})
json.dump(state, open("state.json", "w"), indent=1)
print("Publié.")
