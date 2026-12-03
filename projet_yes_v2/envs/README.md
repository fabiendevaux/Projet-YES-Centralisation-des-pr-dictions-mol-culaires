# Environnements Python

Trois environnements isoles, parce que leurs dependances sont incompatibles :

| env        | Python | Role                                | Dependances cles |
|------------|--------|-------------------------------------|------------------|
| `core`     | >= 3.11 | orchestrateur, CLI, interface      | aucune (stdlib)  |
| `agextend` | 3.8     | predictions AgeXtend               | rdkit 2022.3.1, tensorflow 2.12, signaturizer 1.1.11, numpy < 1.24 |
| `admet`    | >= 3.11 | predictions ADMET-AI               | rdkit >= 2025.9, torch >= 2.8, chemprop >= 2.2 |

Le conflit principal : AgeXtend est fige sur `numpy < 1.24` / `rdkit 2022.3.1`
et TensorFlow 2.12 (donc Python <= 3.11, en pratique 3.8), alors que
ADMET-AI exige `rdkit >= 2025.9.5` et `torch >= 2.8` sur Python >= 3.11.
Les installer ensemble casse l'un des deux : c'est ce qui se passait dans la
version precedente du projet, qui lancait les deux modules avec le meme
interpreteur.

Les dossiers `envs/agextend/` et `envs/admet/` sont crees par
`scripts/setup_envs.sh` (Linux/macOS) ou `scripts\setup_envs.ps1` (Windows).
Ils ne sont pas versionnes.

## Installation manuelle

```bash
# AgeXtend (Python 3.8 requis)
python3.8 -m venv envs/agextend
envs/agextend/bin/pip install -r envs/requirements-agextend.txt
envs/agextend/bin/pip install -i https://test.pypi.org/simple/ AgeXtend

# ADMET-AI (Python 3.11+)
python3.11 -m venv envs/admet
envs/admet/bin/pip install -r envs/requirements-admet.txt
```

## Variante conda (recommandee si python3.8 n'est pas installable)

```bash
conda env create -f envs/environment-agextend.yml
conda env create -f envs/environment-admet.yml
```
Puis dans `config/config.toml` :
```toml
[environments.agextend]
kind = "conda"
name = "projet-yes-agextend"

[environments.admet]
kind = "conda"
name = "projet-yes-admet"
```

## Open Babel

Open Babel est un binaire, pas un paquet Python. Il n'est volontairement pas
compile depuis les sources (le zip d'origine embarquait les sources C++ 2.4.0,
qui demandent cmake + un compilateur et une demi-heure de build) :

```bash
conda install -c conda-forge openbabel   # toutes plateformes
sudo apt install openbabel               # Debian/Ubuntu
brew install open-babel                  # macOS
# Windows : installeur sur https://openbabel.org -> puis renseigner
#           [openbabel].executable dans config/config.toml
```
