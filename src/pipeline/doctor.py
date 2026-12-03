"""Diagnostic : repond a "pourquoi ca ne se lance pas ?" en une commande.

    python run.py doctor

Verifie, sans rien installer : Python, Open Babel, les trois environnements,
les paquets attendus dans chacun, la licence AgeXtend, les dossiers et les
droits d'ecriture.
"""

from __future__ import annotations

import platform
import sys
from dataclasses import dataclass
from pathlib import Path
from typing import List, Optional

from .config import Config
from .envs import find_openbabel, resolve_env, run_command, try_resolve_env
from .errors import PipelineError
from .logging_setup import get_logger

log = get_logger(__name__)

OK = "OK"
WARN = "ATTENTION"
FAIL = "ECHEC"


@dataclass
class Check:
    name: str
    status: str
    detail: str = ""
    hint: str = ""

    def render(self) -> str:
        line = f"[{self.status:^9}] {self.name}"
        if self.detail:
            line += f" : {self.detail}"
        if self.hint and self.status != OK:
            line += f"\n            -> {self.hint}"
        return line


def _check_python() -> Check:
    version = tuple(sys.version_info[:2])
    detail = f"{platform.python_version()} ({sys.executable})"
    if version >= (3, 11):
        return Check("Python (orchestrateur)", OK, detail)
    return Check(
        "Python (orchestrateur)", FAIL, detail,
        "L'orchestrateur a besoin de Python 3.11 ou plus (module tomllib). "
        "Lancez run.py avec un Python 3.11+.",
    )


def _check_openbabel(config: Config) -> List[Check]:
    try:
        obabel = find_openbabel(config)
    except PipelineError as error:
        return [Check("Open Babel", FAIL, error.message, error.hint)]
    checks = [Check("Open Babel", OK, str(obabel))]
    try:
        out = run_command([str(obabel), "-V"], label="obabel -V", timeout=60).strip()
        checks.append(Check("Version Open Babel", OK, out.splitlines()[0] if out else "?"))
    except PipelineError as error:
        checks.append(Check("Version Open Babel", WARN, error.message,
                            "L'executable repond mal ; verifiez l'installation."))
    return checks


def _check_env(config: Config, name: str, modules: List[str], expected: str) -> List[Check]:
    env = try_resolve_env(config, name)
    if env is None:
        try:
            resolve_env(config, name)
            return []
        except PipelineError as error:
            return [Check(f"Environnement '{name}'", FAIL, error.message, error.hint)]

    version = env.version()
    detail = f"{env.kind} | python {version} | {env.python}"
    status = OK
    hint = ""
    if expected and version != "?" and not version.startswith(expected):
        status = WARN
        hint = (f"Version attendue : {expected}.x. Une autre version peut "
                f"casser les dependances de ce module.")
    checks = [Check(f"Environnement '{name}'", status, detail, hint)]

    for module in modules:
        if env.has_module(module):
            checks.append(Check(f"  {name} : {module}", OK))
        else:
            checks.append(Check(
                f"  {name} : {module}", FAIL, "import impossible",
                f"Installez-le dans cet environnement : "
                f"\"{env.python}\" -m pip install -r envs/requirements-{name}.txt",
            ))
    return checks


def _check_license(config: Config) -> Check:
    key = config.agextend_license()
    if key:
        return Check("Licence AgeXtend", OK, f"cle fournie ({key[:4]}...)")
    return Check(
        "Licence AgeXtend", WARN, "aucune cle",
        "Demande en cours ? Lancez la pipeline avec --mock pour tout tester "
        "sans licence. Sinon renseignez la cle dans config/secrets.toml "
        "([agextend] license_key = \"...\") ou AGEXTEND_LICENSE.",
    )


def _check_dirs(config: Config) -> List[Check]:
    checks: List[Check] = []
    for label, path in (
        ("bdd/input", config.input_dir),
        ("bdd/smi canonisé", config.smi_dir),
        ("bdd/csv", config.csv_dir),
        ("work", config.work_dir),
        ("results", config.result_dir),
        ("logs", config.log_dir),
    ):
        try:
            path.mkdir(parents=True, exist_ok=True)
            probe = path / ".write_test"
            probe.write_text("ok", encoding="utf-8")
            probe.unlink()
            checks.append(Check(f"Dossier {label}", OK, str(path)))
        except OSError as error:
            checks.append(Check(f"Dossier {label}", FAIL, str(error),
                                "Verifiez les droits d'ecriture."))
    inputs = [p for p in config.input_dir.rglob("*") if p.is_file() and not p.name.startswith(".")]
    csvs = [p for p in config.csv_dir.glob("*.csv")]
    if inputs or csvs:
        checks.append(Check("Bases disponibles", OK, f"{len(inputs)} dans input, {len(csvs)} CSV"))
    else:
        checks.append(Check("Bases disponibles", WARN, "aucune",
                            "Deposez un fichier dans bdd/input/."))
    return checks


def _check_modules(config: Config) -> List[Check]:
    checks: List[Check] = []
    for label, relative in (
        ("Sources AgeXtend", Path("agextend")),
        ("Sources ADMET-AI", Path("admet_ai")),
        ("Sources Open Babel", Path("openbabel")),
    ):
        path = config.module_dir / relative
        if path.exists():
            checks.append(Check(label, OK, str(path)))
        else:
            checks.append(Check(label, WARN, "absent",
                                f"Facultatif si le paquet pip est installe. Attendu : {path}"))
    return checks


def run_doctor(config: Config, quick: bool = False) -> List[Check]:
    """Execute tous les diagnostics et renvoie la liste des resultats."""
    checks: List[Check] = [_check_python()]
    checks += _check_dirs(config)
    checks += _check_openbabel(config)
    if not quick:
        checks += _check_env(config, "agextend", ["pandas", "rdkit", "signaturizer"], "3.8")
        checks += _check_env(config, "admet", ["pandas", "rdkit", "admet_ai"], "3.1")
    checks.append(_check_license(config))
    checks += _check_modules(config)
    return checks


def format_report(checks: List[Check], config: Optional[Config] = None) -> str:
    lines = ["=" * 72, "DIAGNOSTIC projet_yes", "=" * 72]
    if config is not None:
        lines.append(f"Racine du projet : {config.root}")
        lines.append(f"Plateforme       : {platform.system()} {platform.release()}")
        lines.append("-" * 72)
    lines += [check.render() for check in checks]
    failures = sum(1 for c in checks if c.status == FAIL)
    warnings = sum(1 for c in checks if c.status == WARN)
    lines.append("-" * 72)
    if failures:
        lines.append(
            f"{failures} probleme(s) bloquant(s), {warnings} avertissement(s).\n"
            "La pipeline reste testable de bout en bout avec : python run.py all --mock"
        )
    elif warnings:
        lines.append(f"Aucun probleme bloquant, {warnings} avertissement(s).")
    else:
        lines.append("Tout est pret.")
    return "\n".join(lines)
