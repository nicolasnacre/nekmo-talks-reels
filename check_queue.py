"""Garde-fou à lancer avant tout envoi d'une modification de queue.json.

Usage : python3 check_queue.py
Compare le queue.json local à celui de origin/main (faire un git fetch avant).
Code de sortie 0 si tout est conforme, 1 sinon. Ce script ne modifie rien.

Règles vérifiées :
- seul queue.json change, dans le format d'origine ;
- les Reels déjà publiés (avant l'index "next" de state.json) restent intacts ;
- aucune vidéo ajoutée ni retirée, numérotation n = position + 1 ;
- un Reel mis de côté (skip) n'est jamais réactivé, MAX_SKIP mises de côté au plus ;
- MAX_LEGENDES légendes réécrites au plus, sans tiret long, avec 1 à 5 mots-dièse ;
- les notes ne changent pas ;
- jamais trois Reels d'essai (trial) de suite, et une réserve de Reels suffisante.
"""
import json
import re
import subprocess
import sys

MAX_LEGENDES = 7   # légendes réécrites par passage
MAX_SKIP = 3       # Reels mis de côté par passage
RESERVE_MIN = 30   # Reels actifs à garder en file
CLES = {"n", "file", "skip", "caption", "note", "trial"}


def git(*args):
    return subprocess.check_output(["git", *args]).decode("utf-8")


def main():
    erreurs = []
    brut = open("queue.json", encoding="utf-8").read()
    try:
        new = json.loads(brut)
    except ValueError as e:
        print(f"ECHEC : queue.json n'est pas un JSON valide ({e})")
        return 1
    old = json.loads(git("show", "origin/main:queue.json"))
    nxt = json.loads(git("show", "origin/main:state.json"))["next"]

    # 1. seul queue.json change
    # (les fichiers non suivis, comme un script de travail, ne partent pas avec le commit : ils sont ignorés)
    autres = {l[3:].strip() for l in git("status", "--porcelain").splitlines() if not l.startswith("??")}
    autres |= set(git("diff", "--name-only", "origin/main", "HEAD").split())
    autres.discard("queue.json")
    if autres:
        erreurs.append(f"d'autres fichiers que queue.json sont modifiés : {sorted(autres)}")

    # 2. format d'origine
    if brut != json.dumps(new, ensure_ascii=False, indent=0):
        erreurs.append("format : écrire avec json.dump(file, f, ensure_ascii=False, indent=0), sans saut de ligne final")

    # 3. structure
    if not isinstance(new, list) or len(new) != len(old):
        print(f"ECHEC : la file doit garder {len(old)} éléments (aucun ajout, aucun retrait)")
        return 1
    for i, it in enumerate(new):
        if not isinstance(it, dict) or set(it) != CLES:
            erreurs.append(f"position {i} : les clés doivent être exactement {sorted(CLES)}")
        elif not (isinstance(it["n"], int) and isinstance(it["file"], str) and isinstance(it["caption"], str)
                  and isinstance(it["note"], str) and it["skip"] in (True, False) and it["trial"] in (True, False)):
            erreurs.append(f"position {i} : type de valeur incorrect")
    if erreurs:
        return fin(erreurs)

    # 4. le passé ne bouge pas
    if new[:nxt] != old[:nxt]:
        erreurs.append(f"les {nxt} premiers éléments (déjà publiés) ont changé")

    # 5. mêmes vidéos à venir, numérotation
    avant, apres = old[nxt:], new[nxt:]
    if sorted(it["file"] for it in apres) != sorted(it["file"] for it in avant):
        erreurs.append("les vidéos à venir ne sont plus les mêmes (fichier ajouté, retiré ou renommé)")
        return fin(erreurs)
    if len({it["file"] for it in apres}) != len(apres):
        erreurs.append("un même fichier apparaît deux fois dans les Reels à venir")
        return fin(erreurs)
    for i, it in enumerate(new):
        if it["n"] != i + 1:
            erreurs.append(f"position {i} : n vaut {it['n']}, attendu {i + 1} (renuméroter après un déplacement)")
            break
    ref = {it["file"]: it for it in avant}

    # 6. mises de côté
    reactives = [it["file"] for it in apres if ref[it["file"]]["skip"] and not it["skip"]]
    if reactives:
        erreurs.append(f"Reels mis de côté réactivés (interdit) : {reactives}")
    nouveaux_skip = [it["file"] for it in apres if it["skip"] and not ref[it["file"]]["skip"]]
    if len(nouveaux_skip) > MAX_SKIP:
        erreurs.append(f"{len(nouveaux_skip)} Reels mis de côté, maximum {MAX_SKIP} par passage")

    # 7. légendes et notes
    modifiees = [it for it in apres if it["caption"] != ref[it["file"]]["caption"]]
    if len(modifiees) > MAX_LEGENDES:
        erreurs.append(f"{len(modifiees)} légendes réécrites, maximum {MAX_LEGENDES} par passage")
    for it in modifiees:
        c = it["caption"]
        if not 150 <= len(c) <= 2200:
            erreurs.append(f"{it['file']} : légende de {len(c)} caractères (entre 150 et 2200 attendus)")
        if "\u2014" in c or "\u2013" in c:
            erreurs.append(f"{it['file']} : tiret cadratin ou demi-cadratin dans la légende")
        if not 1 <= len(re.findall(r"#\w+", c)) <= 5:
            erreurs.append(f"{it['file']} : la légende doit garder entre 1 et 5 mots-dièse")
    if any(it["note"] != ref[it["file"]]["note"] for it in apres):
        erreurs.append("le champ note a changé (interdit)")

    # 8. essais et réserve
    actifs = [it for it in apres if not it["skip"]]
    for a, b, c in zip(actifs, actifs[1:], actifs[2:]):
        if a["trial"] and b["trial"] and c["trial"]:
            erreurs.append(f"trois Reels d'essai de suite à partir du n° {a['n']}")
            break
    if len(actifs) < min(RESERVE_MIN, sum(1 for it in avant if not it["skip"])):
        erreurs.append(f"il ne reste que {len(actifs)} Reels actifs en file")

    # bilan
    deplaces = sum(1 for o, n in zip(avant, apres) if o["file"] != n["file"])
    essais = sum(1 for it in apres if it["trial"] != ref[it["file"]]["trial"])
    print(f"Positions changées : {deplaces} | légendes réécrites : {len(modifiees)} | "
          f"essais changés : {essais} | mis de côté : {len(nouveaux_skip)} | Reels actifs en file : {len(actifs)}")
    return fin(erreurs)


def fin(erreurs):
    if erreurs:
        print("ECHEC, ne rien envoyer :")
        for e in erreurs:
            print(" -", e)
        return 1
    print("OK")
    return 0


if __name__ == "__main__":
    sys.exit(main())
