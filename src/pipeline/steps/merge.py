"""Etape 5 : fusion AgeXtend + ADMET-AI -> un seul CSV dans results/.

Regle du projet : results/ ne contient QUE des resultats fusionnes. Les
sorties brutes de chaque module restent dans work/<module>/, qui est jetable.

La jointure se fait sur le SMILES canonique Open Babel, seule cle commune
fiable entre les deux predicteurs.
"""

from __future__ import annotations

import json
from dataclasses import dataclass, field
from datetime import datetime, timezone
from pathlib import Path
from typing import Dict, List, Optional, Sequence

from ..config import Config
from ..errors import PipelineError
from ..logging_setup import get_logger
from ..tabular import Row, detect_smiles_column, prefix_columns, read_csv, write_csv

log = get_logger(__name__)

# Colonnes AgeXtend considerees comme "facteurs geroprotecteurs" :
# la prediction anti-age globale et les 9 hallmarks du vieillissement.
GEROPROTECTIVE_KEYS = (
    "anti_aging",
    "aic", "cs", "dns", "ea", "gi", "lp", "md", "sce", "ta",
    "hallmark",
    "explainability",
)
# Ces blocs ne sont pas des facteurs geroprotecteurs (toxicite, cibles).
GEROPROTECTIVE_EXCLUDE = (
    "ames", "bbb", "cyp", "dili", "hepato", "herg", "hlm", "mmp", "mrtd",
    "pgp", "lipinsk", "bindingdb", "druggability", "target", "toxicity", "tox_",
)


@dataclass
class MergeResult:
    output: Path
    rows: int
    columns: int
    sources: Dict[str, str] = field(default_factory=dict)
    manifest: Optional[Path] = None


def _is_geroprotective(column: str) -> bool:
    low = column.strip().lower()
    if any(token in low for token in GEROPROTECTIVE_EXCLUDE):
        return False
    return any(token in low for token in GEROPROTECTIVE_KEYS)


def _select_columns(columns: Sequence[str], keep: str, smiles_column: str) -> List[str]:
    if keep.strip().lower() != "geroprotective":
        return [c for c in columns if c != smiles_column]
    selected = [c for c in columns if c != smiles_column and _is_geroprotective(c)]
    if not selected:
        log.warning(
            "Aucune colonne geroprotectrice reconnue : toutes les colonnes "
            "AgeXtend sont conservees."
        )
        return [c for c in columns if c != smiles_column]
    return selected


def _load_module_csv(
    path: Path, keep: str, prefix: str, smiles_column: str, accepted: Sequence[str]
) -> tuple[List[str], Dict[str, Row]]:
    """Charge un CSV de module et l'indexe par SMILES, colonnes prefixees."""
    columns, rows = read_csv(path)
    column = detect_smiles_column(columns, list(accepted) + [smiles_column])
    if column is None:
        raise PipelineError(
            f"{path.name} ne contient pas de colonne SMILES ; fusion impossible.",
            "Supprimez ce fichier de work/ et relancez le module.",
        )
    kept = _select_columns(columns, keep, column)
    rename = prefix_columns(kept, prefix, skip=())
    indexed: Dict[str, Row] = {}
    for row in rows:
        smiles = str(row.get(column, "")).strip()
        if not smiles:
            continue
        indexed[smiles] = {rename[name]: row.get(name, "") for name in kept}
    return [rename[name] for name in kept], indexed


def merge(
    config: Config,
    base_csv: Path,
    agextend_csv: Optional[Path] = None,
    admet_csv: Optional[Path] = None,
    output: Optional[Path] = None,
    run_id: str = "",
) -> MergeResult:
    """Fusionne le CSV d'entree et les sorties des modules disponibles."""
    if agextend_csv is None and admet_csv is None:
        raise PipelineError(
            "Rien a fusionner : aucune sortie de module fournie.",
            "Lancez au moins un des deux modules avant la fusion.",
        )

    smiles_column = config.smiles_column
    accepted: Sequence[str] = config.get("smiles", "accepted_columns", ["smiles"])
    base_columns, base_rows = read_csv(base_csv)
    base_smiles_column = detect_smiles_column(base_columns, list(accepted) + [smiles_column])
    if base_smiles_column is None:
        raise PipelineError(f"{base_csv.name} ne contient pas de colonne SMILES.")

    ordered: List[str] = []
    base_index: Dict[str, Row] = {}
    for row in base_rows:
        smiles = str(row.get(base_smiles_column, "")).strip()
        if not smiles or smiles in base_index:
            continue
        ordered.append(smiles)
        base_index[smiles] = row

    base_keep = [c for c in base_columns if c != base_smiles_column]
    out_columns: List[str] = [smiles_column] + base_keep
    blocks: List[tuple[List[str], Dict[str, Row]]] = []
    sources: Dict[str, str] = {"base": str(base_csv)}

    for module, path in (("agextend", agextend_csv), ("admet", admet_csv)):
        if path is None:
            continue
        if not path.is_file():
            log.warning("Sortie %s absente (%s) : ignoree dans la fusion.", module, path)
            continue
        columns, indexed = _load_module_csv(
            path,
            keep=str(config.get(module, "keep", "all")),
            prefix=str(config.get(module, "prefix", f"{module}_")),
            smiles_column=smiles_column,
            accepted=accepted,
        )
        blocks.append((columns, indexed))
        out_columns += [c for c in columns if c not in out_columns]
        sources[module] = str(path)

    how = str(config.get("merge", "how", "outer")).lower()
    if how == "outer":
        for _, indexed in blocks:
            for smiles in indexed:
                if smiles not in base_index:
                    ordered.append(smiles)
                    base_index[smiles] = {}
    elif how == "inner":
        ordered = [s for s in ordered if all(s in indexed for _, indexed in blocks)]

    out_rows: List[Row] = []
    for smiles in ordered:
        row: Row = {smiles_column: smiles}
        for name in base_keep:
            row[name] = base_index.get(smiles, {}).get(name, "")
        for columns, indexed in blocks:
            values = indexed.get(smiles, {})
            for name in columns:
                row[name] = values.get(name, "")
        out_rows.append(row)

    if output is None:
        suffix = str(config.get("merge", "filename_suffix", "_merged"))
        stem = base_csv.stem
        name = f"{stem}{suffix}.csv" if not run_id else f"{stem}{suffix}_{run_id}.csv"
        output = config.result_dir / name
    write_csv(output, out_columns, out_rows)
    log.info("Fusion : %s (%d molecules, %d colonnes)", output.name, len(out_rows), len(out_columns))

    manifest_path: Optional[Path] = None
    if bool(config.get("merge", "write_manifest", True)):
        manifest_path = output.with_suffix(".manifest.json")
        manifest = {
            "run_id": run_id,
            "generated_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
            "output": output.name,
            "molecules": len(out_rows),
            "columns": out_columns,
            "sources": sources,
            "mock": config.mock,
            "agextend_keep": config.get("agextend", "keep", "all"),
            "admet_keep": config.get("admet", "keep", "all"),
        }
        manifest_path.write_text(json.dumps(manifest, indent=2, ensure_ascii=False), encoding="utf-8")

    return MergeResult(output=output, rows=len(out_rows), columns=len(out_columns),
                       sources=sources, manifest=manifest_path)
