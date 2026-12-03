"""Orchestrateur : enchaine les cinq etapes pour un ou plusieurs fichiers.

    bdd/input/*  --(1 Open Babel)-->  bdd/smi canonisé/*.smi
                 --(2 normalisation)-->  bdd/csv/*.csv
                 --(3 AgeXtend)------->  work/agextend/*.csv
                 --(4 ADMET-AI)------->  work/admet/*.csv
                 --(5 fusion)--------->  results/*_merged.csv

Chaque etape est reprenable : si sa sortie est plus recente que son entree et
que [run].resume est vrai, elle est sautee.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path
from typing import Callable, Dict, List, Optional

from .config import Config
from .errors import PipelineError, ToolMissing
from .logging_setup import get_logger
from .steps import ingest, merge as merge_step, predict, to_csv

log = get_logger(__name__)

Reporter = Callable[[str], None]


def new_run_id() -> str:
    return datetime.now().strftime("%Y%m%d_%H%M%S")


@dataclass
class FileOutcome:
    source: Path
    csv_path: Optional[Path] = None
    smi_path: Optional[Path] = None
    molecules: int = 0
    agextend_csv: Optional[Path] = None
    admet_csv: Optional[Path] = None
    merged: Optional[Path] = None
    errors: List[str] = field(default_factory=list)

    @property
    def ok(self) -> bool:
        return self.merged is not None and not self.errors


@dataclass
class RunOutcome:
    run_id: str
    files: List[FileOutcome] = field(default_factory=list)
    mock: bool = False

    @property
    def merged_files(self) -> List[Path]:
        return [f.merged for f in self.files if f.merged is not None]

    def summary(self) -> str:
        done = sum(1 for f in self.files if f.ok)
        failed = [f for f in self.files if not f.ok]
        lines = [f"Run {self.run_id} : {done}/{len(self.files)} fichier(s) fusionne(s)."]
        if self.mock:
            lines.append("MODE SIMULATION : les predictions ne sont pas reelles.")
        for outcome in failed:
            lines.append(f"  - {outcome.source.name} : {'; '.join(outcome.errors) or 'echec'}")
        return "\n".join(lines)


def _report(reporter: Optional[Reporter], message: str) -> None:
    log.info(message)
    if reporter is not None:
        reporter(message)


def process_file(
    config: Config,
    source: Path,
    run_id: str,
    steps: Optional[List[str]] = None,
    force: bool = False,
    mock: Optional[bool] = None,
    reporter: Optional[Reporter] = None,
) -> FileOutcome:
    """Traite un fichier d'entree du debut a la fin."""
    steps = steps or ["openbabel", "csv", "agextend", "admet", "merge"]
    outcome = FileOutcome(source=source)
    mock = config.mock if mock is None else mock

    # --- 1. Open Babel ----------------------------------------------------
    # Les entrees deja textuelles (.smi, .txt) ont un repli si obabel manque :
    # elles contiennent deja des SMILES. Les formats binaires (sdf, pdb, mol2)
    # n'en ont aucun, et l'absence d'obabel y reste une erreur franche.
    current = source
    suffix = source.suffix.lower()
    if "openbabel" in steps and suffix not in ingest.TABULAR_SUFFIXES:
        _report(reporter, f"[1/5] Open Babel : {source.name}")
        try:
            result = ingest.convert_to_smi(config, source, force=force)
            outcome.smi_path = result.smi_path
            outcome.molecules = result.molecules
            current = result.smi_path
        except ToolMissing as error:
            if suffix not in (".smi", ".txt"):
                raise
            log.warning("Open Babel absent : %s utilise tel quel (%s).",
                        source.name, error.message)
            outcome.errors.append(
                "Open Babel absent : SMILES non recanonises (AgeXtend attend "
                "des SMILES canoniques Open Babel)."
            )
            outcome.smi_path = source
    elif suffix == ".smi":
        outcome.smi_path = source

    # --- 2. CSV normalise -------------------------------------------------
    if "csv" in steps:
        _report(reporter, f"[2/5] Normalisation CSV : {current.name}")
        csv_result = to_csv.build_csv(config, current, force=force)
        outcome.csv_path = csv_result.csv_path
        outcome.molecules = csv_result.molecules
    else:
        outcome.csv_path = current if current.suffix.lower() == ".csv" else None
    if outcome.csv_path is None:
        raise PipelineError(
            f"Pas de CSV exploitable pour {source.name}.",
            "Activez l'etape 'csv' ou fournissez directement un CSV.",
        )

    # --- 3/4. Predicteurs -------------------------------------------------
    if "agextend" in steps:
        _report(reporter, f"[3/5] AgeXtend : {outcome.csv_path.name}")
        try:
            outcome.agextend_csv = predict.run_agextend(
                config, outcome.csv_path, force=force, mock=mock, reporter=reporter
            ).csv_path
        except PipelineError as error:
            outcome.errors.append(f"AgeXtend : {error.message}")
            log.error("AgeXtend a echoue sur %s : %s", source.name, error)

    if "admet" in steps:
        _report(reporter, f"[4/5] ADMET-AI : {outcome.csv_path.name}")
        try:
            outcome.admet_csv = predict.run_admet(
                config, outcome.csv_path, force=force, mock=mock, reporter=reporter
            ).csv_path
        except PipelineError as error:
            outcome.errors.append(f"ADMET-AI : {error.message}")
            log.error("ADMET-AI a echoue sur %s : %s", source.name, error)

    # --- 5. Fusion --------------------------------------------------------
    if "merge" in steps and (outcome.agextend_csv or outcome.admet_csv):
        _report(reporter, f"[5/5] Fusion : {outcome.csv_path.name}")
        merged = merge_step.merge(
            config,
            base_csv=outcome.csv_path,
            agextend_csv=outcome.agextend_csv,
            admet_csv=outcome.admet_csv,
            run_id=run_id,
        )
        outcome.merged = merged.output
    elif "merge" in steps:
        outcome.errors.append("Fusion impossible : aucun module n'a produit de resultat.")

    return outcome


def run(
    config: Config,
    sources: Optional[List[Path]] = None,
    steps: Optional[List[str]] = None,
    force: bool = False,
    mock: Optional[bool] = None,
    reporter: Optional[Reporter] = None,
    run_id: Optional[str] = None,
) -> RunOutcome:
    """Traite une liste de fichiers (par defaut tout bdd/input)."""
    config.ensure_dirs()
    run_id = run_id or new_run_id()
    mock = config.mock if mock is None else mock

    if sources is None:
        formats = ingest.readable_formats(config)
        sources = ingest.list_inputs(config, formats)
        extra = sorted(
            path for path in config.csv_dir.glob("*.csv") if path.is_file()
        )
        known = {path.stem for path in sources}
        sources += [path for path in extra if path.stem not in known]
    if not sources:
        raise PipelineError(
            f"Aucune base a traiter dans {config.input_dir} ni {config.csv_dir}.",
            "Deposez un fichier de molecules (sdf, mol2, pdb, smi, csv, ...) "
            "dans bdd/input/.",
        )

    outcome = RunOutcome(run_id=run_id, mock=bool(mock))
    for source in sources:
        try:
            outcome.files.append(
                process_file(config, source, run_id, steps=steps, force=force,
                             mock=mock, reporter=reporter)
            )
        except PipelineError as error:
            log.error("%s : %s", source.name, error)
            outcome.files.append(FileOutcome(source=source, errors=[str(error)]))
    _report(reporter, outcome.summary())
    return outcome


def describe_steps() -> Dict[str, str]:
    return {
        "openbabel": "conversion de tout format lu par Open Babel en SMILES canonique (.smi)",
        "csv": "normalisation en CSV (mol_id, smiles) + recanonisation des CSV ajoutes a la main",
        "agextend": "predictions AgeXtend (facteurs geroprotecteurs)",
        "admet": "predictions ADMET-AI (toutes)",
        "merge": "fusion en un seul CSV dans results/",
    }
