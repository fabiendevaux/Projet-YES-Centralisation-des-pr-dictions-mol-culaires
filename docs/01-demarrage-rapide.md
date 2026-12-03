# Démarrage rapide — première installation et première exécution

Document volontairement court : une suite de commandes à copier, dans l'ordre.
Pour comprendre *pourquoi* chaque étape existe, voir
[`02-fonctionnement-detaille.md`](02-fonctionnement-detaille.md).

> **Sur la machine actuelle, tout est déjà installé.** Allez directement à la
> partie [B. Utilisation quotidienne](#b-utilisation-quotidienne). La partie A
> ne sert que pour une machine neuve.

---

## A. Installation sur une machine neuve

### A.0 — Ce qu'il faut avoir avant de commencer

| À installer | Où | Remarque |
|---|---|---|
| Python 3.11 ou plus récent | <https://www.python.org> | **cochez « Add python.exe to PATH »** pendant l'installation |
| Miniconda ou Anaconda | <https://docs.conda.io/en/latest/miniconda.html> | nécessaire pour AgeXtend (Python 3.8 en 64 bits) |
| Open Babel | <https://openbabel.org> | c'est un logiciel, pas un paquet Python |

### A.1 — Vérifier que Python répond

```powershell
cd C:\Users\<vous>\Desktop\projet_yes_v2
python --version          # doit afficher 3.11 ou plus
conda --version
obabel -V
```

Si `python` n'est pas reconnu, utilisez le chemin complet pour toutes les
commandes qui suivent :
`$env:LOCALAPPDATA\Programs\Python\Python313\python.exe`

### A.2 — Premier diagnostic (ne modifie rien)

```powershell
python run.py doctor
```

Il liste tout ce qui manque. Normal à ce stade : les deux environnements des
prédicteurs sont absents.

### A.3 — Environnement AgeXtend (Python 3.8, 64 bits)

AgeXtend impose `tensorflow 2.12`, qui n'existe **pas en 32 bits** sous
Windows. Le Python 3.8 proposé par python.org étant en 32 bits, on passe par
conda.

```powershell
conda create --prefix .\envs\agextend-conda python=3.8 -y
.\envs\agextend-conda\python.exe -m pip install --upgrade pip
.\envs\agextend-conda\python.exe -m pip install -r .\envs\requirements-agextend.txt
```

Puis déclarez son chemin dans `config/config.toml` :

```toml
[environments.agextend]
kind = "venv"
name = "agextend"
python = "C:/Users/<vous>/Desktop/projet_yes_v2/envs/agextend-conda/python.exe"
python_version = "3.8"
```

### A.4 — Environnement ADMET-AI (Python 3.11+)

```powershell
python -m venv .\envs\admet
.\envs\admet\Scripts\python.exe -m pip install --upgrade pip
.\envs\admet\Scripts\python.exe -m pip install -r .\envs\requirements-admet.txt
```

Les poids des modèles arrivent avec le paquet pip `admet-ai` : rien à
télécharger à la main.

### A.5 — Modèles Signaturizer (obligatoire pour AgeXtend)

AgeXtend télécharge 25 modèles TensorFlow Hub **en HTTP simple**, à
l'exécution. Derrière un portail captif (wifi d'école, hôtel), la réponse est
la page de connexion du portail, et l'erreur affichée est un incompréhensible
`tarfile: invalid header`. On les pré-charge donc une fois pour toutes, en
HTTPS :

```powershell
python run.py precharger
```

Environ **1 Go**, reprenable : relancez la commande si elle est interrompue,
elle saute ce qui est déjà en cache.

### A.6 — Licence AgeXtend

La clé est **liée au nom de la machine** (`hostname`) : une clé obtenue sur un
PC ne fonctionne pas sur un autre. Demande :
<https://forms.gle/y1sCpSGEAML8XWGGA>

Une fois la clé reçue, le plus simple est le bouton
**« Ajouter une licence AgeXtend »** de l'interface. En ligne de commande,
créez `config/secrets.toml` :

```toml
[agextend]
license_key = "VOTRE_CLE"
```

### A.7 — Diagnostic final

```powershell
python run.py doctor
```

Objectif : `Tout est prêt.`

### A.8 — Raccourci sur le bureau

```powershell
.\lancer_interface.bat
```

Pour un raccourci permanent, faites un clic droit sur `lancer_interface.bat`
→ *Envoyer vers* → *Bureau (créer un raccourci)*.

---

## B. Utilisation quotidienne

### B.1 — Avec l'interface graphique (recommandé)

1. Double-clic sur le raccourci **projet_yes** du bureau
   (ou `.\lancer_interface.bat`, ou `python run.py gui`).
2. **Importer un CSV…** ou **Importer pour Open Babel…** pour ajouter vos
   molécules.
3. Sélectionner le ou les fichiers dans la liste de gauche.
4. Laisser les 5 étapes cochées.
5. **Exécuter les étapes cochées**.
6. Le résultat apparaît dans *Résultats fusionnés* — double-clic pour l'ouvrir.

### B.2 — Première exécution de test (sans licence, sans modèles)

```powershell
python run.py all --mock
```

Les prédicteurs sont remplacés par des modèles factices déterministes. Cela
valide toute la chaîne — conversion, normalisation, fusion, manifeste — en
quelques secondes. Les fichiers produits portent `"mock": true` dans leur
manifeste.

### B.3 — Exécution réelle, en ligne de commande

```powershell
python run.py list                  # ce que le projet voit comme bases
python run.py all                   # les 5 étapes sur tout bdd/input + bdd/csv
python run.py all ma_base.sdf       # ou sur un seul fichier
```

Étape par étape, si vous voulez reprendre au milieu :

```powershell
python run.py obabel      # 1. tout format  -> bdd/smi canonisé/*.smi
python run.py csv         # 2. .smi         -> bdd/csv/*.csv
python run.py agextend    # 3. géroprotecteurs -> work/agextend/
python run.py admet       # 4. ADMET        -> work/admet/
python run.py merge       # 5. fusion       -> results/
```

Options utiles, acceptées avant ou après la sous-commande :

| Option | Effet |
|---|---|
| `--mock` | prédicteurs factices, aucune licence requise |
| `--force` | recalcule même si la sortie est déjà à jour |
| `-v` | journal bavard (`DEBUG`) |
| `--config <fichier>` | autre fichier de configuration |

### B.4 — Où regarder

| Quoi | Où |
|---|---|
| Résultat final | `results/<base>_merged_<date>.csv` |
| Ce qui a servi à le produire | `results/<base>_merged_<date>.manifest.json` |
| Journal de l'exécution | `logs/<date>_<heure>.log` |
| Sortie brute d'un prédicteur | `logs/agextend/<base>.log`, `logs/admet/<base>.log` |

---

## C. Les trois erreurs les plus fréquentes

**« Aucune colonne SMILES dans … »**
Votre CSV est probablement exporté par Excel en français, donc séparé par des
points-virgules. Le projet le détecte maintenant seul ; si l'erreur persiste,
renommez la colonne en `smiles`, ou ajoutez son nom à
`[smiles] accepted_columns` dans `config/config.toml`.

**« AgeXtend a échoué (code 1) » avec `tarfile: invalid header`**
Ce n'est pas la licence : ce sont les modèles Signaturizer, bloqués par le
réseau. Lancez `python run.py precharger`.

**Un fichier qui n'avance plus pendant des minutes**
AgeXtend tourne à environ **8 secondes par molécule**. 1 000 molécules ≈ 2 h,
80 000 molécules ≈ 7 jours. Découpez vos gros fichiers. Le journal affiche une
ligne de progression toutes les 2 secondes : s'il bouge, rien n'est bloqué.

---

## D. Ordre de lecture de la documentation

1. Ce fichier — pour faire tourner le projet.
2. [`02-fonctionnement-detaille.md`](02-fonctionnement-detaille.md) — pour
   comprendre et modifier.
3. [`../README.md`](../README.md) — résumé, crédits et licences des outils
   tiers.
4. [`architecture.md`](architecture.md) — notes de conception courtes.
