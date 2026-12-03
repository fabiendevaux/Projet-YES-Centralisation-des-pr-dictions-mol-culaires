"""Lecture/ecriture CSV en bibliotheque standard uniquement.

L'orchestrateur n'a volontairement aucune dependance lourde (ni pandas, ni
rdkit) : il doit demarrer meme si les environnements des modules ne sont pas
encore installes. Les modules, eux, utilisent pandas dans leur propre
environnement.
"""

from __future__ import annotations

import csv
import os
import sys
from pathlib import Path
from typing import Dict, Iterable, List, Optional, Sequence

from .errors import PipelineError

# Les CSV de ce projet contiennent des champs longs (listes de cibles BindingDB).
csv.field_size_limit(min(sys.maxsize, 2**31 - 1))

Row = Dict[str, str]


#: Separateurs testes, par ordre de preference a egalite de frequence.
DELIMITERS = (",", ";", "\t", "|")


def detect_delimiter(header: str) -> str:
    """Devine le separateur d'un CSV a partir de sa ligne d'en-tete.

    Indispensable : Excel en configuration francaise exporte en
    point-virgule. Lu comme une virgule, le fichier entier devient UNE seule
    colonne nommee "SMILES;;;" -- et comme "smiles" en est une sous-chaine,
    la detection de colonne REUSSIT. Chaque SMILES sort alors avec le reste
    de la ligne colle derriere, et les predicteurs rejettent toutes les
    molecules sans que rien n'indique la vraie cause.
    """
    scores = {sep: header.count(sep) for sep in DELIMITERS}
    meilleur = max(DELIMITERS, key=lambda sep: (scores[sep], -DELIMITERS.index(sep)))
    return meilleur if scores[meilleur] else ","


def read_csv(path: Path) -> tuple[List[str], List[Row]]:
    """Lit un CSV et renvoie (colonnes, lignes), separateur detecte."""
    if not path.is_file():
        raise PipelineError(f"Fichier CSV introuvable : {path}")
    with path.open("r", encoding="utf-8-sig", newline="") as handle:
        premiere = handle.readline()
        handle.seek(0)
        reader = csv.DictReader(handle, delimiter=detect_delimiter(premiere))
        if reader.fieldnames is None:
            raise PipelineError(f"Le fichier {path.name} est vide ou sans en-tete.")
        # Les colonnes sans nom viennent des separateurs en fin de ligne
        # ("SMILES;;;") : elles n'apportent rien et polluent la sortie.
        columns = [name for name in reader.fieldnames if name and name.strip()]
        rows = [
            {key: ("" if value is None else value)
             for key, value in row.items() if key in columns}
            for row in reader
        ]
    return columns, rows


def write_csv(path: Path, columns: Sequence[str], rows: Iterable[Row]) -> Path:
    """Ecrit un CSV de facon atomique (ecriture .tmp puis remplacement).

    Un run interrompu ne laisse donc jamais un CSV tronque dans results/.
    """
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(path.name + ".tmp")
    with tmp.open("w", encoding="utf-8", newline="") as handle:
        writer = csv.DictWriter(handle, fieldnames=list(columns), extrasaction="ignore")
        writer.writeheader()
        for row in rows:
            writer.writerow({key: row.get(key, "") for key in columns})
    os.replace(tmp, path)
    return path


def detect_smiles_column(columns: Sequence[str], accepted: Sequence[str]) -> Optional[str]:
    """Trouve la colonne SMILES, insensible a la casse et aux espaces."""
    normalised = {str(name).strip().lower(): name for name in columns}
    for candidate in accepted:
        key = str(candidate).strip().lower()
        if key in normalised:
            return normalised[key]
    for key, original in normalised.items():
        if "smiles" in key:
            return original
    return None


def prefix_columns(
    columns: Sequence[str], prefix: str, skip: Sequence[str] = ()
) -> Dict[str, str]:
    """Table de renommage : ajoute `prefix` sauf aux colonnes de `skip`."""
    skipped = {str(name).strip().lower() for name in skip}
    mapping: Dict[str, str] = {}
    for name in columns:
        if str(name).strip().lower() in skipped or str(name).startswith(prefix):
            mapping[name] = name
        else:
            mapping[name] = f"{prefix}{name}"
    return mapping
