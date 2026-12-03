"""Etape 2 : .smi (ou .csv/.tsv/.xlsx fourni a la main) -> .csv normalise.

Le CSV produit est le contrat d'entree des deux predicteurs :
    mol_id, smiles [, colonnes d'origine conservees]
`smiles` contient toujours un SMILES canonique Open Babel, car AgeXtend n'est
valide que sur cette forme. Un CSV ajoute a la main est donc recanonise, ce
que la version precedente du projet ne faisait pas.
"""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
from typing import Dict, List, Optional, Sequence

from ..config import Config
from ..envs import find_openbabel, run_command
from ..errors import PipelineError, StepFailed, ToolMissing
from ..logging_setup import get_logger
from ..tabular import Row, detect_smiles_column, read_csv, write_csv

log = get_logger(__name__)


@dataclass
class CsvResult:
    source: Path
    csv_path: Path
    molecules: int
    dropped: int = 0
    canonicalised: bool = False


# --------------------------------------------------------------------------
# lecture des entrees
# --------------------------------------------------------------------------
def _read_smi(path: Path) -> List[Row]:
    """Lit un .smi Open Babel : SMILES puis titre optionnel."""
    rows: List[Row] = []
    with path.open("r", encoding="utf-8", errors="replace") as handle:
        for line in handle:
            line = line.strip()
            if not line:
                continue
            parts = line.split(None, 1)
            rows.append({"smiles": parts[0], "name": parts[1].strip() if len(parts) > 1 else ""})
    return rows


def _read_tsv(path: Path) -> tuple[List[str], List[Row]]:
    import csv as _csv

    with path.open("r", encoding="utf-8-sig", newline="") as handle:
        reader = _csv.DictReader(handle, delimiter="\t")
        if reader.fieldnames is None:
            raise PipelineError(f"{path.name} est vide ou sans en-tete.")
        columns = [c for c in reader.fieldnames if c is not None]
        rows = [{k: ("" if v is None else v) for k, v in r.items() if k is not None} for r in reader]
    return columns, rows


def _read_xlsx(path: Path) -> tuple[List[str], List[Row]]:
    try:
        from openpyxl import load_workbook  # type: ignore[import-not-found]
    except ModuleNotFoundError as exc:
        raise PipelineError(
            f"Lecture de {path.name} impossible : openpyxl n'est pas installe.",
            "Installez-le dans l'environnement core (pip install openpyxl) ou "
            "enregistrez le fichier en .csv.",
        ) from exc
    book = load_workbook(path, read_only=True, data_only=True)
    sheet = book.active
    iterator = sheet.iter_rows(values_only=True)
    try:
        header = next(iterator)
    except StopIteration as exc:
        raise PipelineError(f"{path.name} est vide.") from exc
    columns = [str(cell) if cell is not None else f"col{idx}" for idx, cell in enumerate(header)]
    rows: List[Row] = []
    for values in iterator:
        if values is None or all(value is None for value in values):
            continue
        rows.append({columns[i]: ("" if i >= len(values) or values[i] is None else str(values[i]))
                     for i in range(len(columns))})
    book.close()
    return columns, rows


def load_rows(config: Config, source: Path) -> tuple[List[str], List[Row], str]:
    """Charge n'importe quelle entree et renvoie (colonnes, lignes, col_smiles)."""
    suffix = source.suffix.lower()
    accepted: Sequence[str] = config.get("smiles", "accepted_columns", ["smiles"])

    if suffix == ".smi":
        rows = _read_smi(source)
        return ["smiles", "name"], rows, "smiles"
    if suffix == ".csv":
        columns, rows = read_csv(source)
    elif suffix == ".tsv":
        columns, rows = _read_tsv(source)
    elif suffix in (".xlsx", ".xls"):
        columns, rows = _read_xlsx(source)
    elif suffix == ".txt":
        rows = _read_smi(source)
        return ["smiles", "name"], rows, "smiles"
    else:
        raise PipelineError(
            f"Format non pris en charge par l'etape CSV : {source.name}",
            "Passez d'abord ce fichier par l'etape Open Babel.",
        )

    column = detect_smiles_column(columns, accepted)
    if column is None:
        raise PipelineError(
            f"Aucune colonne SMILES dans {source.name} (colonnes : {', '.join(columns[:12])}).",
            "Renommez la colonne en 'smiles' ou ajoutez son nom a "
            "[smiles].accepted_columns dans config/config.toml.",
        )
    return columns, rows, column


# --------------------------------------------------------------------------
# canonisation Open Babel
# --------------------------------------------------------------------------
def canonicalise(config: Config, smiles: List[str], tag: str) -> Dict[int, str]:
    """Canonise une liste de SMILES avec Open Babel.

    L'index de ligne est passe comme titre de molecule, ce qui permet de
    remettre chaque SMILES canonique en face de sa ligne d'origine meme si
    Open Babel en rejette certains.
    """
    if not smiles:
        return {}
    try:
        obabel = find_openbabel(config)
    except ToolMissing as error:
        log.warning("Canonisation ignoree (%s).", error.message)
        return {index: value for index, value in enumerate(smiles)}

    scratch = config.work_dir / "openbabel"
    scratch.mkdir(parents=True, exist_ok=True)
    src = scratch / f"{tag}_in.smi"
    dst = scratch / f"{tag}_can.smi"
    with src.open("w", encoding="utf-8") as handle:
        for index, value in enumerate(smiles):
            handle.write(f"{value}\t{index}\n")

    out_format = str(config.get("openbabel", "output_format", "can") or "can")
    log_path = config.log_dir / "openbabel" / f"{tag}_canonise.log"
    run_command(
        [str(obabel), "-ismi", str(src), "-O", str(dst), f"-o{out_format}"],
        label=f"canonisation {tag}", log_path=log_path, timeout=None,
    )
    if not dst.is_file():
        raise StepFailed(f"La canonisation de {tag} n'a produit aucun fichier.",
                         f"Journal : {log_path}")

    mapping: Dict[int, str] = {}
    with dst.open("r", encoding="utf-8", errors="replace") as handle:
        for line in handle:
            parts = line.strip().split(None, 1)
            if len(parts) != 2:
                continue
            try:
                mapping[int(parts[1].strip())] = parts[0]
            except ValueError:
                continue
    rejected = len(smiles) - len(mapping)
    if rejected:
        log.warning("%s : %d SMILES rejetes par Open Babel.", tag, rejected)
    return mapping


# --------------------------------------------------------------------------
# etape
# --------------------------------------------------------------------------
def build_csv(
    config: Config,
    source: Path,
    force: bool = False,
    canonicalise_existing: bool = True,
) -> CsvResult:
    """Produit bdd/csv/<nom>.csv a partir de n'importe quelle entree."""
    config.csv_dir.mkdir(parents=True, exist_ok=True)
    target = config.csv_dir / f"{source.stem}.csv"

    resume = bool(config.get("run", "resume", True)) and not force
    if resume and target.is_file() and target.stat().st_mtime >= source.stat().st_mtime:
        _, rows = read_csv(target)
        log.info("CSV ignore (deja a jour) : %s (%d molecules)", target.name, len(rows))
        return CsvResult(source=source, csv_path=target, molecules=len(rows))

    columns, rows, column = load_rows(config, source)
    smiles_column = config.smiles_column
    id_column = config.id_column

    raw = [str(row.get(column, "")).strip() for row in rows]
    already_canonical = source.suffix.lower() == ".smi"
    mapping: Optional[Dict[int, str]] = None
    if not already_canonical and canonicalise_existing:
        mapping = canonicalise(config, raw, tag=source.stem)

    extras = [name for name in columns if name != column]
    out_columns = [id_column, smiles_column] + [
        name for name in extras if name not in (id_column, smiles_column)
    ]

    out_rows: List[Row] = []
    seen: set[str] = set()
    dropped = 0
    for index, row in enumerate(rows):
        smiles = mapping.get(index) if mapping is not None else raw[index]
        if not smiles:
            dropped += 1
            continue
        if smiles in seen:
            dropped += 1
            continue
        seen.add(smiles)
        new_row: Row = {name: row.get(name, "") for name in extras}
        new_row[smiles_column] = smiles
        new_row[id_column] = row.get(id_column) or f"mol{len(out_rows) + 1:06d}"
        out_rows.append(new_row)

    if not out_rows:
        raise PipelineError(
            f"Aucun SMILES exploitable dans {source.name}.",
            "Verifiez la colonne SMILES et la validite des structures.",
        )

    write_csv(target, out_columns, out_rows)
    log.info("CSV : %s -> %s (%d molecules, %d ecartees)",
             source.name, target.name, len(out_rows), dropped)
    return CsvResult(source=source, csv_path=target, molecules=len(out_rows),
                     dropped=dropped, canonicalised=mapping is not None)
