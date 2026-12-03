"""Localisation et execution des environnements Python dedies.

Pourquoi trois environnements : les dependances d'AgeXtend (Python 3.8,
rdkit 2022.3.1, tensorflow 2.12, numpy < 1.24) et celles d'ADMET-AI
(Python >= 3.11, rdkit >= 2025.9, torch >= 2.8) ne peuvent pas cohabiter
dans un meme interpreteur. La version precedente du projet lancait les deux
modules avec `sys.executable` ou un `shutil.which` global : l'un des deux
echouait toujours.

Ce module ne resout que des chemins d'interpreteurs et lance des
sous-processus. Il n'installe rien : l'installation est faite une fois par
scripts/setup_envs.(sh|ps1).
"""

from __future__ import annotations

import codecs
import os
import platform
import shutil
import subprocess
import sys
from dataclasses import dataclass
from pathlib import Path
from typing import Dict, List, Optional, Sequence

from .config import Config
from .errors import EnvironmentMissing, StepFailed, ToolMissing
from .logging_setup import get_logger

log = get_logger(__name__)

IS_WINDOWS = platform.system() == "Windows"


def venv_python(env_root: Path) -> Path:
    """Chemin de l'interpreteur dans un venv, selon la plateforme."""
    if IS_WINDOWS:
        return env_root / "Scripts" / "python.exe"
    return env_root / "bin" / "python"


def venv_script(env_root: Path, name: str) -> Path:
    """Chemin d'un script console (ex. admet_predict) dans un venv."""
    if IS_WINDOWS:
        return env_root / "Scripts" / f"{name}.exe"
    return env_root / "bin" / name


def _conda_executable() -> Optional[str]:
    for candidate in ("micromamba", "mamba", "conda"):
        found = shutil.which(candidate)
        if found:
            return found
    return None


def _conda_env_python(env_name: str) -> Optional[Path]:
    """Cherche l'interpreteur d'un environnement conda par son nom."""
    conda = _conda_executable()
    if conda is None:
        return None
    try:
        out = subprocess.run(
            [conda, "env", "list"], capture_output=True, text=True, timeout=60, check=False
        ).stdout
    except (OSError, subprocess.SubprocessError):
        return None
    for line in out.splitlines():
        line = line.strip()
        if not line or line.startswith("#"):
            continue
        parts = line.split()
        if parts[0] != env_name:
            continue
        env_root = Path(parts[-1])
        candidate = (
            env_root / "python.exe" if IS_WINDOWS else env_root / "bin" / "python"
        )
        if candidate.is_file():
            return candidate
    return None


@dataclass
class PythonEnv:
    """Un environnement Python utilisable pour lancer un worker."""

    name: str
    kind: str
    python: Path
    root: Optional[Path] = None

    @property
    def available(self) -> bool:
        return self.python.is_file() or self.kind == "system"

    def version(self) -> str:
        """Version de l'interpreteur, ou '?' si injoignable."""
        try:
            out = subprocess.run(
                [str(self.python), "-c", "import sys;print('%d.%d.%d' % sys.version_info[:3])"],
                capture_output=True, text=True, timeout=60, check=False,
            )
            return (out.stdout or out.stderr).strip() or "?"
        except (OSError, subprocess.SubprocessError):
            return "?"

    def has_module(self, module: str) -> bool:
        try:
            done = subprocess.run(
                [str(self.python), "-c", f"import {module}"],
                capture_output=True, text=True, timeout=300, check=False,
            )
            return done.returncode == 0
        except (OSError, subprocess.SubprocessError):
            return False


def resolve_env(config: Config, name: str) -> PythonEnv:
    """Resout l'environnement `name` declare dans [environments.<name>]."""
    spec = config.section("environments").get(name)
    if not isinstance(spec, dict):
        raise EnvironmentMissing(
            f"L'environnement '{name}' n'est pas declare dans config/config.toml.",
            f"Ajoutez une section [environments.{name}].",
        )

    kind = str(spec.get("kind", "venv")).lower()
    explicit = str(spec.get("python", "") or "")

    if explicit:
        candidate = Path(os.path.expanduser(explicit))
        if not candidate.is_file():
            raise EnvironmentMissing(
                f"L'interpreteur declare pour '{name}' est introuvable : {candidate}",
                f"Corrigez [environments.{name}].python dans config/config.toml.",
            )
        return PythonEnv(name=name, kind="path", python=candidate, root=candidate.parent.parent)

    if kind == "system":
        return PythonEnv(name=name, kind="system", python=Path(sys.executable))

    if kind == "conda":
        env_name = str(spec.get("name", name))
        found = _conda_env_python(env_name)
        if found is None:
            raise EnvironmentMissing(
                f"L'environnement conda '{env_name}' est introuvable.",
                f"Creez-le : conda create -n {env_name} python="
                f"{spec.get('python_version', '3.11')}, puis relancez "
                "scripts/setup_envs.sh (ou .ps1 sous Windows).",
            )
        return PythonEnv(name=name, kind="conda", python=found, root=found.parent.parent)

    # kind == "venv"
    env_root = config.envs_dir / str(spec.get("name", name))
    candidate = venv_python(env_root)
    if not candidate.is_file():
        raise EnvironmentMissing(
            f"L'environnement '{name}' n'est pas installe ({env_root} absent ou incomplet).",
            "Lancez scripts/setup_envs.sh (Linux/macOS) ou "
            "scripts\\setup_envs.ps1 (Windows) pour le creer, "
            "ou utilisez --mock pour tester la pipeline sans les modules.",
        )
    return PythonEnv(name=name, kind="venv", python=candidate, root=env_root)


def try_resolve_env(config: Config, name: str) -> Optional[PythonEnv]:
    """Comme resolve_env mais renvoie None au lieu de lever."""
    try:
        return resolve_env(config, name)
    except EnvironmentMissing:
        return None


def find_openbabel(config: Config) -> Path:
    """Localise l'executable obabel.

    Ordre : valeur explicite de config -> PATH -> environnements du projet ->
    emplacements usuels par plateforme.
    """
    declared = str(config.get("openbabel", "executable", "auto") or "auto")
    if declared and declared != "auto":
        candidate = Path(os.path.expanduser(declared))
        if candidate.is_file():
            return candidate
        found = shutil.which(declared)
        if found:
            return Path(found)
        raise ToolMissing(
            f"obabel declare dans config.toml est introuvable : {declared}",
            "Mettez [openbabel].executable = \"auto\" ou corrigez le chemin.",
        )

    found = shutil.which("obabel")
    if found:
        return Path(found)

    candidates: List[Path] = []
    for env_name in ("core", "admet", "agextend"):
        env = try_resolve_env(config, env_name)
        if env and env.root:
            candidates.append(venv_script(env.root, "obabel"))
    candidates.append(config.module_dir / "openbabel" / "bin" / ("obabel.exe" if IS_WINDOWS else "obabel"))
    if IS_WINDOWS:
        candidates += [
            Path(r"C:\Program Files\OpenBabel-3.1.1\obabel.exe"),
            Path(r"C:\Program Files\OpenBabel-2.4.1\obabel.exe"),
            Path(r"C:\Program Files (x86)\OpenBabel-2.4.1\obabel.exe"),
        ]
    else:
        candidates += [
            Path("/usr/bin/obabel"),
            Path("/usr/local/bin/obabel"),
            Path("/opt/homebrew/bin/obabel"),
        ]

    for candidate in candidates:
        if candidate.is_file():
            return candidate

    raise ToolMissing(
        "Open Babel (obabel) est introuvable.",
        "Installez-le : conda install -c conda-forge openbabel  |  "
        "apt install openbabel  |  brew install open-babel  |  "
        "ou telechargez l'installeur Windows depuis openbabel.org, puis "
        "renseignez [openbabel].executable dans config/config.toml.",
    )


def _stream_output(proc: "subprocess.Popen", on_line) -> str:
    """Lit la sortie d'un processus au fil de l'eau et la renvoie en entier.

    Lecture non bufferisee, par blocs : `capture_output=True` ne rend la main
    qu'a la fin, ce qui fait passer une etape de plusieurs minutes pour un
    blocage. On decoupe sur \\r autant que sur \\n, car les barres de
    progression (tqdm, utilise par AgeXtend) ne reviennent jamais a la ligne.
    """
    decodeur = codecs.getincrementaldecoder("utf-8")(errors="replace")
    morceaux: List[str] = []
    tampon = ""
    assert proc.stdout is not None
    while True:
        bloc = proc.stdout.read(4096)
        if not bloc:
            break
        texte = decodeur.decode(bloc)
        if not texte:
            continue
        morceaux.append(texte)
        tampon = (tampon + texte).replace("\r\n", "\n").replace("\r", "\n")
        while "\n" in tampon:
            ligne, tampon = tampon.split("\n", 1)
            if ligne.strip():
                on_line(ligne.rstrip())
    reste = (tampon + decodeur.decode(b"", True)).strip()
    if reste:
        morceaux.append(reste)
        on_line(reste)
    return "".join(morceaux)


def run_command(
    command: Sequence[str],
    cwd: Optional[Path] = None,
    env: Optional[Dict[str, str]] = None,
    label: str = "commande",
    timeout: Optional[int] = None,
    log_path: Optional[Path] = None,
    on_line=None,
) -> str:
    """Lance une commande, journalise sa sortie et leve StepFailed si echec.

    `on_line` recoit chaque ligne pendant l'execution ; sans lui, la sortie
    n'est connue qu'a la fin.
    """
    printable = " ".join(str(part) for part in command)
    log.debug("[%s] %s", label, printable)

    merged_env = os.environ.copy()
    # Evite qu'un PYTHONPATH/PYTHONHOME herite ne pollue l'env cible :
    # c'est la cause classique du "ImportError" en environnements multiples.
    for noisy in ("PYTHONPATH", "PYTHONHOME", "PYTHONSTARTUP"):
        merged_env.pop(noisy, None)
    merged_env["PYTHONIOENCODING"] = "utf-8"
    merged_env["PYTHONUNBUFFERED"] = "1"
    if env:
        merged_env.update(env)

    try:
        if on_line is None:
            done = subprocess.run(
                [str(part) for part in command],
                cwd=str(cwd) if cwd else None,
                env=merged_env,
                capture_output=True,
                text=True,
                encoding="utf-8",
                errors="replace",
                timeout=timeout,
                check=False,
            )
            combined = (done.stdout or "") + (done.stderr or "")
            returncode = done.returncode
        else:
            with subprocess.Popen(
                [str(part) for part in command],
                cwd=str(cwd) if cwd else None,
                env=merged_env,
                stdout=subprocess.PIPE,
                stderr=subprocess.STDOUT,
                bufsize=0,                 # non bufferise : voir _stream_output
            ) as proc:
                combined = _stream_output(proc, on_line)
                returncode = proc.wait(timeout=timeout)
    except FileNotFoundError as exc:
        raise StepFailed(
            f"{label} : executable introuvable ({command[0]}).",
            "Verifiez l'installation de l'environnement correspondant.",
        ) from exc
    except subprocess.TimeoutExpired as exc:
        raise StepFailed(
            f"{label} : delai depasse apres {timeout} s.",
            "Augmentez le delai ou reduisez la taille du lot (chunk_size).",
        ) from exc

    if log_path is not None:
        log_path.parent.mkdir(parents=True, exist_ok=True)
        log_path.write_text(f"$ {printable}\n\n{combined}", encoding="utf-8")
    log.debug("[%s] code=%s", label, returncode)

    if returncode != 0:
        tail = "\n".join(combined.strip().splitlines()[-25:])
        raise StepFailed(
            f"{label} a echoue (code {returncode}).",
            f"Journal complet : {log_path}" if log_path else "",
            log_tail=tail,
        )
    return combined
