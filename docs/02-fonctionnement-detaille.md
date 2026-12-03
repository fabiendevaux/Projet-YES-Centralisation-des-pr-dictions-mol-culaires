# Fonctionnement détaillé du projet

Ce document explique **ce que fait chaque partie du projet et pourquoi**. Il
s'adresse à quelqu'un qui doit modifier le code, diagnostiquer une panne ou
reprendre le projet. Pour seulement le faire tourner, voir
[`01-demarrage-rapide.md`](01-demarrage-rapide.md).

**Sommaire**

1. [Le problème que le projet résout](#1-le-problème-que-le-projet-résout)
2. [La contrainte centrale : trois Python incompatibles](#2-la-contrainte-centrale--trois-python-incompatibles)
3. [Le flux de données, étape par étape](#3-le-flux-de-données-étape-par-étape)
4. [Chaque dossier et son rôle](#4-chaque-dossier-et-son-rôle)
5. [Chaque module du code](#5-chaque-module-du-code)
6. [Les deux workers](#6-les-deux-workers)
7. [La configuration](#7-la-configuration)
8. [L'interface graphique](#8-linterface-graphique)
9. [Les outils tiers : AgeXtend, ADMET-AI, Open Babel](#9-les-outils-tiers--agextend-admet-ai-open-babel)
10. [Décisions de conception et leurs raisons](#10-décisions-de-conception-et-leurs-raisons)
11. [Performances et limites connues](#11-performances-et-limites-connues)
12. [Comment modifier le projet](#12-comment-modifier-le-projet)
13. [Dépannage raisonné](#13-dépannage-raisonné)

---

## 1. Le problème que le projet résout

On part d'un fichier de molécules — dans n'importe lequel des ~150 formats que
lit Open Babel — et on veut un **seul CSV** qui réunisse, par molécule :

- la prédiction géroprotectrice d'**AgeXtend** (statut anti-âge et les
  9 hallmarks du vieillissement) ;
- toutes les prédictions **ADMET** d'**ADMET-AI** (absorption, distribution,
  métabolisme, excrétion, toxicité, propriétés physico-chimiques, percentiles
  DrugBank).

Fait à la main, cela demande de convertir les formats, de canoniser les
SMILES, d'activer deux environnements Python incompatibles, de lancer deux
outils aux sorties de formes différentes, puis de les joindre. Le projet
automatise cette chaîne et, surtout, la rend **reprenable** et
**diagnosticable**.

---

## 2. La contrainte centrale : trois Python incompatibles

C'est la contrainte qui explique presque toute l'architecture.

| | AgeXtend | ADMET-AI | Orchestrateur |
|---|---|---|---|
| Python | **3.8** | **≥ 3.11** | **≥ 3.11** |
| Chimie | `rdkit 2022.3.1` | `rdkit ≥ 2025.9` | aucune |
| Apprentissage | `tensorflow 2.12` | `torch ≥ 2.8` | aucune |
| Numpy | `< 1.24` | récent | aucune |

Ces jeux de dépendances **ne peuvent pas cohabiter dans un même
interpréteur**. Il n'existe aucune combinaison de versions qui satisfasse les
deux.

**La solution retenue :** trois environnements séparés, et les prédicteurs ne
sont *jamais importés* dans le processus de l'orchestrateur. Chacun a un script
autonome lancé en sous-processus avec son propre interpréteur, et l'échange se
fait par fichiers.

```
orchestrateur                       Python 3.13 (système), stdlib seule
   │
   ├─ subprocess ──► envs/agextend-conda/python.exe  -I  workers/agextend_worker.py
   │                 Python 3.8, tensorflow 2.12, rdkit 2022.3.1
   │
   └─ subprocess ──► envs/admet/Scripts/python.exe   -I  workers/admet_worker.py
                     Python 3.12, torch, rdkit récent, admet-ai
```

**Conséquence importante : `src/pipeline/` n'importe que la bibliothèque
standard.** Pas de pandas, pas de rdkit. C'est ce qui permet à
`python run.py doctor` de fonctionner sur une machine où *rien* n'est
installé — et donc d'expliquer ce qui manque. Un orchestrateur qui importerait
pandas planterait avant d'avoir pu diagnostiquer quoi que ce soit.

**Détail qui a son importance :** `run_command` retire `PYTHONPATH`,
`PYTHONHOME` et `PYTHONSTARTUP` de l'environnement du sous-processus, et le
lance avec `-I` (mode isolé). Sans cela, un `PYTHONPATH` hérité fait importer
les paquets du *mauvais* environnement — panne classique, et très difficile à
diagnostiquer puisque l'erreur apparaît loin de sa cause.

---

## 3. Le flux de données, étape par étape

```
bdd/input/*.{sdf,mol2,pdb,xyz,cml,smi,csv,xlsx,…}
        │
        │  ÉTAPE 1 — Open Babel : obabel -ocan --unique
        ▼
bdd/smi canonisé/*.smi               SMILES canoniques Open Babel
        │
        │  ÉTAPE 2 — normalisation : mol_id, smiles, métadonnées
        ▼
bdd/csv/*.csv                        contrat d'entrée des prédicteurs
        │                      ╲
        │  ÉTAPE 3 — AgeXtend    ╲  ÉTAPE 4 — ADMET-AI
        ▼  (Python 3.8)           ▼  (Python 3.12)
work/agextend/<base>_agextend.csv   work/admet/<base>_admet.csv
        ╲                        ╱
         ╲  ÉTAPE 5 — jointure sur le SMILES canonique
          ▼
results/<base>_merged_<run_id>.csv
results/<base>_merged_<run_id>.manifest.json
```

### Étape 1 — Open Babel → SMILES canonique

`src/pipeline/steps/ingest.py`

Appelle `obabel <source> -ocan -O <sortie>.smi`, avec `--unique` (retire les
doublons de structure) et les titres de molécules quand le fichier en porte.

Trois subtilités :

- **Les formats lisibles ne sont pas codés en dur.** `readable_formats()`
  interroge `obabel -L formats` à l'exécution, et retombe sur
  `[openbabel] fallback_formats` si l'exécutable n'est pas interrogeable. Un
  Open Babel compilé sans un format n'est donc jamais annoncé à tort.
- **Les fichiers tabulaires (`.csv`, `.tsv`, `.xlsx`) sautent cette étape** :
  ils n'ont pas de structure à convertir, leurs SMILES seront canonisés à
  l'étape 2.
- **Repli si `obabel` manque :** un `.smi` ou `.txt` contient déjà des SMILES,
  on l'utilise tel quel en journalisant un avertissement explicite (les SMILES
  ne sont alors pas garantis canoniques, ce qu'AgeXtend exige). Pour un format
  binaire — `sdf`, `pdb`, `mol2` — l'absence d'`obabel` reste une erreur
  franche : il n'y a aucun SMILES à récupérer.

### Étape 2 — Normalisation en CSV

`src/pipeline/steps/to_csv.py`

Produit le **contrat d'entrée** des prédicteurs : un CSV avec au minimum une
colonne `smiles` (canonique) et une colonne `mol_id`, les autres colonnes du
fichier source étant conservées comme métadonnées.

Cette étape fait plus que changer de format :

- elle lit `.smi`, `.csv`, `.tsv` et `.xlsx` (ce dernier sans dépendance
  externe : un `.xlsx` est un zip de XML, décompressé avec la stdlib) ;
- elle **recanonise les CSV ajoutés à la main**. C'est indispensable : un
  SMILES copié depuis PubChem n'est pas le SMILES canonique d'Open Babel, et
  la jointure de l'étape 5 se fait sur cette chaîne exacte ;
- **la remise en correspondance ligne par ligne** : l'indice de ligne est
  passé comme *titre de molécule* à `obabel`, puis relu dans la sortie. Chaque
  SMILES canonique retrouve donc sa ligne d'origine et ses métadonnées, même
  quand Open Babel rejette certaines molécules au milieu du fichier. Sans
  cela, un seul rejet décalerait tout le reste du fichier.

### Étapes 3 et 4 — Les deux prédicteurs

`src/pipeline/steps/predict.py`

Construit la ligne de commande, choisit le bon interpréteur, lance le worker,
récupère un CSV. Aucun import du module prédicteur dans ce processus.

Deux mécanismes y sont attachés :

- **`_progress()`** relaie la sortie du worker vers le journal, mais **une
  ligne toutes les 2 secondes au maximum**. AgeXtend et ADMET-AI émettent des
  barres de progression `tqdm` extrêmement bavardes : tout relayer rendrait le
  journal illisible, ne rien relayer fait passer une étape de plusieurs heures
  pour un blocage.
- **`_tfhub_env()`** pointe `TFHUB_CACHE_DIR` vers `modules/tfhub_cache`. Voir
  §9 pour le détail du problème qu'il résout. Si le cache est absent, la
  variable n'est pas posée du tout (plutôt que de forcer un dossier vide) et un
  avertissement nommant `python run.py precharger` est journalisé.

La lecture de la sortie des workers se fait par blocs non bufferisés
(`_stream_output` dans `envs.py`), et le découpage en lignes se fait sur `\r`
autant que sur `\n` : les barres de progression `tqdm` ne reviennent jamais à
la ligne, et sans cela aucune progression ne serait visible avant la fin.

### Étape 5 — Fusion

`src/pipeline/steps/merge.py`

Jointure `outer` sur la colonne `smiles`, avec préfixage des colonnes
(`agex_`, `admet_`) pour éviter les collisions de noms.

- **`outer`** : une molécule présente d'un seul côté est conservée, cellules
  vides du côté manquant. Si un prédicteur échoue sur une partie du fichier, on
  garde ce qui a marché.
- **Le filtre géroprotecteur.** `[agextend] keep = "geroprotective"` ne garde
  que le statut anti-âge global et les 9 hallmarks (AIC, CS, DNS, EA, GI, LP,
  MD, SCE, TA). Le filtre est lexical, avec une liste d'exclusion pour les
  blocs toxicité, CYP, BindingDB et Lipinski. **Garde-fou :** si aucune colonne
  ne correspond — par exemple parce qu'une nouvelle version d'AgeXtend a
  renommé ses sorties — toutes les colonnes sont conservées et un
  avertissement est journalisé, plutôt que de produire un CSV silencieusement
  vide. `keep = "all"` désactive le filtre.
- **Le manifeste.** Chaque CSV fusionné est accompagné d'un
  `*.manifest.json` : identifiant du run, fichiers sources réellement
  utilisés, nombre de molécules, liste des colonnes, et le drapeau `mock`. Un
  résultat sans son manifeste est un résultat dont on ne sait pas ce qu'il
  contient.

### Reprise sur incident

Chaque étape compare la date de modification de sa sortie à celle de son
entrée. Avec `[run] resume = true` (le défaut), relancer `all` après un échec
d'ADMET-AI ne refait ni Open Babel, ni la normalisation, ni AgeXtend.
`--force` ignore ce mécanisme.

---

## 4. Chaque dossier et son rôle

```
projet_yes_v2/
├── run.py                   point d'entrée unique
├── lancer_interface.bat     lanceur Windows sans console
├── README.md
├── config/
│   ├── config.toml          tous les réglages, commentés
│   └── secrets.toml         clé de licence AgeXtend (non versionné)
├── docs/                    cette documentation
├── bdd/
│   ├── input/               VOS fichiers bruts, tout format
│   ├── smi canonisé/        sortie de l'étape 1
│   └── csv/                 sortie de l'étape 2
├── work/
│   ├── agextend/            sortie brute d'AgeXtend
│   ├── admet/               sortie brute d'ADMET-AI
│   └── legacy/              anciens résultats récupérés par `migrer`
├── results/                 UNIQUEMENT les CSV fusionnés + manifestes
├── logs/
│   ├── <date>_<heure>.log   un journal par exécution
│   ├── agextend/            sortie console brute, par fichier traité
│   └── admet/
├── modules/
│   ├── tfhub_cache/         25 modèles Signaturizer (~1 Go)
│   ├── reference/           fichiers de référence internes d'ADMET-AI
│   └── (sources tierces de référence)
├── envs/
│   ├── agextend-conda/      environnement conda Python 3.8 (64 bits)
│   ├── admet/               venv Python 3.12
│   ├── requirements-*.txt   dépendances par environnement
│   └── environment-*.yml    équivalents conda
├── scripts/
│   └── setup_envs.ps1|.sh   installation des environnements
├── src/pipeline/            le code
└── tests/test_pipeline.py   tests sans Open Babel ni licence
```

**Les règles de séparation**, qui sont le point le plus important de cette
organisation :

| Dossier | Garantie |
|---|---|
| `bdd/` | **uniquement des données d'entrée** — rien de généré par les prédicteurs |
| `work/` | **jetable et reconstructible** — on peut le supprimer entièrement |
| `results/` | **uniquement des résultats fusionnés** — jamais de sortie brute d'un module |
| `logs/` | jetable |
| `modules/` | données et sources **tierces**, jamais du code du projet |
| `envs/` | installations Python, jamais versionné |

### `modules/` vs `envs/` — pourquoi les deux

La question revient souvent, parce que les deux semblent contenir « AgeXtend »
et « ADMET-AI ». Ils contiennent deux choses différentes :

- **`envs/`** contient les **installations exécutables** : les interprètes et
  les paquets installés par pip. C'est ce qui *tourne*. Reconstructible à tout
  moment depuis les `requirements-*.txt`, et non versionné (~3,7 Go).
- **`modules/`** contient des **données et des sources de référence** que pip
  ne fournit pas :
  - `tfhub_cache/` — les 25 modèles Signaturizer qu'AgeXtend télécharge
    normalement à l'exécution. Sans eux, AgeXtend ne fonctionne pas hors
    ligne (§9). **Ce dossier est indispensable**, ce n'est pas un doublon
    d'`envs/`.
  - `reference/` — les fichiers de percentiles DrugBank d'ADMET-AI, qui
    traînaient dans `bdd/` dans la version précédente alors que ce ne sont pas
    des bases d'entrée.
  - les sources tierces récupérées de l'ancien projet, gardées pour
    référence (lire le code d'AgeXtend est parfois le seul moyen de comprendre
    son comportement).

---

## 5. Chaque module du code

### Le socle

| Fichier | Lignes | Rôle |
|---|---|---|
| `run.py` | 33 | ajoute `src/` au `sys.path`, vérifie Python ≥ 3.11, appelle `cli.main()`. Aucun `pip install -e` nécessaire, et le script marche depuis n'importe quel répertoire courant. |
| `config.py` | 258 | lecture de `config.toml` + `secrets.toml`, valeurs par défaut, surcharges par variables d'environnement, et les propriétés de chemins (`config.csv_dir`, …). |
| `errors.py` | 49 | hiérarchie d'exceptions. Chaque erreur porte un **message** *et* un **indice de résolution** : `PipelineError`, `ConfigError`, `EnvironmentMissing`, `ToolMissing`, `LicenseMissing`, `StepFailed` (qui garde en plus les 25 dernières lignes du journal). |
| `logging_setup.py` | 41 | un fichier de journal par exécution, nommé par `run_id`. |
| `envs.py` | 340 | localise les interpréteurs et l'exécutable `obabel`, lance les sous-processus. Le cœur technique du projet. |
| `tabular.py` | 105 | lecture/écriture CSV avec le module `csv` de la stdlib, écriture **atomique** (`.tmp` puis `os.replace`) : un run interrompu ne laisse jamais de fichier tronqué dans `results/`. |

### L'enchaînement

| Fichier | Lignes | Rôle |
|---|---|---|
| `pipeline.py` | 219 | `process_file()` enchaîne les 5 étapes pour un fichier ; `run()` boucle sur une liste de fichiers. Un échec sur un fichier n'arrête pas les autres : il est consigné dans `FileOutcome.errors`. |
| `cli.py` | 255 | argparse avec sous-commandes. Les options globales (`--mock`, `--force`, `-v`, `--root`) sont acceptées **avant et après** la sous-commande, grâce à un parser `parents=[common]` partagé. |
| `gui.py` | 530 | l'interface tkinter (§8). |
| `doctor.py` | 193 | le diagnostic (voir plus bas). |

### Les cinq étapes — `src/pipeline/steps/`

| Fichier | Lignes | Rôle |
|---|---|---|
| `ingest.py` | 162 | étape 1, et `list_inputs()` / `readable_formats()` utilisés partout ailleurs. |
| `to_csv.py` | 235 | étape 2 : lecture multi-format, canonisation, remise en correspondance. |
| `predict.py` | 193 | étapes 3 et 4 : construction des commandes, progression, cache TF-Hub. |
| `merge.py` | 190 | étape 5 : jointure, filtre géroprotecteur, manifeste. |

### Les utilitaires

| Fichier | Rôle |
|---|---|
| `precharge.py` | télécharge les 25 modèles Signaturizer en HTTPS dans `modules/tfhub_cache`. Reprenable, vérifie le nombre magique gzip de chaque archive, nettoie les dossiers temporaires en cas d'échec. |
| `migrate.py` | reprend les données d'un ancien `projet_yes` : copie les bases, range les anciens résultats non fusionnés dans `work/legacy/`, sort les fichiers de référence ADMET-AI de `bdd/`. Ne supprime **rien** dans l'ancien dossier. |

### `doctor.py` — le diagnostic

`python run.py doctor` (ou le bouton **Diagnostic**) vérifie, sans rien
modifier :

1. la version de l'interpréteur de l'orchestrateur ;
2. l'existence et le contenu des dossiers de travail ;
3. `obabel` : trouvé, version, formats lisibles ;
4. pour chaque environnement de prédicteur : l'interpréteur existe, sa version
   est la bonne, et chaque module critique s'importe
   (`pandas`, `rdkit`, `signaturizer` pour AgeXtend ;
   `pandas`, `rdkit`, `admet_ai` pour ADMET-AI) ;
5. la présence d'une clé de licence AgeXtend ;
6. la présence des données de `modules/`.

Chaque vérification rend `OK`, `ATTENTION` ou `ÉCHEC`, avec la commande à
lancer pour corriger. Le rapport se termine par le compte des problèmes
bloquants — et rappelle que `--mock` reste disponible.

C'est le réflexe à avoir devant toute panne : **`doctor` avant tout le
reste.**

---

## 6. Les deux workers

`src/pipeline/workers/` contient les deux scripts lancés *dans*
l'environnement de chaque module. Ce sont les seuls fichiers du projet qui
importent pandas, rdkit, tensorflow ou torch.

**Contraintes qu'ils doivent respecter :**

- **`agextend_worker.py` doit rester compatible Python 3.8** : pas de
  `X | None`, pas de `match`, pas de syntaxe plus récente. C'est le piège
  numéro un en modifiant ce fichier.
- Ils n'importent **jamais** le paquet `pipeline` — ils ne sont pas dans son
  `sys.path`, et ne doivent pas en dépendre.
- L'échange se fait **par fichiers** : CSV en entrée, CSV + rapport JSON en
  sortie. Pas de `pickle`, pour que tout reste lisible et comparable.

### `agextend_worker.py` (260 lignes)

- `import_predictor()` donne la **priorité au paquet pip installé**, avec repli
  sur les sources de `modules/` et avertissement explicite. L'ordre compte : la
  licence d'AgeXtend passe par `importlib.resources` et ne peut pas fonctionner
  si le module est importé depuis un dossier de sources quelconque — c'est ce
  qui cassait dans la version précédente.
- `flatten()` aplatit la sortie d'AgeXtend en CSV. AgeXtend renvoie des
  structures imbriquées, et `bulk_predict` écrit des `.pkl` non fusionnables :
  on utilise donc `featurize` + `predict`, puis on aplatit.
- `--mock` produit une sortie factice déterministe de la bonne forme.

### `admet_worker.py` (173 lignes)

Plus court : ADMET-AI expose une API directe qui rend déjà un tableau. Le
worker lit les SMILES, appelle le modèle, écrit le CSV et un rapport JSON.

---

## 7. La configuration

### `config/config.toml`

Tous les réglages, chacun commenté dans le fichier. Rien n'est obligatoire :
chaque valeur a un défaut dans `DEFAULTS`, au début de `config.py`. Les
sections :

| Section | Contenu |
|---|---|
| `[paths]` | les 7 dossiers de travail, relatifs à la racine |
| `[openbabel]` | chemin de l'exécutable, format de sortie (`can`), `--unique`, titres, formats de repli |
| `[smiles]` | nom des colonnes produites, et noms acceptés en lecture |
| `[agextend]` | environnement, licence, modules optionnels (`probs`, `hc`, `ts`, `bdl`), taille de lot, cache TF-Hub, préfixe, filtre `keep` |
| `[admet]` | environnement, préfixe, `keep`, percentiles DrugBank, taille de lot |
| `[merge]` | clé de jointure, type de jointure, suffixe, manifeste |
| `[environments.*]` | **comment chaque étape est exécutée** (voir ci-dessous) |
| `[run]` | validation des SMILES, mode simulation, reprise |

### `[environments.*]` — quatre façons de désigner un interpréteur

| `kind` | Signification |
|---|---|
| `venv` | interpréteur dans `envs/<name>/` |
| `conda` | environnement conda **nommé**, cherché via `conda env list` |
| `system` | l'interpréteur courant (réservé à `core`) |
| `path` | chemin explicite, déduit automatiquement dès que `python = "…"` est renseigné |

C'est ce qui rend le projet portable sans rien réécrire : sur cette machine,
`agextend` est déclaré `kind = "venv"` mais avec un `python` explicite pointant
vers `envs/agextend-conda/python.exe` — la valeur explicite gagne toujours.

### `config/secrets.toml`

Non versionné (`.gitignore`). Contient la clé de licence AgeXtend :

```toml
[agextend]
license_key = "VOTRE_CLE"
```

Ordre de priorité pour la clé : variable d'environnement `AGEXTEND_LICENSE`,
puis la valeur de configuration (`secrets.toml` surchargeant `config.toml`).

### Variables d'environnement reconnues

| Variable | Équivaut à |
|---|---|
| `AGEXTEND_LICENSE` | `[agextend] license_key` |
| `PROJET_YES_OBABEL` | `[openbabel] executable` |
| `PROJET_YES_MOCK` | `[run] mock` |
| `PROJET_YES_RESULT_DIR` | `[paths] result_dir` |
| `PROJET_YES_WORK_DIR` | `[paths] work_dir` |

---

## 8. L'interface graphique

`python run.py gui`, ou `lancer_interface.bat`, ou le raccourci du bureau.

### Disposition

- **Colonne de gauche — Bases disponibles.** La liste des fichiers, en trois
  groupes étiquetés qui suivent exactement les étapes du flux :
  `1. AVANT OPEN BABEL`, `2. SORTIE OPEN BABEL (.smi canoniques)`,
  `3. CSV NORMALISÉS (prêts pour les prédicteurs)`. Les en-têtes sont grisés et
  non sélectionnables. En dessous : **Actualiser**,
  **Importer pour Open Babel…**, **Importer un CSV…** (deux boutons distincts
  parce que les filtres de fichiers et le dossier de destination diffèrent),
  **Ouvrir bdd/input**.
- **Étapes à exécuter.** Une case par étape : on peut ne lancer qu'Open Babel,
  ou relancer uniquement ADMET-AI sur un CSV existant. Plus deux options :
  *Mode simulation* et *Forcer le recalcul*.
- **Barre d'actions.** **Exécuter les étapes cochées** /
  **Ajouter une licence AgeXtend** / **Formats Open Babel** /
  **Ouvrir results/** / **Diagnostic**.
- **Résultats fusionnés.** Double-clic pour ouvrir un CSV avec l'application
  système.
- **Journal** et barre d'état avec un **compteur de temps écoulé**.

### Trois mécanismes à connaître si vous modifiez `gui.py`

**L'injection de dépendances.** `launch()` importe tkinter, puis passe `tk`,
`ttk`, `filedialog` et `messagebox` en paramètres à `_App.__init__`. Le module
`gui.py` est donc **importable sur une machine sans tkinter** — utile pour les
tests, et pour que l'absence de tkinter donne un message clair au lieu d'une
pile d'exceptions à l'import.

**Le journal thread-safe.** Le travail tourne dans un thread séparé, sinon la
fenêtre se figerait pendant des heures. Mais tkinter n'est pas thread-safe :
on ne peut toucher aux widgets que depuis le thread principal. Le thread de
travail écrit donc dans une `queue.Queue`, et `_pump()` — rappelée
périodiquement par `root.after()` — la vide dans le widget `Text`. `_pump()`
met aussi à jour le compteur `MM:SS` de la barre d'état : c'est le seul signe
visible que la pipeline n'est pas bloquée pendant les longues itérations.

**Le bouton de licence.** `add_license()` demande la clé, prévient qu'elle est
liée au nom de la machine, puis **valide la clé dans l'environnement 3.8 avant
de l'écrire** sur le disque — pas l'inverse : écrire d'abord laisserait une
clé invalide en place. La validation demande deux appels successifs, parce que
`Predictor.license(cle)` se contente d'afficher un message sans rien renvoyer,
alors que `Predictor.license()` sans argument renvoie `'GO'` ou `'STOP'`.
L'appel passe par `subprocess` directement, et non par `envs.run_command`, car
celui-ci journalise la commande complète — donc la clé — en clair. Enfin,
`_write_secret()` relit `secrets.toml` avec `tomllib`, sauvegarde le fichier en
`.toml.bak` s'il est illisible, et le réécrit en préservant les autres
sections.

---

## 9. Les outils tiers : AgeXtend, ADMET-AI, Open Babel

### Open Babel

Un **logiciel**, pas un paquet Python : il faut l'installer séparément
(`conda install -c conda-forge openbabel`, `apt install openbabel`,
`brew install open-babel`, ou l'installeur Windows). `find_openbabel()` le
cherche dans cet ordre : valeur explicite de `config.toml` → `PATH` →
environnements du projet → emplacements usuels de la plateforme.

### ADMET-AI

MIT, Swanson *et al.*, *Bioinformatics* 2024. Installation pip simple ; **les
poids des modèles arrivent avec le paquet**, pas avec les sources. Si le
diagnostic dit « Les modèles ADMET-AI sont introuvables », c'est généralement
que le paquet a été installé depuis des sources plutôt que depuis PyPI :
`pip install --force-reinstall admet-ai`.

### AgeXtend — les trois pièges

C'est l'outil qui demande le plus d'attention.

**1. La licence est liée à la machine, pas à la personne.** La clé est dérivée
de façon déterministe du `socket.gethostname()` par un chiffrement de type
César (+2 sur les lettres, +2 sur les chiffres). Conséquences concrètes :

- une clé obtenue sur un PC **ne fonctionne pas** sur un autre ;
- plusieurs personnes sur la *même* machine utilisent la *même* clé ;
- une même personne sur deux machines a besoin de **deux** clés ;
- renommer la machine invalide la clé.

Le bouton **Ajouter une licence AgeXtend** existe pour que chaque poste puisse
saisir la sienne sans toucher au code.

**2. Les modèles Signaturizer, et le portail captif.** AgeXtend passe par
`signaturizer`, qui demande 25 modèles TensorFlow Hub à `chemicalchecker.com`
**en HTTP simple**, à l'exécution. Derrière un portail captif — wifi d'école,
d'hôtel — la requête est détournée vers la page de connexion du portail.
`tarfile` tente alors de décompresser du HTML et échoue sur
`invalid header` : une erreur qui ne dit rien de sa vraie cause, et qu'on
attribue naturellement à la licence.

La parade : TensorFlow Hub ne vérifie qu'**une seule chose** pour réutiliser un
modèle — que le dossier nommé `sha1(url).hexdigest()` existe dans son cache.
`precharge.py` télécharge donc les 25 modèles **en HTTPS** (que le portail ne
peut pas intercepter) et les range sous le nom de hash que TF-Hub attend pour
l'URL *HTTP*. `_tfhub_env()` pointe `TFHUB_CACHE_DIR` dessus, et AgeXtend
tourne entièrement hors ligne.

Le téléchargement utilise `curl` avec `-C -` (reprise),
`--retry 20 --retry-all-errors`, et surtout
`--speed-limit 10000 --speed-time 30` : les réseaux filtrants ont la mauvaise
habitude de **cesser d'émettre sans fermer la connexion**, et sans cette
option `curl` attend alors son `--max-time` complet avant d'abandonner.

**3. La lenteur.** Voir §11.

### Statut légal

AgeXtend est gratuit pour les institutions académiques mais exige une clé, et
sa licence commerciale est séparée. Open Babel est en GPL v2, ADMET-AI en MIT.
Les prédictions de ces modèles sont **indicatives** : elles n'ont valeur ni de
validation expérimentale, ni d'évaluation de sécurité.

---

## 10. Décisions de conception et leurs raisons

| Décision | Raison |
|---|---|
| L'orchestrateur n'utilise que la stdlib | `doctor` doit fonctionner sur une machine vide, pour pouvoir dire ce qui manque |
| Les prédicteurs tournent en sous-processus | leurs dépendances sont incompatibles (§2) |
| Échange par fichiers CSV, pas par `pickle` | lisible, comparable, inspectable à la main |
| Jointure sur le SMILES canonique Open Babel | seule clé commune fiable entre les deux outils ; d'où la recanonisation systématique |
| Écriture atomique (`.tmp` puis `os.replace`) | un run interrompu ne laisse jamais de CSV tronqué dans `results/` |
| Un manifeste JSON par résultat | un résultat dont on ignore la provenance est inutilisable |
| Un mode `--mock` de bout en bout | permet de développer et de valider le câblage sans licence ni modèles |
| Chaque erreur porte un indice de résolution | « ça a échoué » sans la commande à lancer fait perdre des heures |
| Reprise par comparaison de dates | relancer après un échec ne doit pas refaire des heures de calcul |
| `work/` séparé de `results/` | on doit pouvoir supprimer tous les intermédiaires sans perdre un résultat |
| `-I` + nettoyage de `PYTHONPATH` | sinon un `PYTHONPATH` hérité fait importer le mauvais environnement |
| Détection du séparateur CSV | un export Excel français est séparé par des `;` ; voir le dépannage §13 |

---

## 11. Performances et limites connues

### AgeXtend : environ 8 secondes par molécule

Mesuré sur cette machine : **774 secondes pour 99 molécules**, soit
~7,8 s/molécule. C'est la limite pratique du projet.

| Molécules | Durée AgeXtend |
|---|---|
| 100 | ~13 minutes |
| 1 000 | ~2 heures |
| 10 000 | ~22 heures |
| 80 000 | **~7 jours** |

Un fichier de 80 000 molécules n'est pas traitable en un seul bloc.
Découpez-le, et profitez de la reprise : chaque morceau terminé n'est pas
recalculé.

ADMET-AI est beaucoup plus rapide : des dizaines de milliers de molécules par
heure.

### Place disque

| Élément | Taille |
|---|---|
| `envs/` (les deux environnements) | ~3,7 Go |
| `modules/tfhub_cache/` | ~1,1 Go (dont `_archives/` ~500 Mo, supprimable après pré-chargement) |

### Autres limites

- Un gros `.xlsx` est lu entièrement en mémoire.
- La parallélisation des prédicteurs n'est pas implémentée : un fichier à la
  fois, séquentiellement.
- **La clé de licence apparaît en clair dans `logs/agextend/*.log`**, parce que
  `envs.run_command` journalise la ligne de commande complète, qui contient
  `--license <clé>`. Sans conséquence si les journaux restent locaux ; à
  corriger avant de partager un dossier `logs/` ou de publier le projet.

---

## 12. Comment modifier le projet

### Ajouter un format d'entrée

Rien à faire s'il est lu par Open Babel : la liste est obtenue à l'exécution.
Vérifiez avec `python run.py formats` ou le bouton **Formats Open Babel**.

### Ajouter une colonne au résultat

Si elle vient d'un prédicteur : elle est déjà là, sauf si le filtre
géroprotecteur l'écarte. Mettez `[agextend] keep = "all"` pour tout voir,
puis ajustez `GEROPROTECTIVE_KEYS` / `GEROPROTECTIVE_EXCLUDE` dans
`steps/merge.py`.

### Ajouter un troisième prédicteur

Le projet est construit pour ça :

1. déclarez son environnement dans `[environments.<nom>]` ;
2. écrivez `src/pipeline/workers/<nom>_worker.py` sur le modèle
   d'`admet_worker.py` (CSV en entrée, CSV + rapport JSON en sortie, aucun
   import de `pipeline`) ;
3. ajoutez un `run_<nom>()` dans `steps/predict.py` ;
4. branchez-le dans `pipeline.process_file()` et dans `describe_steps()` ;
5. ajoutez sa sous-commande dans `cli.py` et son entrée dans `STEP_LABELS`
   (`gui.py`) ;
6. ajoutez sa vérification dans `doctor.py`.

### Changer un chemin de dossier

Dans `[paths]` de `config.toml`. **Sauf `config/` lui-même** :
`find_project_root()` identifie la racine du projet par la présence simultanée
de `config/` et de `src/`. Déplacer `config/` demanderait de modifier cette
fonction.

### Lancer les tests

```powershell
python -m pytest tests -q
# ou, sans pytest installé :
python tests/test_pipeline.py
```

Les tests tournent sans Open Babel, sans licence et sans les environnements des
prédicteurs.

---

## 13. Dépannage raisonné

**Le réflexe, toujours : `python run.py doctor`.**

### Messages d'erreur et leur cause

| Message | Cause réelle et correction |
|---|---|
| `projet_yes a besoin de Python 3.11` | vous lancez `run.py` avec un Python trop ancien. Les modules gardent leurs propres versions ; seul le lanceur demande 3.11+ |
| `Open Babel (obabel) est introuvable` | installez-le, ou renseignez `[openbabel] executable` |
| `L'environnement 'agextend' n'est pas installé` | voir le démarrage rapide §A.3, ou `--mock` en attendant |
| `L'interpréteur déclaré pour 'agextend' est introuvable` | le chemin absolu de `config.toml` ne correspond plus (projet déplacé, autre machine) |
| `AgeXtend n'est pas licencié` | bouton **Ajouter une licence AgeXtend**, ou `secrets.toml` |
| `tarfile: invalid header` / `invalid literal for int() with base 8` | **ce n'est pas la licence** : ce sont les modèles Signaturizer bloqués par le réseau. `python run.py precharger` |
| `Les modèles ADMET-AI sont introuvables` | `pip install --force-reinstall admet-ai` dans l'environnement `admet` |
| `Aucune colonne SMILES dans …` | séparateur ou nom de colonne ; voir ci-dessous |
| `ModuleNotFoundError: No module named 'pandas'` | l'environnement du worker est incomplet — souvent parce qu'un `pip install` tournait encore |
| L'interface ne s'ouvre pas | tkinter manquant (`apt install python3-tk`, `brew install python-tk`) ; la ligne de commande reste utilisable |
| Un module échoue, l'autre pas | normal : la fusion a lieu avec ce qui est disponible. Voyez `logs/` et le manifeste |

### Les SMILES ne sont pas trouvés dans un CSV — liste complète des causes

Par ordre de fréquence observée :

1. **Le séparateur est un point-virgule** (export Excel en configuration
   française). C'était le cas le plus vicieux : lu comme une virgule, le
   fichier entier devenait **une seule colonne** nommée `SMILES;;;` — et comme
   `smiles` est une sous-chaîne de `smiles;;;`, la détection de colonne
   *réussissait*. Chaque valeur emportait alors ses `;;;`, et l'échec
   n'apparaissait que bien plus loin, à l'analyse chimique.
   → `detect_delimiter()` dans `tabular.py` règle le cas pour `,`, `;`, tab
   et `|`.
2. **La colonne porte un autre nom** (`Canonical_SMILES`, `structure`, `smi`).
   → renommez-la, ou ajoutez le nom à `[smiles] accepted_columns`.
3. **Une ligne de titre avant l'en-tête** — fréquent dans les fichiers FDA.
   Toutes les colonnes apparaissent comme `Unnamed`.
   → supprimez la ligne de titre.
4. **Encodage** : UTF-16 ou UTF-8 avec BOM, qui colle un `﻿` au premier
   nom de colonne. → ré-enregistrez en UTF-8 sans BOM.
5. **Fins de ligne Mac classiques** (`\r` seul) : tout le fichier est vu comme
   une ligne unique.
6. **Colonne vide ou cellules vides** : la colonne est détectée, mais aucune
   molécule n'en sort.
7. **Des noms de molécules au lieu de SMILES** (« aspirine », « quercétine ») :
   la colonne est trouvée, mais rien n'est analysable chimiquement.
8. **Des InChI au lieu de SMILES** : même symptôme.
9. **Un `.xlsx` renommé en `.csv`** : le contenu est du zip binaire.
10. **Un en-tête absent** : la première molécule est prise pour le nom de la
    colonne.

Dans tous les cas, ouvrez le fichier dans un éditeur de texte brut — pas dans
Excel, qui masque précisément ce qu'on cherche à voir.

### Où regarder

| Quoi | Où |
|---|---|
| Déroulé de l'exécution | `logs/<date>_<heure>.log` |
| Sortie console brute d'un prédicteur | `logs/agextend/<base>.log`, `logs/admet/<base>.log` |
| Ce qui a produit un résultat | le `*.manifest.json` à côté du CSV |
| État de l'installation | `python run.py doctor` |
