"""Predict AgeXtend anti-aging status for SMILES from a CSV or text file."""
import argparse
import errno
import getpass
import hashlib
import os
import shutil
import socket
import subprocess
import sys
import tempfile
import uuid
from pathlib import Path

import pandas as pd
from rdkit import Chem

HERE = Path(__file__).resolve().parent
PKG = HERE / "AgeXtend"
SIGNATURIZER_BASE_URL = (
    "http://chemicalchecker.com/api/db/getSignaturizer/2021_07"
)


def _process_is_running(pid):
    try:
        os.kill(pid, 0)
    except OSError as error:
        if error.errno == errno.ESRCH or getattr(error, "winerror", None) == 87:
            return False
        raise
    return True


def _remove_abandoned_download_lock(lock_path, module_path):
    if not lock_path.is_file():
        return

    content = lock_path.read_text(encoding="utf-8").strip()
    try:
        hostname, pid_text, task_id = content.rsplit(".", 2)
        pid = int(pid_text)
    except ValueError as error:
        raise RuntimeError(
            f"Verrou de telechargement illisible : {lock_path}"
        ) from error

    if hostname.lower() != socket.gethostname().lower():
        raise RuntimeError(
            f"Un autre ordinateur semble telecharger le modele : {lock_path}"
        )
    if _process_is_running(pid):
        raise RuntimeError(
            f"Un autre telechargement AgeXtend est en cours (PID {pid})."
        )

    partial_dir = Path(f"{module_path}.{task_id}.tmp")
    if partial_dir.exists():
        shutil.rmtree(partial_dir)
    lock_path.unlink()
    print(f"Ancien telechargement interrompu nettoye : {module_path.name}")


def ensure_signaturizer_models(models=None):
    from tensorflow_hub import resolver

    if models is None:
        models = [
            f"{family}{number}"
            for family in "ABCDE"
            for number in range(1, 6)
        ]
    cache_dir = Path(resolver.tfhub_cache_dir(use_temp=True))
    cache_dir.mkdir(parents=True, exist_ok=True)
    curl = shutil.which("curl.exe") or shutil.which("curl")

    for index, model_name in enumerate(models, start=1):
        handle = f"{SIGNATURIZER_BASE_URL}/{model_name}"
        module_hash = hashlib.sha1(handle.encode("utf-8")).hexdigest()
        module_path = cache_dir / module_hash
        if (module_path / "saved_model.pb").is_file():
            print(f"[Modele {index}/{len(models)}] {model_name} deja en cache.")
            continue

        archive_path = cache_dir / f"{module_hash}.tar.gz"
        lock_path = Path(f"{module_path}.lock")
        _remove_abandoned_download_lock(lock_path, module_path)
        if module_path.exists():
            shutil.rmtree(module_path)

        bundled_model = HERE / "signaturizer_models" / module_hash
        if (bundled_model / "saved_model.pb").is_file():
            shutil.copytree(bundled_model, module_path)
            print(f"[Modele {index}/{len(models)}] {model_name} depuis le paquet.")
            continue
        if not curl:
            raise RuntimeError(
                "curl.exe est introuvable ; impossible de telecharger les "
                f"modeles Signaturizer ({model_name} manque du paquet)."
            )

        url = f"{handle}?tf-hub-format=compressed"
        temporary_module = Path(tempfile.mkdtemp(
            prefix=f"{module_hash}.{uuid.uuid4().hex}.",
            suffix=".tmp",
            dir=str(cache_dir),
        ))
        try:
            print(
                f"[Modele {index}/{len(models)}] Telechargement de "
                f"{model_name}..."
            )
            download_command = [
                        curl,
                        "--fail",
                        "--location",
                        "--progress-bar",
                        "--continue-at",
                        "-",
                        "--connect-timeout",
                        "20",
                        "--speed-limit",
                        "4096",
                        "--speed-time",
                        "120",
                        "--max-time",
                        "600",
                        "--output",
                        str(archive_path),
                        url,
                    ]
            for attempt in range(1, 6):
                result = subprocess.run(download_command, check=False)
                if result.returncode == 0:
                    break
                retryable_errors = {28, 35, 52, 55, 56}
                if result.returncode not in retryable_errors or attempt == 5:
                    if result.returncode == 28:
                        reason = "le telechargement est trop lent ou a expire"
                    else:
                        reason = (
                            f"la connexion au serveur a echoue "
                            f"(code {result.returncode})"
                        )
                    raise RuntimeError(
                        f"Pour {model_name}, {reason}. Le fichier partiel "
                        "est conserve ; relance le script pour reprendre."
                    )
                print(
                    f"Connexion interrompue pendant {model_name}; reprise "
                    f"{attempt + 1}/5 dans 5 secondes."
                )
                import time
                time.sleep(5)
            if archive_path.stat().st_size == 0:
                raise RuntimeError(
                    f"Le serveur a retourne un modele vide ({model_name})."
                )
            with archive_path.open("rb") as archive:
                resolver.DownloadManager(handle).download_and_uncompress(
                    archive, str(temporary_module)
                )
            if not (temporary_module / "saved_model.pb").is_file():
                raise RuntimeError(
                    f"Le modele telecharge {model_name} est incomplet."
                )
            os.replace(str(temporary_module), str(module_path))
            descriptor = Path(f"{module_path}.descriptor.txt")
            descriptor.write_text(
                f"Module: {handle}\n"
                f"Downloaded: {model_name}\n"
                f"Downloader Hostname: {socket.gethostname()}\n",
                encoding="utf-8",
            )
            archive_path.unlink()
        finally:
            if temporary_module.exists():
                shutil.rmtree(temporary_module)


def load_smiles(path):
    path = Path(path)
    if not path.is_file():
        raise FileNotFoundError(f"Fichier d'entree introuvable : {path}")

    if path.suffix.lower() == ".csv":
        data = pd.read_csv(path, dtype=str, keep_default_na=False)
        columns = {column.strip().lower(): column for column in data.columns}
        if "smiles" not in columns:
            raise ValueError(
                "Le CSV doit contenir une colonne nommee 'smiles'. "
                f"Colonnes trouvees : {', '.join(data.columns)}"
            )
        return [value.strip() for value in data[columns["smiles"]].tolist()]

    with path.open(encoding="utf-8-sig") as file:
        return [
            line.strip()
            for line in file
            if line.strip() and not line.lstrip().startswith("#")
        ]


def ensure_license(Predictor):
    if (PKG / "license.lic").is_file():
        status = Predictor.license()
    else:
        key = getpass.getpass(
            "Entre ta cle AgeXtend (elle ne sera pas affichee) : "
        ).strip()
        if not key:
            raise ValueError("Aucune cle fournie ; prediction annulee.")
        Predictor.license(key, package_path=str(PKG))
        if not (PKG / "license.lic").is_file():
            raise ValueError(
                "Cle refusee : aucun fichier de licence n'a ete installe. "
                "Verifie la cle et le nom de cet ordinateur."
            )
        status = Predictor.license()

    if status != "GO":
        raise ValueError(
            "Licence invalide pour cet ordinateur. "
            "Verifie la cle et le nom de cet ordinateur."
        )


def predict_file(input_path, output_path, chunk_size):
    smiles = load_smiles(input_path)
    if not smiles:
        raise ValueError("Le fichier ne contient aucun SMILES.")

    results = pd.DataFrame({
        "smiles": smiles,
        "Anti_Aging_Status": [""] * len(smiles),
        "Anti_Aging_Prob": [""] * len(smiles),
        "Erreur": [""] * len(smiles),
    })

    valid_rows = []
    for index, smile in enumerate(smiles):
        if not smile:
            results.at[index, "Erreur"] = "SMILES vide"
        elif Chem.MolFromSmiles(smile) is None:
            results.at[index, "Erreur"] = "SMILES invalide"
        else:
            valid_rows.append(index)

    if valid_rows:
        from AgeXtend import Predictor

        ensure_license(Predictor)
        ensure_signaturizer_models()

    for start in range(0, len(valid_rows), chunk_size):
        batch_rows = valid_rows[start:start + chunk_size]
        batch_smiles = [smiles[index] for index in batch_rows]
        features = Predictor.featurize(batch_smiles)
        if not isinstance(features, pd.DataFrame):
            raise RuntimeError(
                "La generation des caracteristiques a echoue. "
                "Verifie la licence et les erreurs affichees ci-dessus."
            )
        prediction = Predictor.predict(features)["Anti_Aging_Prediction"]
        if len(prediction) != len(batch_rows):
            raise RuntimeError(
                "AgeXtend a retourne un nombre de predictions different "
                "du nombre de SMILES valides du lot."
            )
        for index, (_, row) in zip(batch_rows, prediction.iterrows()):
            results.at[index, "Anti_Aging_Status"] = row["Anti_Aging_Status"]
            results.at[index, "Anti_Aging_Prob"] = row["Anti_Aging_Prob"]

    output_path = Path(output_path)
    output_path.parent.mkdir(parents=True, exist_ok=True)
    results.to_csv(output_path, index=False, encoding="utf-8-sig")
    print(
        f"{len(smiles)} SMILES lus ; {len(valid_rows)} predictions calculees. "
        f"Resultats : {output_path.resolve()}"
    )


def main():
    parser = argparse.ArgumentParser(
        description="Calcule la prediction anti-aging AgeXtend pour une liste de SMILES."
    )
    parser.add_argument(
        "--input",
        default=str(HERE / "smiles.csv"),
        help="CSV avec colonne 'smiles', ou fichier TXT avec un SMILES par ligne.",
    )
    parser.add_argument(
        "--output",
        default=str(HERE / "resultats_geroprotection.csv"),
        help="Fichier CSV de resultats.",
    )
    parser.add_argument(
        "--chunk-size",
        type=int,
        default=100,
        help="Nombre de SMILES traites par lot (defaut : 100).",
    )
    args = parser.parse_args()
    if args.chunk_size < 1:
        parser.error("--chunk-size doit etre superieur a zero.")

    try:
        predict_file(args.input, args.output, args.chunk_size)
    except (FileNotFoundError, ValueError, RuntimeError) as error:
        print(f"[ERREUR] {error}", file=sys.stderr)
        sys.exit(1)


if __name__ == "__main__":
    main()
