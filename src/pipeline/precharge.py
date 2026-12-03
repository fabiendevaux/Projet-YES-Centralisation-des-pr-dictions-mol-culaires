"""Pre-chargement des modeles Signaturizer dans le cache TensorFlow Hub.

Pourquoi ce module existe : AgeXtend passe par signaturizer, qui reclame ses
25 modeles a chemicalchecker.com en HTTP SIMPLE. Derriere un portail captif
(wifi d'ecole, d'hotel), la requete est detournee vers la page de connexion ;
tarfile essaie de decompresser cette page HTML et echoue sur un
"invalid header" qui ne dit rien de la vraie cause.

Le serveur accepte HTTPS, qui n'est pas intercepte. On telecharge donc
nous-memes, puis on remplit le cache de TF-Hub : son nom de dossier est
sha1(url) et sa seule condition de validite est que le dossier existe.
Aucun patch d'AgeXtend n'est necessaire, et la chaine tourne ensuite hors
ligne -- y compris sur un reseau filtrant.
"""

from __future__ import annotations

import hashlib
import shutil
import subprocess
import tarfile
import tempfile
from pathlib import Path
from typing import Callable, List, Optional

from .config import Config
from .logging_setup import get_logger

log = get_logger(__name__)

#: L'URL que signaturizer demandera : c'est elle qui donne la cle du cache.
BASE_HTTP = "http://chemicalchecker.com/api/db/getSignaturizer/2021_07/"
#: La meme en HTTPS, qu'un portail captif laisse passer.
BASE_HTTPS = "https://chemicalchecker.com/api/db/getSignaturizer/2021_07/"

MODELES = [f"{lettre}{n}" for lettre in "ABCDE" for n in range(1, 6)]


def cache_dir(config: Config) -> Path:
    """Dossier de cache declare dans [agextend].tfhub_cache."""
    declare = str(config.get("agextend", "tfhub_cache", "modules/tfhub_cache"))
    chemin = Path(declare).expanduser()
    return chemin if chemin.is_absolute() else config.root / chemin


def _telecharger(nom: str, destination: Path) -> Optional[str]:
    """Telecharge un modele ; renvoie None si tout va bien, sinon l'erreur.

    --speed-limit/--speed-time sont indispensables : un reseau filtrant ne
    ferme pas la connexion, il cesse simplement d'emettre. Sans ce seuil,
    curl attend --max-time en entier (30 min) sur un flux mort. Avec lui, il
    abandonne apres 30 s sous 10 Ko/s et --retry reprend ou il en etait.
    """
    done = subprocess.run(
        ["curl", "-sS", "-L", "-C", "-", "--retry", "20",
         "--retry-delay", "3", "--retry-all-errors",
         "--speed-limit", "10000", "--speed-time", "30",
         "--max-time", "1800",
         "-o", str(destination), BASE_HTTPS + nom],
        capture_output=True, text=True,
    )
    if done.returncode != 0 or not destination.exists():
        return f"curl a echoue : {done.stderr.strip()[:200]}"
    # Une page HTML de portail captif n'est pas un gzip : on le verifie avant
    # d'extraire, pour un message clair plutot qu'un "invalid header".
    with destination.open("rb") as handle:
        if handle.read(2) != b"\x1f\x8b":
            return "le fichier recu n'est pas une archive gzip (portail captif ?)"
    return None


def precharger(config: Config, reporter: Optional[Callable[[str], None]] = None) -> int:
    """Remplit le cache. Reprenable : les modeles deja presents sont sautes."""
    dire = reporter or (lambda message: print(message, flush=True))
    cache = cache_dir(config)
    archives = cache / "_archives"
    archives.mkdir(parents=True, exist_ok=True)
    dire(f"cache : {cache}")

    faits = 0
    echecs: List[str] = []
    for index, nom in enumerate(MODELES, 1):
        cle = hashlib.sha1((BASE_HTTP + nom).encode("utf8")).hexdigest()
        destination = cache / cle
        if destination.is_dir() and any(destination.iterdir()):
            dire(f"[{index}/{len(MODELES)}] {nom} : deja en cache")
            faits += 1
            continue

        archive = archives / f"{nom}.tar.gz"
        dire(f"[{index}/{len(MODELES)}] {nom} -> telechargement...")
        erreur = _telecharger(nom, archive)
        if erreur:
            dire(f"    ECHEC : {erreur}")
            echecs.append(nom)
            continue

        tmp = Path(tempfile.mkdtemp(dir=cache))
        try:
            with tarfile.open(archive, "r:gz") as paquet:
                paquet.extractall(tmp)
        except tarfile.TarError as error:
            dire(f"    ECHEC extraction : {error}")
            echecs.append(nom)
            shutil.rmtree(tmp, ignore_errors=True)
            continue

        # L'archive place le SavedModel a sa racine ou dans un sous-dossier.
        contenu = list(tmp.iterdir())
        racine = contenu[0] if len(contenu) == 1 and contenu[0].is_dir() else tmp
        racine.replace(destination)
        shutil.rmtree(tmp, ignore_errors=True)
        dire(f"    ok ({archive.stat().st_size / 1e6:.1f} Mo) -> {cle}")
        faits += 1

    dire(f"\n{faits}/{len(MODELES)} modeles en cache.")
    if echecs:
        dire("echecs : " + ", ".join(echecs))
        return 1
    dire(f"Les archives de travail ({archives}) peuvent etre supprimees.")
    return 0
