# projet_yes — pipeline géroprotecteurs

Chaîne complète, de n'importe quel fichier de molécules jusqu'à un CSV unique
contenant les facteurs géroprotecteurs (AgeXtend) et toutes les prédictions
ADMET (ADMET-AI).

```
bdd/input/*.{sdf,mol2,pdb,xyz,cml,...}   tout format lu par Open Babel
        │
        │  1. Open Babel -ocan --unique
        ▼
bdd/smi canonisé/*.smi                   SMILES canoniques Open Babel
        │
        │  2. normalisation (mol_id, smiles, métadonnées)
        ▼
bdd/csv/*.csv                            contrat d'entrée des prédicteurs
        │                     ╲
        │ 3. AgeXtend          ╲ 4. ADMET-AI
        ▼  (env python 3.8)     ▼ (env python 3.11+)
work/agextend/*.csv            work/admet/*.csv
        ╲                     ╱
         ╲   5. fusion sur    ╱
          ▼  le SMILES canonique
results/<base>_merged_<run>.csv   ← seul contenu de results/
```

---

## Documentation

| Fichier | Pour quoi |
|---|---|
| [`docs/01-demarrage-rapide.md`](docs/01-demarrage-rapide.md) | **commencer ici** — installation et première exécution, en commandes à copier |
| [`docs/02-fonctionnement-detaille.md`](docs/02-fonctionnement-detaille.md) | comprendre et modifier le projet : chaque dossier, chaque module, chaque décision |
| ce fichier | résumé, crédits et licences des outils tiers |
| [`docs/architecture.md`](docs/architecture.md) | notes de conception courtes |

---

## 1. Démarrage en 30 secondes

```bash
python run.py doctor        # que manque-t-il ? (ne modifie rien)
python run.py all --mock    # toute la chaîne avec des prédicteurs factices
```

`--mock` remplace AgeXtend et ADMET-AI par des prédicteurs factices
déterministes. **Utile maintenant** : la licence AgeXtend est encore en cours
de demande, et le mode simulation permet de valider le câblage, les colonnes
et la fusion sans attendre. Les fichiers produits portent `"mock": true` dans
leur manifeste, pour ne jamais les confondre avec de vrais résultats.

## 2. Installation

### Prérequis

| Composant | Version | Pourquoi |
|---|---|---|
| Python (lanceur) | **3.11+** | l'orchestrateur lit `config.toml` avec `tomllib` |
| Python 3.8 | pour AgeXtend | imposé par `tensorflow 2.12` / `rdkit 2022.3.1` |
| Python 3.11+ | pour ADMET-AI | imposé par `torch >= 2.8` / `rdkit >= 2025.9` |
| Open Babel | 2.4+ (3.x conseillé) | binaire, pas un paquet Python |

### Les trois environnements

```bash
# Linux / macOS
./scripts/setup_envs.sh
./scripts/setup_envs.sh --conda     # si python3.8 n'est pas installable

# Windows (PowerShell)
.\scripts\setup_envs.ps1
.\scripts\setup_envs.ps1 -UseConda
```

Le script ne touche à rien d'existant, affiche ce qui a échoué et termine par
un `doctor`. Détails et installation manuelle : [`envs/README.md`](envs/README.md).

### Open Babel

```bash
conda install -c conda-forge openbabel   # toutes plateformes
sudo apt install openbabel               # Debian / Ubuntu
brew install open-babel                  # macOS
```
Windows : installeur sur <https://openbabel.org>, puis renseignez le chemin
dans `config/config.toml` → `[openbabel] executable`.

### Licence AgeXtend

AgeXtend est gratuit pour les institutions académiques mais exige une clé,
liée au nom de la machine. Demande : <https://forms.gle/y1sCpSGEAML8XWGGA>.

Une fois la clé reçue, créez `config/secrets.toml` (déjà dans `.gitignore`) :

```toml
[agextend]
license_key = "VOTRE_CLE"
```
ou exportez `AGEXTEND_LICENSE`. En attendant : `--mock`.

## 3. Utilisation

### Interface graphique

```bash
python run.py gui
```
Chaque étape a sa case à cocher : on peut ne lancer qu'Open Babel, ne relancer
qu'ADMET-AI sur un CSV existant, ou enchaîner les cinq. Le journal s'affiche
dans la fenêtre, le bouton **Diagnostic** rejoue le `doctor`, et la case
**mode simulation** permet de travailler sans licence.

### Ligne de commande

```bash
python run.py doctor                 # diagnostic
python run.py formats                # formats réellement lus par votre Open Babel
python run.py list                   # bases, .smi, CSV, résultats

python run.py obabel                 # étape 1 sur tout bdd/input
python run.py obabel ma_base.sdf     # ou sur un fichier
python run.py csv                    # étape 2
python run.py agextend               # étape 3
python run.py admet                  # étape 4
python run.py merge                  # étape 5
python run.py all                    # les cinq, sur tout

python run.py all --mock --force -v  # tout recalculer en simulation, bavard
```

Toute étape dont la sortie est plus récente que son entrée est sautée
(`[run] resume`) ; `--force` l'ignore.

### Ce que contient le CSV fusionné

| Préfixe | Origine | Contenu |
|---|---|---|
| *(aucun)* | base d'entrée | `smiles` (canonique), `mol_id`, métadonnées |
| `agex_` | AgeXtend | `Anti_Aging_Status` / `Prob`, et les 9 hallmarks du vieillissement (AIC, CS, DNS, EA, GI, LP, MD, SCE, TA) |
| `admet_` | ADMET-AI | toutes les prédictions + propriétés physico-chimiques + percentiles DrugBank |

Pour obtenir **tout** AgeXtend (toxicité, cibles BindingDB, Lipinski) :
`[agextend] keep = "all"` dans `config/config.toml`.

À côté de chaque CSV, un `*.manifest.json` enregistre le run, les sources, le
nombre de molécules, les colonnes et le drapeau `mock`.

## 4. Organisation

```
run.py                  point d'entrée unique (aucun pip install requis)
config/config.toml      tous les réglages, commentés
config/secrets.toml     clé de licence (non versionné)
bdd/input/              fichiers bruts déposés par l'utilisateur
bdd/smi canonisé/       .smi canoniques produits par Open Babel
bdd/csv/                CSV normalisés (ou ajoutés à la main)
work/                   sorties intermédiaires par module — jetable
results/                UNIQUEMENT les CSV fusionnés + manifestes
logs/<run_id>.log       un journal par exécution
modules/                sources tierces (agextend, admet_ai, openbabel)
envs/                   environnements Python + requirements
scripts/                installation des environnements, migration
src/pipeline/           code de la pipeline
  ├── config.py envs.py doctor.py tabular.py errors.py
  ├── steps/            les cinq étapes
  ├── workers/          scripts lancés DANS l'env de chaque module
  ├── cli.py gui.py pipeline.py
tests/                  tests sans Open Babel ni licence
```

Règle de séparation : `work/` est jetable et reconstructible, `results/` ne
contient que des résultats fusionnés, `bdd/` ne contient que des données
d'entrée (les fichiers de référence internes à ADMET-AI vivent dans
`modules/reference/`).

## 5. Migration depuis l'ancien zip

```bash
python run.py migrer /chemin/vers/ancien/projet_yes
```
Copie les bases et les modules, range les anciens résultats non fusionnés dans
`work/legacy/`, et déplace les fichiers de référence ADMET-AI hors de `bdd/`.
L'ancien dossier n'est pas modifié.

## 6. Ce qui a été corrigé

| Défaut de la version précédente | Correction |
|---|---|
| Les deux modules lancés avec le même interpréteur (`sys.executable`, `shutil.which`) alors que leurs dépendances sont incompatibles | trois environnements déclarés dans `config.toml`, résolus par `envs.py`, venv **ou** conda **ou** chemin explicite |
| `os.startfile` → plantage hors Windows | ouverture multiplateforme (`open`, `xdg-open`, `startfile`) |
| Étape Open Babel absente de l'interface, alors que c'est la 1re étape | étapes 1 et 5 présentes, chacune lançable seule |
| Formats d'entrée codés en dur dans une constante | liste obtenue à l'exécution via `obabel -L formats` |
| CSV ajoutés à la main non recanonisés, alors qu'AgeXtend n'est valide que sur du canonique Open Babel | recanonisation systématique, avec remise en correspondance ligne par ligne |
| `Predictor` importé depuis `src/codes` → la licence (`importlib.resources`) ne peut pas fonctionner | priorité au paquet pip installé, repli sur les sources avec avertissement explicite |
| Sorties `.pkl` de `bulk_predict`, non fusionnables | `featurize` + `predict`, aplatissement en CSV, fusion sur le SMILES |
| `Result/` contenait des sorties brutes par module | `work/` pour les intermédiaires, `results/` pour les fusions seules |
| Sources C++ d'Open Babel 2.4.0 embarquées (cmake + compilation) | binaire système ou conda ; les sources restent dans `modules/` pour référence |
| Fichiers de référence ADMET-AI (14 Mo) rangés dans `Bdd/` comme des bases | déplacés dans `modules/reference/` |
| Échecs silencieux, journal perdu, fenêtre figée | journal par run, messages d'erreur avec la solution, travaux en thread, `doctor` |
| `__pycache__` versionné, pas de `.gitignore`, pas de requirements, pas de README | `.gitignore`, requirements par environnement, cette documentation, tests |
| Aucun moyen d'avancer sans la licence AgeXtend | mode `--mock` de bout en bout |

## 7. Dépannage

| Symptôme | Cause et solution |
|---|---|
| `projet_yes a besoin de Python 3.11` | lancez `run.py` avec un Python 3.11+ ; les modules gardent leurs propres versions |
| `Open Babel (obabel) est introuvable` | installez-le (§2) ou renseignez `[openbabel] executable` |
| `L'environnement 'agextend' n'est pas installé` | `./scripts/setup_envs.sh agextend`, ou `--mock` en attendant |
| `AgeXtend n'est pas licencié` | clé dans `config/secrets.toml`, ou `--mock` |
| `Les modèles ADMET-AI sont introuvables` | `pip install --force-reinstall admet-ai` dans l'env `admet` (les poids viennent avec le paquet, pas avec les sources du zip) |
| `Aucune colonne SMILES dans ...` | renommez la colonne en `smiles` ou ajoutez son nom à `[smiles] accepted_columns` |
| L'interface ne s'ouvre pas | tkinter manquant : `sudo apt install python3-tk` / `brew install python-tk` ; la CLI reste utilisable |
| Un module échoue, l'autre pas | la fusion se fait quand même avec ce qui est disponible ; voyez `logs/` et le `*.manifest.json` |

## 8. Tests

```bash
python -m pytest tests -q     # ou : python tests/test_pipeline.py
```
Les tests tournent sans Open Babel, sans licence et sans les environnements des
modules.

## 9. Crédits et licences

- **Open Babel** — GPL v2, <https://openbabel.org>
- **ADMET-AI** — MIT, Swanson et al., *Bioinformatics* 2024, <https://github.com/swansonk14/admet_ai>
- **AgeXtend** — the-ahuja-lab ; gratuit pour l'académique, **clé requise**,
  licence commerciale séparée, <https://github.com/the-ahuja-lab/AgeXtend>

Les prédictions de ces modèles sont indicatives et n'ont pas valeur de
validation expérimentale ni d'évaluation de sécurité.
