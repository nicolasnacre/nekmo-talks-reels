"""Collecte les statistiques Instagram des Reels publiés et les écrit dans stats.json.

Lecture seule sur Instagram : aucun appel de publication, de modification ou de suppression.
Le dépôt est public, donc stats.json l'est aussi.
- STATS_COMPLETES=0 (défaut) : seulement ce qui est déjà visible sur le profil
  (abonnés, vues, mentions j'aime, commentaires).
- STATS_COMPLETES=1 : ajoute les chiffres privés (comptes touchés, enregistrements,
  partages, interactions, durée de visionnage).
"""
import datetime
import json
import os
import sys
import zoneinfo

import requests

TOKEN = os.environ.get("IG_ACCESS_TOKEN", "")
COMPLET = os.environ.get("STATS_COMPLETES", "0") == "1"
API = "https://graph.instagram.com/v23.0"
PUBLIQUES = ["views"]
PRIVEES = ["reach", "saved", "shares", "total_interactions",
           "ig_reels_avg_watch_time", "ig_reels_video_view_total_time"]
JOURS_SUIVIS = 45      # un Reel est rafraîchi pendant 45 jours, puis ses chiffres sont figés
JOURS_HISTORIQUE = 400


def get(path, **params):
    """Retourne (données, erreur). N'affiche jamais l'adresse appelée : elle contient la clé."""
    try:
        r = requests.get(f"{API}/{path}", params={**params, "access_token": TOKEN}, timeout=60)
    except requests.RequestException as e:
        return None, type(e).__name__
    try:
        body = r.json()
    except ValueError:
        return None, f"HTTP {r.status_code}"
    if r.status_code != 200 or not isinstance(body, dict) or "error" in body:
        err = body.get("error", {}) if isinstance(body, dict) else {}
        return None, f"HTTP {r.status_code}, code {err.get('code')} : {str(err.get('message', ''))[:160]}"
    return body, None


def valeurs(insights):
    out = {}
    for d in insights.get("data", []):
        v = None
        if d.get("values"):
            v = d["values"][0].get("value")
        elif "total_value" in d:
            v = d["total_value"].get("value")
        out[d.get("name")] = v
    return out


def main():
    if not TOKEN:
        sys.exit("IG_ACCESS_TOKEN absent")
    state = json.load(open("state.json"))
    queue = json.load(open("queue.json", encoding="utf-8"))
    try:
        prev = json.load(open("stats.json", encoding="utf-8"))
    except (OSError, ValueError):
        prev = {}
    now = datetime.datetime.now(datetime.timezone.utc)
    jour = now.astimezone(zoneinfo.ZoneInfo("Europe/Paris")).date().isoformat()
    erreurs = []

    # compte et historique des abonnés (une valeur par jour)
    compte, err = get("me", fields="username,followers_count,follows_count,media_count")
    if err:
        erreurs.append(f"compte : {err}")
        compte = prev.get("compte", {})
    else:
        compte = {"nom": compte.get("username"), "abonnes": compte.get("followers_count"),
                  "abonnements": compte.get("follows_count"), "publications": compte.get("media_count")}
    historique = [h for h in prev.get("abonnes_par_jour", []) if h.get("date") != jour]
    if not err and compte.get("abonnes") is not None:
        historique.append({"date": jour, "abonnes": compte["abonnes"]})
    historique = historique[-JOURS_HISTORIQUE:]

    # Reels publiés
    anciens = {r["id"]: r for r in prev.get("reels", []) if r.get("id")}
    mesures = PUBLIQUES + (PRIVEES if COMPLET else [])
    refusees = set()
    reels = []
    for p in state.get("published", []):
        mid = p.get("id")
        if not mid:
            continue
        publie = datetime.datetime.fromisoformat(p["at"].rstrip("Z")).replace(tzinfo=datetime.timezone.utc)
        if (now - publie).days > JOURS_SUIVIS and mid in anciens:
            reels.append(anciens[mid])
            continue
        item = queue[p["n"] - 1] if 0 < p["n"] <= len(queue) and queue[p["n"] - 1]["n"] == p["n"] else {}
        e = {"n": p["n"], "id": mid, "essai": p.get("trial"), "publie_le": p["at"],
             "fichier": item.get("file"), "accroche": item.get("caption", "").split("\n")[0][:140]}
        media, err = get(mid, fields="permalink,like_count,comments_count,is_shared_to_feed")
        if err:
            erreurs.append(f"Reel {p['n']} : {err}")
        else:
            e.update({"lien": media.get("permalink"), "jaime": media.get("like_count"),
                      "commentaires": media.get("comments_count"), "dans_le_fil": media.get("is_shared_to_feed")})
        voulues = [m for m in mesures if m not in refusees]
        if voulues:
            ins, err = get(f"{mid}/insights", metric=",".join(voulues))
            if err:
                # une mesure refusée fait échouer tout l'appel : on les essaie une par une
                e_ins = {}
                for m in voulues:
                    one, err1 = get(f"{mid}/insights", metric=m)
                    if err1:
                        refusees.add(m)
                        erreurs.append(f"mesure {m} : {err1}")
                    else:
                        e_ins.update(valeurs(one))
            else:
                e_ins = valeurs(ins)
            e.update(e_ins)
        reels.append(e)

    out = {"collecte_le": now.strftime("%Y-%m-%dT%H:%M:%SZ"),
           "mode": "complet" if COMPLET else "public",
           "compte": compte, "abonnes_par_jour": historique, "reels": reels,
           "erreurs": sorted(set(erreurs))[:40]}
    json.dump(out, open("stats.json", "w", encoding="utf-8"), ensure_ascii=False, indent=1)
    print(f"{len(reels)} Reels, {len(out['erreurs'])} erreurs, mode {out['mode']}")


if __name__ == "__main__":
    main()
