#!/usr/bin/env python3
"""Reprend les donnees utiles de l'ancien projet (projet_yes/) vers celui-ci.

    python run.py migrer /chemin/vers/ancien/projet_yes

Ce que le script fait :
  - copie les bases d'entree (tout sauf les fichiers de reference d'ADMET-AI)
    vers bdd/input/ ou bdd/csv/ selon leur nature ;
  - copie les sources des modules dans modules/{agextend,admet_ai,openbabel} ;
  - deplace les anciens resultats non fusionnes vers work/legacy/, pour que
    results/ ne contienne que des resultats fusionnes ;
  - ne supprime rien dans l'ancien dossier.
"""

from __future__ import annotations

import shutil
import sys
from pathlib import Path

# Fichiers de reference internes a ADMET-AI : ce ne sont pas des bases
# d'entree, les laisser dans bdd/ etait une erreur de la version precedente.
ADMET_REFERENCE = {
    "drugbank_approved_percentiles.csv",
    "drugbank_approved_percentiles_nervous_system.csv",
    "drugbank_approved.csv",
    "admet.csv",
}

TABULAR = {".csv", ".tsv", ".xlsx", ".xls"}


def copy_tree(source: Path, target: Path, label: str) -> None:
    if not source.is_dir():
        print(f"  - {label} : absent ({source})")
        return
    if target.exists():
        print(f"  - {label} : deja present ({target}), ignore")
        return
    shutil.copytree(source, target, ignore=shutil.ignore_patterns(
        "__pycache__", "*.pyc", ".git", "*.egg-info"))
    print(f"  + {label} -> {target}")


def migrer(ancien: Path, nouveau: Path) -> int:
    """Copie bases, sources et anciens resultats ; ne supprime jamais rien."""
    old: Path = Path(ancien).resolve()
    new: Path = Path(nouveau).resolve()
    if not old.is_dir():
        print(f"Dossier introuvable : {old}", file=sys.stderr)
        return 1

    print(f"Depuis : {old}\nVers   : {new}\n")

    print("Bases de donnees :")
    old_bdd = next((p for p in (old / "Bdd", old / "bdd") if p.is_dir()), None)
    if old_bdd:
        for path in sorted(old_bdd.rglob("*")):
            if not path.is_file():
                continue
            if path.name in ADMET_REFERENCE:
                destination = new / "modules" / "reference" / path.name
                destination.parent.mkdir(parents=True, exist_ok=True)
                shutil.copy2(path, destination)
                print(f"  ~ {path.name} : fichier de reference ADMET-AI -> modules/reference/")
                continue
            folder = new / ("bdd/csv" if path.suffix.lower() in TABULAR else "bdd/input")
            folder.mkdir(parents=True, exist_ok=True)
            shutil.copy2(path, folder / path.name)
            print(f"  + {path.name} -> {folder.relative_to(new)}/")
    else:
        print("  - aucun dossier Bdd/")

    print("\nModules :")
    old_modules = next((p for p in (old / "Module", old / "modules") if p.is_dir()), None)
    if old_modules:
        for pattern, name in (("AgeXtend*", "agextend"),
                              ("admet_ai*", "admet_ai"),
                              ("openbabel*", "openbabel")):
            match = next(iter(sorted(old_modules.glob(pattern))), None)
            if match is None:
                print(f"  - {name} : absent")
                continue
            inner = match
            # certains zips imbriquent deux fois le meme dossier
            children = [c for c in inner.iterdir() if c.is_dir()]
            if len(children) == 1 and children[0].name == inner.name:
                inner = children[0]
            copy_tree(inner, new / "modules" / name, name)
    else:
        print("  - aucun dossier Module/")

    print("\nAnciens resultats :")
    old_result = next((p for p in (old / "Result", old / "results") if p.is_dir()), None)
    if old_result:
        legacy = new / "work" / "legacy"
        legacy.mkdir(parents=True, exist_ok=True)
        for path in sorted(old_result.iterdir()):
            destination = legacy / path.name
            if destination.exists():
                print(f"  - {path.name} : deja migre")
                continue
            if path.is_dir():
                shutil.copytree(path, destination)
            else:
                shutil.copy2(path, destination)
            print(f"  + {path.name} -> work/legacy/ (results/ ne garde que les fusions)")
    else:
        print("  - aucun dossier Result/")

    print("\nTermine. Etapes suivantes :")
    print("  python run.py doctor")
    print("  python run.py all --mock")
    return 0
