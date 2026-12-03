"""Chargement et resolution de la configuration.

Priorite (du plus faible au plus fort) :
  1. defauts codes ici (DEFAULTS)
  2. config/config.toml
  3. config/secrets.toml (uniquement la licence)
  4. variables d'environnement (PROJET_YES_*, AGEXTEND_LICENSE)
  5. options de la ligne de commande
"""

from __future__ import annotations

import copy
import os
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Dict

try:  # python >= 3.11
    import tomllib
except ModuleNotFoundError:  # pragma: no cover - couvert par le doctor
    tomllib = None  # type: ignore[assignment]

from .errors import ConfigError

DEFAULTS: Dict[str, Any] = {
    "paths": {
        "input_dir": "bdd/input",
        "smi_dir": "bdd/smi canonisé",
        "csv_dir": "bdd/csv",
        "work_dir": "work",
        "result_dir": "results",
        "log_dir": "logs",
        "module_dir": "modules",
    },
    "openbabel": {
        "executable": "auto",
        "output_format": "can",
        "unique": True,
        "keep_title": True,
        "batch_size": 0,
        "fallback_formats": [
            "sdf", "mol", "mol2", "pdb", "xyz", "smi", "smiles", "can",
            "inchi", "cml", "cif", "pdbqt", "mdl", "sd", "mrv", "gjf",
        ],
    },
    "smiles": {
        "column": "smiles",
        "id_column": "mol_id",
        "accepted_columns": ["smiles", "smile", "canonical_smiles", "SMILES", "Smiles"],
    },
    "agextend": {
        "env": "agextend",
        "license_key": "",
        "probs": True,
        "hc": True,
        "ts": True,
        "bdl": True,
        "chunk_size": 2000,
        "prefix": "agex_",
        "keep": "geroprotective",
    },
    "admet": {
        "env": "admet",
        "prefix": "admet_",
        "keep": "all",
        "drugbank_reference": True,
        "chunk_size": 0,
    },
    "merge": {
        "on": "smiles",
        "how": "outer",
        "filename_suffix": "_merged",
        "write_manifest": True,
    },
    "environments": {
        "core": {"kind": "system", "python": ""},
        "agextend": {"kind": "venv", "name": "agextend", "python": "", "python_version": "3.8"},
        "admet": {"kind": "venv", "name": "admet", "python": "", "python_version": "3.11"},
    },
    "run": {
        "validate_smiles": True,
        "mock": False,
        "resume": True,
    },
}

# Variables d'environnement reconnues -> (section, cle)
ENV_OVERRIDES = {
    "PROJET_YES_OBABEL": ("openbabel", "executable"),
    "PROJET_YES_MOCK": ("run", "mock"),
    "PROJET_YES_RESULT_DIR": ("paths", "result_dir"),
    "PROJET_YES_WORK_DIR": ("paths", "work_dir"),
}

_TRUE = {"1", "true", "yes", "on", "oui"}
_FALSE = {"0", "false", "no", "off", "non"}


def _deep_merge(base: Dict[str, Any], extra: Dict[str, Any]) -> Dict[str, Any]:
    out = copy.deepcopy(base)
    for key, value in extra.items():
        if isinstance(value, dict) and isinstance(out.get(key), dict):
            out[key] = _deep_merge(out[key], value)
        else:
            out[key] = value
    return out


def find_project_root(start: Path | None = None) -> Path:
    """Remonte depuis ce fichier (ou `start`) jusqu'au dossier du projet.

    La racine est le premier dossier parent qui contient `config/` ou
    `modules/`. Cela rend la pipeline insensible au repertoire courant, qui
    etait une des causes d'echec de la version precedente.
    """
    here = (start or Path(__file__)).resolve()
    for candidate in [here, *here.parents]:
        if candidate.is_dir() and (candidate / "config").is_dir() and (candidate / "src").is_dir():
            return candidate
    # repli : src/pipeline/config.py -> racine = parents[2]
    return Path(__file__).resolve().parents[2]


def _load_toml(path: Path) -> Dict[str, Any]:
    if not path.is_file():
        return {}
    if tomllib is None:
        raise ConfigError(
            f"Impossible de lire {path.name} : le module tomllib est absent.",
            "L'environnement 'core' doit utiliser Python 3.11 ou plus recent.",
        )
    with path.open("rb") as handle:
        return tomllib.load(handle)


def _coerce_bool(value: Any) -> Any:
    if isinstance(value, str):
        low = value.strip().lower()
        if low in _TRUE:
            return True
        if low in _FALSE:
            return False
    return value


@dataclass
class Config:
    """Configuration resolue, avec chemins absolus."""

    root: Path
    data: Dict[str, Any] = field(default_factory=dict)

    # --- acces generique ---------------------------------------------------
    def section(self, name: str) -> Dict[str, Any]:
        value = self.data.get(name, {})
        if not isinstance(value, dict):
            raise ConfigError(f"La section [{name}] de config.toml est invalide.")
        return value

    def get(self, section: str, key: str, default: Any = None) -> Any:
        return self.section(section).get(key, default)

    # --- chemins -----------------------------------------------------------
    def path(self, key: str) -> Path:
        raw = str(self.get("paths", key, DEFAULTS["paths"].get(key, key)))
        candidate = Path(raw)
        return candidate if candidate.is_absolute() else (self.root / candidate)

    @property
    def input_dir(self) -> Path:
        return self.path("input_dir")

    @property
    def smi_dir(self) -> Path:
        return self.path("smi_dir")

    @property
    def csv_dir(self) -> Path:
        return self.path("csv_dir")

    @property
    def work_dir(self) -> Path:
        return self.path("work_dir")

    @property
    def result_dir(self) -> Path:
        return self.path("result_dir")

    @property
    def log_dir(self) -> Path:
        return self.path("log_dir")

    @property
    def module_dir(self) -> Path:
        return self.path("module_dir")

    @property
    def envs_dir(self) -> Path:
        return self.root / "envs"

    @property
    def smiles_column(self) -> str:
        return str(self.get("smiles", "column", "smiles"))

    @property
    def id_column(self) -> str:
        return str(self.get("smiles", "id_column", "mol_id"))

    @property
    def mock(self) -> bool:
        return bool(_coerce_bool(self.get("run", "mock", False)))

    def ensure_dirs(self) -> None:
        for key in ("input_dir", "smi_dir", "csv_dir", "work_dir", "result_dir", "log_dir"):
            self.path(key).mkdir(parents=True, exist_ok=True)

    # --- licence -----------------------------------------------------------
    def agextend_license(self) -> str:
        """Cle de licence AgeXtend, ou chaine vide si absente."""
        for source in (
            os.environ.get("AGEXTEND_LICENSE", ""),
            str(self.get("agextend", "license_key", "") or ""),
        ):
            if source.strip():
                return source.strip()
        return ""


def load_config(
    root: Path | None = None,
    overrides: Dict[str, Dict[str, Any]] | None = None,
) -> Config:
    """Charge la configuration complete."""
    project_root = (root or find_project_root()).resolve()
    data = copy.deepcopy(DEFAULTS)

    config_file = project_root / "config" / "config.toml"
    data = _deep_merge(data, _load_toml(config_file))

    secrets = _load_toml(project_root / "config" / "secrets.toml")
    if secrets:
        data = _deep_merge(data, secrets)

    for env_name, (sec, key) in ENV_OVERRIDES.items():
        raw = os.environ.get(env_name)
        if raw is not None and raw != "":
            data.setdefault(sec, {})[key] = _coerce_bool(raw)

    if overrides:
        data = _deep_merge(data, overrides)

    # normalise les booleens venus de chaines
    for sec in ("openbabel", "agextend", "admet", "merge", "run"):
        for key, value in list(data.get(sec, {}).items()):
            data[sec][key] = _coerce_bool(value)

    return Config(root=project_root, data=data)
