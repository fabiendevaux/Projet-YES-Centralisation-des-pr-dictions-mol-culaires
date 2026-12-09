"""Build a self-contained Windows distribution from the working installation."""

from __future__ import annotations

import argparse
import hashlib
import re
import shutil
import subprocess
import tempfile
from datetime import datetime
from pathlib import Path
from typing import Iterable, List, Set


SIGNATURIZER_BASE_URL = (
    "http://chemicalchecker.com/api/db/getSignaturizer/2021_07"
)


def _normalized_name(name: str) -> str:
    return re.sub(r"[-_.]+", "-", name).lower()


def _ignore_project_files(
    project_dir: Path,
    current_dir: str,
    names: List[str],
) -> Set[str]:
    current = Path(current_dir).resolve()
    ignored = {
        name
        for name in names
        if name.lower()
        in {
            ".git",
            ".pytest_cache",
            ".venv",
            "__pycache__",
            "agextendruntime",
        }
        or name.lower() == "license.lic"
        or name.lower().endswith(".pyc")
    }

    if current == project_dir:
        ignored.update(
            name for name in names if name in {"Bdd", "Result", "tests"}
        )
    elif current == project_dir / "Module":
        ignored.update(name for name in names if name == "AgeXtend-main")

    admet_source = project_dir / "Module" / "admet_ai-main"
    if current == admet_source:
        ignored.update(
            name
            for name in names
            if name in {"docs", "requirements_frozen.txt", "scripts", "tests"}
        )
    return ignored


def _installed_requirements(
    python: Path,
    excluded_packages: Iterable[str],
) -> List[str]:
    excluded = {_normalized_name(name) for name in excluded_packages}
    result = subprocess.run(
        [str(python), "-m", "pip", "list", "--format=freeze"],
        check=True,
        capture_output=True,
        text=True,
    )
    requirements = []
    for line in result.stdout.splitlines():
        if not line.strip():
            continue
        name, separator, version = line.partition("==")
        if not separator or not name.strip() or not version.strip():
            raise RuntimeError(
                f"Impossible de figer cette dependance installee : {line}"
            )
        if _normalized_name(name) not in excluded:
            requirements.append(f"{name.strip()}=={version.strip()}")
    return sorted(requirements, key=lambda item: _normalized_name(item.split("==", 1)[0]))


def _write_requirements(path: Path, requirements: List[str]) -> None:
    if not requirements:
        raise RuntimeError(f"Aucune dependance trouvee pour {path.name}.")
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(
        "# Versions relevees dans les environnements valides de l'expediteur.\n"
        + "\n".join(requirements)
        + "\n",
        encoding="utf-8",
    )


def _copy_cached_wheel(
    python: Path,
    package: str,
    version: str,
    wheelhouse: Path,
) -> Path:
    result = subprocess.run(
        [str(python), "-m", "pip", "cache", "dir"],
        check=True,
        capture_output=True,
        text=True,
    )
    cache_dir = Path(result.stdout.strip()) / "wheels"
    expected_prefix = f"{_normalized_name(package).replace('-', '_')}-{version}-"
    matches = [
        path
        for path in cache_dir.rglob("*.whl")
        if path.name.lower().startswith(expected_prefix.lower())
    ]
    if not matches:
        raise FileNotFoundError(
            f"La roue locale {package}=={version} est absente du cache pip "
            f"({cache_dir})."
        )
    destination = wheelhouse / matches[0].name
    shutil.copy2(matches[0], destination)
    return destination


def _download_wheels(
    python: Path,
    requirements_path: Path,
    wheelhouse: Path,
    *,
    pytorch_cpu_index: bool = False,
) -> None:
    command = [
        str(python),
        "-m",
        "pip",
        "wheel",
        "--disable-pip-version-check",
        "--no-cache-dir",
        "--no-deps",
        "--index-url",
        "https://pypi.org/simple",
        "--wheel-dir",
        str(wheelhouse),
    ]
    if pytorch_cpu_index:
        command.extend(
            [
            "--extra-index-url",
            "https://download.pytorch.org/whl/cpu",
            ]
        )
    command.extend(["--requirement", str(requirements_path)])
    subprocess.run(command, check=True)
    if not any(wheelhouse.glob("*.whl")):
        raise RuntimeError(f"Aucune roue Python generee dans {wheelhouse}.")
    if pytorch_cpu_index and not any(
        "+cpu" in path.name.lower()
        for path in wheelhouse.glob("torch-*.whl")
    ):
        raise RuntimeError(
            "La roue PyTorch CPU attendue n'a pas ete telechargee."
        )


def _copy_signaturizer_models(runtime: Path) -> int:
    cache_dir = Path(tempfile.gettempdir()) / "tfhub_modules"
    bundled_dir = runtime / "signaturizer_models"
    bundled_dir.mkdir()
    copied = 0
    for family in "ABCDE":
        for number in range(1, 6):
            model_name = f"{family}{number}"
            handle = f"{SIGNATURIZER_BASE_URL}/{model_name}"
            module_hash = hashlib.sha1(handle.encode("utf-8")).hexdigest()
            source = cache_dir / module_hash
            if not (source / "saved_model.pb").is_file():
                raise FileNotFoundError(
                    f"Modele Signaturizer {model_name} absent du cache local : "
                    f"{source}"
                )
            shutil.copytree(source, bundled_dir / module_hash)
            copied += 1
    return copied


def build_distribution(project_dir: Path, destination_parent: Path) -> Path:
    project_dir = project_dir.resolve()
    destination_parent = destination_parent.resolve()
    # Les deux moteurs vivent desormais tous les deux dans Module.
    source_root = project_dir / "Module" / "AgeXtendRuntime"
    admet_source = project_dir / "Module" / "admet_ai-main"
    agextend_package = source_root / "AgeXtend"
    signaturizer_helper = source_root / "predict_smiles.py"
    agextend_python = source_root / ".venv" / "Scripts" / "python.exe"
    admet_python = admet_source / ".venv" / "Scripts" / "python.exe"
    signaturizer_package = source_root / "vendor" / "signaturizer"
    signaturizer_license = (
        source_root / "licenses" / "SIGNATURIZER-LICENSE.txt"
    )

    required_files = {
        agextend_package / "Predictor.py": "Package AgeXtend",
        signaturizer_helper: "Helper Signaturizer",
        signaturizer_package / "__init__.py": "Package Signaturizer",
        signaturizer_license: "Licence Signaturizer",
        agextend_python: "Environnement AgeXtend Python 3.8",
        admet_python: "Environnement ADMET-AI Python 3.12",
        admet_source / "pyproject.toml": "Sources ADMET-AI",
        project_dir / "INSTALLATION_PROJET_YES.bat": "Installateur du projet",
        project_dir / "LANCER_PROJET_YES.bat": "Lanceur du projet",
        project_dir / "README.md": "README du projet",
        project_dir / "docs" / "GUIDE_FONCTIONNEMENT.md": "Guide de fonctionnement",
    }
    for path, description in required_files.items():
        if not path.is_file():
            raise FileNotFoundError(f"{description} introuvable : {path}")

    if project_dir in destination_parent.parents or destination_parent == project_dir:
        raise ValueError(
            "Choisissez un dossier de destination hors du dossier projet_yes."
        )

    destination_parent.mkdir(parents=True, exist_ok=True)
    stamp = datetime.now().strftime("%Y%m%d_%H%M%S")
    destination = destination_parent / f"ProjetYES_Windows_Partage_{stamp}"
    staging = destination.with_name(destination.name + ".building")
    if destination.exists() or staging.exists():
        raise FileExistsError(f"Le dossier de destination existe deja : {destination}")

    try:
        shutil.copytree(
            project_dir,
            staging,
            ignore=lambda directory, names: _ignore_project_files(
                project_dir, directory, names
            ),
        )
        (staging / "Bdd").mkdir(exist_ok=True)
        (staging / "Result").mkdir(exist_ok=True)

        runtime = staging / "Module" / "AgeXtendRuntime"
        runtime.mkdir(parents=True)
        shutil.copytree(
            agextend_package,
            runtime / "AgeXtend",
            ignore=shutil.ignore_patterns(
                "__pycache__", "*.pyc", "license.lic"
            ),
        )
        shutil.copy2(signaturizer_helper, runtime / "predict_smiles.py")
        shutil.copytree(
            signaturizer_package,
            runtime / "vendor" / "signaturizer",
            ignore=shutil.ignore_patterns("__pycache__", "*.pyc"),
        )
        licenses = runtime / "licenses"
        licenses.mkdir()
        shutil.copy2(
            signaturizer_license,
            licenses / "SIGNATURIZER-LICENSE.txt",
        )
        model_count = _copy_signaturizer_models(runtime)

        wheel_root = staging / "offline_wheels"
        agextend_wheels = wheel_root / "agextend_py38"
        admet_wheels = wheel_root / "admet_py312"
        agextend_wheels.mkdir(parents=True)
        admet_wheels.mkdir(parents=True)

        agextend_requirements = _installed_requirements(
            agextend_python,
            {"AgeXtend", "signaturizer"},
        )
        admet_requirements = _installed_requirements(
            admet_python,
            {"admet-ai"},
        )
        agextend_lock = staging / "offline_wheels" / "offline_requirements_agextend_py38.txt"
        admet_lock = staging / "offline_wheels" / "offline_requirements_admet_py312.txt"
        _write_requirements(agextend_lock, agextend_requirements)
        _write_requirements(admet_lock, admet_requirements)

        print("Telechargement des dependances AgeXtend pour Windows/Python 3.8...")
        agextend_download_lock = (
            staging / "offline_wheels" / "offline_requirements_agextend_download_py38.txt"
        )
        _write_requirements(
            agextend_download_lock,
            [
                requirement
                for requirement in agextend_requirements
                if _normalized_name(requirement.split("==", 1)[0]) != "jax"
            ],
        )
        _download_wheels(
            agextend_python,
            agextend_download_lock,
            agextend_wheels,
        )
        agextend_download_lock.unlink()
        jax_requirement = next(
            requirement
            for requirement in agextend_requirements
            if _normalized_name(requirement.split("==", 1)[0]) == "jax"
        )
        _copy_cached_wheel(
            agextend_python,
            "jax",
            jax_requirement.split("==", 1)[1],
            agextend_wheels,
        )
        print("Telechargement des dependances ADMET-AI pour Windows/Python 3.12...")
        _download_wheels(
            admet_python,
            admet_lock,
            admet_wheels,
            pytorch_cpu_index=True,
        )

        print("Construction de la roue locale ADMET-AI...")
        staged_admet_source = staging / "Module" / "admet_ai-main"
        subprocess.run(
            [
                str(admet_python),
                "-m",
                "pip",
                "wheel",
                "--disable-pip-version-check",
                "--no-cache-dir",
                "--no-deps",
                "--no-build-isolation",
                "--wheel-dir",
                str(admet_wheels),
                str(staged_admet_source),
            ],
            check=True,
        )
        if not any(admet_wheels.glob("admet_ai-*.whl")):
            raise RuntimeError("La roue ADMET-AI locale n'a pas ete generee.")

        print(f"Modeles Signaturizer integres : {model_count}/25")
        staging.rename(destination)
    except Exception:
        if staging.exists():
            shutil.rmtree(staging)
        raise

    return destination


def main() -> int:
    project_dir = Path(__file__).resolve().parents[1]
    parser = argparse.ArgumentParser(
        description="Prepare un paquet Windows autonome de Projet YES."
    )
    parser.add_argument(
        "destination_parent",
        nargs="?",
        type=Path,
        default=project_dir.parent,
        help="Dossier dans lequel creer le paquet partageable.",
    )
    args = parser.parse_args()
    destination = build_distribution(project_dir, args.destination_parent)
    print()
    print(f"Paquet complet cree : {destination}")
    print("Compressez ce dossier et transmettez le ZIP aux destinataires.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
