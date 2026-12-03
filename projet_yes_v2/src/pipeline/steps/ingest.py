"""Etape 1 : n'importe quel format lu par Open Babel -> .smi canonique.

Open Babel est l'autorite sur la liste des formats : elle est obtenue a
l'execution via `obabel -L formats`, et non codee en dur. Le repli de
config.toml ne sert que si l'appel echoue.

AgeXtend exige explicitement des SMILES canoniques generes par Open Babel :
le format de sortie est donc `can` (et non `smi`).
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from pathlib import Path
from typing import List, Optional, Set

from ..config import Config
from ..envs import find_openbabel, run_command
from ..errors import PipelineError, StepFailed, ToolMissing
from ..logging_setup import get_logger

log = get_logger(__name__)

# Formats que l'on n'essaie jamais de lire comme des molecules.
NON_MOLECULE_SUFFIXES = {".log", ".md", ".pdf", ".png", ".jpg", ".zip", ".gz", ".toml", ".json"}

# Formats tabulaires traites par l'etape CSV, pas par Open Babel.
TABULAR_SUFFIXES = {".csv", ".tsv", ".xlsx", ".xls"}

_FORMAT_LINE = re.compile(r"^\s*([A-Za-z0-9_\-\.]+)\s+--")


@dataclass
class IngestResult:
    source: Path
    smi_path: Path
    molecules: int
    skipped: bool = False
    message: str = ""


def readable_formats(config: Config) -> Set[str]:
    """Extensions lisibles par l'Open Babel installe."""
    fallback = {str(x).lower().lstrip(".") for x in config.get("openbabel", "fallback_formats", [])}
    try:
        obabel = find_openbabel(config)
    except ToolMissing:
        log.warning("obabel absent : liste de formats de repli utilisee.")
        return fallback
    try:
        output = run_command([obabel, "-L", "formats", "read"], label="obabel -L formats", timeout=120)
    except StepFailed:
        try:
            output = run_command([obabel, "-L", "formats"], label="obabel -L formats", timeout=120)
        except StepFailed:
            log.warning("obabel -L formats a echoue : liste de repli utilisee.")
            return fallback

    formats = set()
    for line in output.splitlines():
        match = _FORMAT_LINE.match(line)
        if match:
            formats.add(match.group(1).lower())
    if not formats:
        return fallback
    formats |= fallback  # garde les alias usuels (smiles, sd, ...)
    return formats


def is_supported(path: Path, formats: Set[str]) -> bool:
    suffix = path.suffix.lower()
    if suffix in NON_MOLECULE_SUFFIXES:
        return False
    if suffix in TABULAR_SUFFIXES:
        return True  # pris en charge par l'etape CSV
    return suffix.lstrip(".") in formats


def list_inputs(config: Config, formats: Optional[Set[str]] = None) -> List[Path]:
    """Fichiers de bdd/input/ exploitables, tries par nom."""
    formats = formats if formats is not None else readable_formats(config)
    found = [
        path
        for path in sorted(config.input_dir.rglob("*"))
        if path.is_file() and not path.name.startswith(".") and is_supported(path, formats)
    ]
    return found


def count_molecules(smi_path: Path) -> int:
    if not smi_path.is_file():
        return 0
    count = 0
    with smi_path.open("r", encoding="utf-8", errors="replace") as handle:
        for line in handle:
            if line.strip():
                count += 1
    return count


def convert_to_smi(config: Config, source: Path, force: bool = False) -> IngestResult:
    """Convertit `source` en SMILES canonique dans bdd/smi canonisé/<nom>.smi."""
    config.smi_dir.mkdir(parents=True, exist_ok=True)
    target = config.smi_dir / f"{source.stem}.smi"

    resume = bool(config.get("run", "resume", True)) and not force
    if resume and target.is_file() and target.stat().st_mtime >= source.stat().st_mtime:
        count = count_molecules(target)
        log.info("Open Babel ignore (deja a jour) : %s (%d molecules)", target.name, count)
        return IngestResult(source=source, smi_path=target, molecules=count,
                            skipped=True, message="deja a jour")

    obabel = find_openbabel(config)
    out_format = str(config.get("openbabel", "output_format", "can") or "can")
    in_format = source.suffix.lower().lstrip(".")

    command: List[str] = [str(obabel), f"-i{in_format}", str(source), "-O", str(target), f"-o{out_format}"]
    if bool(config.get("openbabel", "unique", True)):
        command.append("--unique")
    if not bool(config.get("openbabel", "keep_title", True)):
        command.append("--append")  # sans titre : garde seulement le SMILES

    log_path = config.log_dir / "openbabel" / f"{source.stem}.log"
    run_command(command, label=f"obabel {source.name}", log_path=log_path, timeout=None)

    if not target.is_file():
        raise StepFailed(
            f"Open Babel n'a produit aucun fichier pour {source.name}.",
            f"Consultez {log_path}.",
        )
    count = count_molecules(target)
    if count == 0:
        raise StepFailed(
            f"Open Babel n'a extrait aucune molecule de {source.name}.",
            f"Verifiez que le format '{in_format}' correspond au contenu reel du "
            f"fichier. Journal : {log_path}",
        )
    log.info("Open Babel : %s -> %s (%d molecules)", source.name, target.name, count)
    return IngestResult(source=source, smi_path=target, molecules=count)


def ingest(config: Config, sources: List[Path], force: bool = False) -> List[IngestResult]:
    """Convertit une liste de fichiers ; une erreur n'arrete pas les autres."""
    if not sources:
        raise PipelineError(
            f"Aucun fichier a convertir dans {config.input_dir}.",
            "Deposez vos fichiers de molecules (sdf, mol2, pdb, xyz, ...) dans "
            "bdd/input/, ou utilisez l'interface pour les importer.",
        )
    results: List[IngestResult] = []
    for source in sources:
        if source.suffix.lower() in TABULAR_SUFFIXES:
            log.info("%s est tabulaire : traite directement par l'etape CSV.", source.name)
            continue
        try:
            results.append(convert_to_smi(config, source, force=force))
        except PipelineError as error:
            log.error("Echec Open Babel sur %s : %s", source.name, error)
            results.append(IngestResult(source=source, smi_path=config.smi_dir / f"{source.stem}.smi",
                                        molecules=0, skipped=True, message=str(error)))
    return results
