"""Etapes 3 et 4 : lancement d'AgeXtend et d'ADMET-AI, chacun dans son env.

L'orchestrateur ne fait qu'une chose ici : construire la bonne ligne de
commande, avec le bon interpreteur, et recuperer un CSV. Aucun import du
module predicteur n'est fait dans ce processus : c'est ce qui permet aux deux
modules d'avoir des dependances incompatibles.
"""

from __future__ import annotations

import os
import time
from dataclasses import dataclass
from pathlib import Path
from typing import Dict, List, Optional

from ..config import Config
from ..envs import PythonEnv, resolve_env, run_command
from ..errors import PipelineError
from ..logging_setup import get_logger

log = get_logger(__name__)

WORKERS_DIR = Path(__file__).resolve().parent.parent / "workers"


@dataclass
class PredictResult:
    module: str
    csv_path: Path
    skipped: bool = False
    mock: bool = False
    env: str = ""


def _work_path(config: Config, module: str, stem: str) -> Path:
    directory = config.work_dir / module
    directory.mkdir(parents=True, exist_ok=True)
    return directory / f"{stem}_{module}.csv"


def _should_skip(config: Config, target: Path, source: Path, force: bool) -> bool:
    if force or not bool(config.get("run", "resume", True)):
        return False
    return target.is_file() and target.stat().st_mtime >= source.stat().st_mtime


def _env_for(config: Config, module: str, mock: bool) -> PythonEnv:
    """En mode simulation, le worker tourne dans l'env core (aucune dep lourde)."""
    if mock:
        return resolve_env(config, "core")
    name = str(config.get(module, "env", module))
    return resolve_env(config, name)


def _progress(reporter, label: str, intervalle: float = 2.0):
    """Relaie la sortie du predicteur vers le journal, sans le noyer.

    AgeXtend et ADMET-AI emettent des barres de progression tres bavardes.
    On n'en garde qu'une ligne toutes les `intervalle` secondes : assez pour
    voir que ca avance, pas assez pour rendre le journal illisible.
    """
    if reporter is None:
        return None
    dernier = [0.0]

    def on_line(ligne: str) -> None:
        maintenant = time.monotonic()
        if maintenant - dernier[0] < intervalle:
            return
        dernier[0] = maintenant
        reporter(f"      {label} | {ligne.strip()[:100]}")

    return on_line


def _tfhub_env(config: Config) -> Dict[str, str]:
    """Variables d'environnement pointant le cache Signaturizer local.

    AgeXtend passe par signaturizer, qui demande ses 25 modeles a
    chemicalchecker.com en HTTP SIMPLE. Derriere un portail captif, la reponse
    est la page de connexion du portail : tarfile tente de la decompresser et
    echoue sur "invalid header", a mille lieues de la vraie cause.

    TensorFlow Hub n'exige qu'une chose pour reutiliser un modele : que le
    dossier sha1(url) existe dans son cache. En designant un cache local
    pre-rempli, aucun telechargement n'a lieu et l'etape tourne hors ligne.
    """
    declare = str(config.get("agextend", "tfhub_cache", "") or "")
    if not declare:
        return {}
    cache = Path(os.path.expanduser(declare))
    if not cache.is_absolute():
        cache = config.root / cache
    if not cache.is_dir():
        # Cache absent : on laisse TF-Hub a son comportement par defaut plutot
        # que de forcer un dossier vide, et on dit ou le remplir.
        log.warning(
            "Cache Signaturizer absent (%s) : AgeXtend tentera de telecharger "
            "ses modeles en HTTP, ce qui echoue derriere un portail captif. "
            "Pre-chargez-les avec python run.py precharger",
            cache,
        )
        return {}
    return {"TFHUB_CACHE_DIR": str(cache)}


def run_agextend(
    config: Config, csv_path: Path, force: bool = False, mock: Optional[bool] = None,
    reporter=None,
) -> PredictResult:
    """Lance AgeXtend sur un CSV de SMILES canoniques."""
    mock = config.mock if mock is None else mock
    target = _work_path(config, "agextend", csv_path.stem)
    if _should_skip(config, target, csv_path, force):
        log.info("AgeXtend ignore (deja a jour) : %s", target.name)
        return PredictResult("agextend", target, skipped=True, mock=mock)

    env = _env_for(config, "agextend", mock)
    license_key = config.agextend_license()
    if not mock and not license_key:
        log.warning(
            "Aucune cle de licence AgeXtend fournie : le worker tentera la "
            "licence deja installee, sinon il s'arretera avec un message clair."
        )

    command: List[str] = [
        str(env.python), "-I", str(WORKERS_DIR / "agextend_worker.py"),
        "--input", str(csv_path),
        "--output", str(target),
        "--smiles-column", config.smiles_column,
        "--modules-dir", str(config.module_dir / "agextend"),
        "--chunk-size", str(config.get("agextend", "chunk_size", 2000)),
        "--report", str(target.with_suffix(".report.json")),
    ]
    for flag in ("probs", "hc", "ts", "bdl"):
        if bool(config.get("agextend", flag, False)):
            command.append(f"--{flag}")
    if license_key:
        command += ["--license", license_key]
    if mock:
        command.append("--mock")

    run_command(
        command,
        env=_tfhub_env(config),
        label="AgeXtend",
        log_path=config.log_dir / "agextend" / f"{csv_path.stem}.log",
        timeout=None,
        on_line=_progress(reporter, "AgeXtend"),
    )
    if not target.is_file():
        raise PipelineError("AgeXtend n'a produit aucun CSV.",
                            f"Consultez {config.log_dir / 'agextend'}.")
    return PredictResult("agextend", target, mock=mock, env=env.name)


def run_admet(
    config: Config, csv_path: Path, force: bool = False, mock: Optional[bool] = None,
    reporter=None,
) -> PredictResult:
    """Lance ADMET-AI sur un CSV de SMILES canoniques."""
    mock = config.mock if mock is None else mock
    target = _work_path(config, "admet", csv_path.stem)
    if _should_skip(config, target, csv_path, force):
        log.info("ADMET-AI ignore (deja a jour) : %s", target.name)
        return PredictResult("admet", target, skipped=True, mock=mock)

    env = _env_for(config, "admet", mock)
    command: List[str] = [
        str(env.python), "-I", str(WORKERS_DIR / "admet_worker.py"),
        "--input", str(csv_path),
        "--output", str(target),
        "--smiles-column", config.smiles_column,
        "--chunk-size", str(config.get("admet", "chunk_size", 0)),
        "--report", str(target.with_suffix(".report.json")),
    ]
    if not bool(config.get("admet", "drugbank_reference", True)):
        command.append("--no-drugbank")
    if mock:
        command.append("--mock")

    run_command(
        command,
        label="ADMET-AI",
        log_path=config.log_dir / "admet" / f"{csv_path.stem}.log",
        timeout=None,
        on_line=_progress(reporter, "ADMET-AI"),
    )
    if not target.is_file():
        raise PipelineError("ADMET-AI n'a produit aucun CSV.",
                            f"Consultez {config.log_dir / 'admet'}.")
    return PredictResult("admet", target, mock=mock, env=env.name)
