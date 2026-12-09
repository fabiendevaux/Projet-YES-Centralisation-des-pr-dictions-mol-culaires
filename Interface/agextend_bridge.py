"""Run AgeXtend predictions from the Projet Yes interface."""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path
from typing import Dict, List, Optional

import pandas as pd
from rdkit import Chem

from smiles_validation import detect_delimiter


SMILES_COLUMNS = ("smiles", "canonical_smiles", "smile")
# Les neuf hallmarks du vieillissement predits par AgeXtend, dans l'ordre de
# son propre tableau. Pour chacun : le code AgeXtend, la colonne de statut et
# la colonne de probabilite qu'il produit, et le libelle lisible.
HALLMARKS = (
    ("AIC", "Communication intercellulaire alteree"),
    ("CS", "Senescence cellulaire"),
    ("DNS", "Dereglement de la detection des nutriments"),
    ("EA", "Alterations epigenetiques"),
    ("GI", "Instabilite genomique"),
    ("LP", "Perte de proteostasie"),
    ("MD", "Dysfonction mitochondriale"),
    ("SCE", "Epuisement des cellules souches"),
    ("TA", "Attrition des telomeres"),
)


def hallmark_columns() -> List[str]:
    """Return the hallmark column names written in the geroprotection table."""
    columns: List[str] = []
    for code, _ in HALLMARKS:
        columns.append(f"Hallmark_{code}_Statut")
        columns.append(f"Hallmark_{code}_Prob")
    return columns


FULL_OUTPUTS = {
    "Explainability_Toxicity_Status": "explainability_toxicity_status.csv",
    "Explainability_Toxicity_Probabilities": "explainability_toxicity_probabilities.csv",
    "Explainability_response": "hallmark_similarity.csv",
    "Druggability_and_Potential_Targets": "targets_and_druggability.csv",
}


STEP_PREFIX = "[ETAPE]"


def report_step(message: str) -> None:
    """Announce an intermediate step so the interface can show progress.

    The line goes to stderr, flushed at once: stdout stays reserved for the
    JSON summary, and the interface reads these markers live.
    """
    print(f"{STEP_PREFIX} {message}", file=sys.stderr, flush=True)


def load_smiles(input_path: Path) -> List[str]:
    suffix = input_path.suffix.lower()
    if suffix in (".csv", ".tsv"):
        data = pd.read_csv(
            input_path,
            sep=detect_delimiter(input_path),
            dtype=str,
            keep_default_na=False,
        )
        columns = {
            str(column).strip().lower(): column
            for column in data.columns
        }
        column = next(
            (columns[name] for name in SMILES_COLUMNS if name in columns),
            None,
        )
        if column is None:
            raise ValueError(
                "La base doit contenir une colonne smiles, "
                "canonical_smiles ou smile."
            )
        return [str(value).strip() for value in data[column].tolist()]

    if suffix in (".txt", ".smi"):
        with input_path.open(encoding="utf-8-sig") as file:
            return [
                line.strip()
                for line in file
                if line.strip() and not line.lstrip().startswith("#")
            ]

    if suffix in (".xlsx", ".xls"):
        data = pd.read_excel(input_path, dtype=str).fillna("")
        columns = {
            str(column).strip().lower(): column
            for column in data.columns
        }
        column = next(
            (columns[name] for name in SMILES_COLUMNS if name in columns),
            None,
        )
        if column is None:
            raise ValueError(
                "Le classeur doit contenir une colonne smiles, "
                "canonical_smiles ou smile."
            )
        return [str(value).strip() for value in data[column].tolist()]

    raise ValueError(
        "Format AgeXtend non pris en charge. Utilisez CSV, TSV, TXT, SMI "
        "ou Excel avec une colonne smiles."
    )


def normalize_smiles_column(data: pd.DataFrame) -> pd.DataFrame:
    data = data.copy()
    if "smiles" not in data.columns:
        candidate = next(
            (
                column for column in data.columns
                if str(column).strip().lower() in ("query_smiles", "smile")
            ),
            None,
        )
        if candidate is not None:
            data.rename(columns={candidate: "smiles"}, inplace=True)
    return data


def append_output(
    collected: Dict[str, List[pd.DataFrame]],
    name: str,
    value: object,
) -> None:
    if not isinstance(value, pd.DataFrame):
        raise RuntimeError(
            f"La sortie AgeXtend {name} n'est pas un tableau exploitable."
        )
    collected[name].append(normalize_smiles_column(value))


def resolve_agextend_root(agextend_root: Optional[Path]) -> Path:
    root = (
        agextend_root
        if agextend_root is not None
        else Path(__file__).resolve().parents[2]
    ).resolve()
    if not (root / "AgeXtend").is_dir():
        raise FileNotFoundError(
            f"Package AgeXtend introuvable dans {root}"
        )
    if not (root / "predict_smiles.py").is_file():
        raise FileNotFoundError(
            f"Helper Signaturizer introuvable dans {root}"
        )
    root_string = str(root)
    if root_string not in sys.path:
        sys.path.insert(0, root_string)
    return root


def license_is_active(agextend_root: Path) -> bool:
    root = resolve_agextend_root(agextend_root)
    if not (root / "AgeXtend" / "license.lic").is_file():
        return False
    from AgeXtend import Predictor

    return Predictor.license() == "GO"


def activate_agextend_license(agextend_root: Path, key: str) -> None:
    root = resolve_agextend_root(agextend_root)
    if license_is_active(root):
        raise RuntimeError(
            "AgeXtend est deja active sur cet ordinateur."
        )
    if not key.strip():
        raise ValueError("La cle AgeXtend ne peut pas etre vide.")

    from AgeXtend import Predictor

    package_path = root / "AgeXtend"
    Predictor.license(key.strip(), str(package_path))
    if not (package_path / "license.lic").is_file():
        raise RuntimeError(
            "Activation AgeXtend refusee. Verifiez la cle aupres du "
            "fournisseur; elle n'a pas ete conservee."
        )
    if Predictor.license() != "GO":
        raise RuntimeError(
            "La licence enregistree n'est pas valide sur cet ordinateur."
        )


def _fill_hallmarks(
    results: pd.DataFrame,
    batch_rows: List[int],
    batch_smiles: List[str],
    status: object,
    probability: object,
) -> int:
    """Copy the nine hallmark predictions into the result rows.

    AgeXtend only predicts the hallmarks for the molecules its anti-aging
    model classes positive; the other rows keep empty cells. Returns the
    number of rows filled, so the summary can report the coverage.
    """
    if not isinstance(status, pd.DataFrame) or "smiles" not in status.columns:
        report_step("hallmarks indisponibles pour ce lot.")
        return 0

    def by_smiles(frame: object) -> Dict[str, "pd.Series"]:
        indexed: Dict[str, "pd.Series"] = {}
        if not isinstance(frame, pd.DataFrame) or "smiles" not in frame.columns:
            return indexed
        for _, row in frame.iterrows():
            key = str(row.get("smiles", "")).strip()
            if key and key not in indexed:
                indexed[key] = row
        return indexed

    status_rows = by_smiles(status)
    probability_rows = by_smiles(probability)

    filled = 0
    for index, smiles_value in zip(batch_rows, batch_smiles):
        key = str(smiles_value).strip()
        status_row = status_rows.get(key)
        if status_row is None:
            continue
        probability_row = probability_rows.get(key)
        for code, _label in HALLMARKS:
            value = status_row.get(f"{code}_Prediction_Status")
            if value is not None and not pd.isna(value):
                results.at[index, f"Hallmark_{code}_Statut"] = value
            if probability_row is None:
                continue
            value = probability_row.get(f"{code}_Prob1")
            if value is not None and not pd.isna(value):
                results.at[index, f"Hallmark_{code}_Prob"] = value
        filled += 1
    return filled


def summarize_full_outputs(
    geroprotection: pd.DataFrame,
    collected: Dict[str, List[pd.DataFrame]],
    output_dir: Path,
) -> None:
    summary = geroprotection.copy()
    for name, filename in FULL_OUTPUTS.items():
        parts = collected[name]
        data = (
            pd.concat(parts, ignore_index=True, sort=False)
            if parts
            else pd.DataFrame(columns=["smiles"])
        )
        data = normalize_smiles_column(data)
        data.to_csv(output_dir / filename, index=False, encoding="utf-8-sig")

        if name not in (
            "Explainability_Toxicity_Status",
            "Explainability_Toxicity_Probabilities",
        ) or "smiles" not in data.columns:
            continue
        columns = [
            column for column in data.columns
            if column == "smiles" or column not in summary.columns
        ]
        unique_data = data[columns].drop_duplicates(
            subset=["smiles"],
            keep="first",
        )
        summary = summary.merge(unique_data, on="smiles", how="left")

    summary.to_csv(
        output_dir / "agextend_full_summary.csv",
        index=False,
        encoding="utf-8-sig",
    )


def run(
    input_path: Path,
    output_dir: Path,
    mode: str,
    chunk_size: int,
    agextend_root: Optional[Path] = None,
) -> None:
    report_step(f"lecture de {input_path.name}...")
    smiles = load_smiles(input_path)
    if not smiles:
        raise ValueError("Le fichier d'entree ne contient aucun SMILES.")
    existing_outputs = (
        [path for path in output_dir.iterdir() if path.name != "execution.log"]
        if output_dir.exists()
        else []
    )
    if existing_outputs:
        raise FileExistsError(
            f"Le dossier de sortie n'est pas vide : {output_dir}"
        )
    output_dir.mkdir(parents=True, exist_ok=True)

    report_step(f"{len(smiles)} SMILES lus, controle de validite...")
    row_smiles = pd.Series(smiles, dtype=str)
    valid_mask = row_smiles.map(
        lambda value: bool(value) and Chem.MolFromSmiles(value) is not None
    )
    valid_rows = [index for index, valid in enumerate(valid_mask) if valid]
    invalid_rows = [index for index, valid in enumerate(valid_mask) if not valid]

    results = pd.DataFrame({
        "Input_Row": range(1, len(smiles) + 1),
        "smiles": smiles,
        "Anti_Aging_Status": [""] * len(smiles),
        "Anti_Aging_Prob": [""] * len(smiles),
        **{column: [""] * len(smiles) for column in hallmark_columns()},
        "Erreur": [""] * len(smiles),
    })
    for index in invalid_rows:
        results.at[index, "Erreur"] = (
            "SMILES vide" if not smiles[index] else "SMILES invalide"
        )

    report_step(
        f"{len(valid_rows)} SMILES valides, {len(invalid_rows)} invalides."
    )
    if valid_rows:
        report_step("chargement d'AgeXtend et des modeles de signature...")
        agextend_root = resolve_agextend_root(agextend_root)
        from AgeXtend import Predictor
        from predict_smiles import ensure_signaturizer_models

        if Predictor.license() != "GO":
            raise RuntimeError(
                "La licence AgeXtend n'est pas valide dans son environnement "
                "habituel. Aucun calcul n'a ete lance."
            )
        ensure_signaturizer_models()

        hallmark_count = 0
        full_collected = {
            name: [] for name in FULL_OUTPUTS
        }
        batch_count = (len(valid_rows) + chunk_size - 1) // chunk_size
        for number, start in enumerate(
            range(0, len(valid_rows), chunk_size),
            start=1,
        ):
            batch_rows = valid_rows[start:start + chunk_size]
            batch_smiles = [smiles[index] for index in batch_rows]
            report_step(
                f"lot {number}/{batch_count} : signatures de "
                f"{len(batch_smiles)} molecule(s)..."
            )
            features = Predictor.featurize(batch_smiles)
            if not isinstance(features, pd.DataFrame):
                raise RuntimeError(
                    "AgeXtend n'a pas genere les caracteristiques du lot."
                )
            report_step(
                f"lot {number}/{batch_count} : geroprotection et 9 hallmarks..."
            )
            # AgeXtend_HallMark_Predictions applique le meme modele anti-aging
            # que AgeXtend_Predictions, et ajoute les neuf modeles de hallmark.
            predicted, hallmark_status, hallmark_probability = (
                Predictor.AgeXtend_HallMark_Predictions(features, True)
            )
            if len(predicted) != len(batch_rows):
                raise RuntimeError(
                    "Le nombre de predictions AgeXtend ne correspond pas "
                    "au nombre de SMILES valides."
                )
            for index, (_, row) in zip(batch_rows, predicted.iterrows()):
                results.at[index, "Anti_Aging_Status"] = row["Anti_Aging_Status"]
                results.at[index, "Anti_Aging_Prob"] = row["Anti_Aging_Prob"]

            hallmark_count += _fill_hallmarks(
                results,
                batch_rows,
                batch_smiles,
                hallmark_status,
                hallmark_probability,
            )

            if mode != "full":
                continue
            positive_smiles = predicted.loc[
                predicted["Anti_Aging_Status"] == 1,
                "smiles",
            ].tolist()
            if not positive_smiles:
                continue
            positive_features = features[
                features["smiles"].isin(positive_smiles)
            ].reset_index(drop=True)
            outputs = Predictor.predict(
                positive_features,
                probs=True,
                HC=True,
                TS=True,
                BDL=True,
            )
            for name in FULL_OUTPUTS:
                append_output(full_collected, name, outputs[name])

        report_step("ecriture du CSV de geroprotection...")
        results.to_csv(
            output_dir / "geroprotection.csv",
            index=False,
            encoding="utf-8-sig",
        )
        if mode == "full":
            summarize_full_outputs(results, full_collected, output_dir)
    else:
        results.to_csv(
            output_dir / "geroprotection.csv",
            index=False,
            encoding="utf-8-sig",
        )
        if mode == "full":
            summarize_full_outputs(
                results,
                {name: [] for name in FULL_OUTPUTS},
                output_dir,
            )

    summary = {
        "mode": mode,
        "input_rows": len(smiles),
        "predicted": len(valid_rows),
        "invalid": len(invalid_rows),
        "class_1": int(
            (results["Anti_Aging_Status"].astype(str) == "1").sum()
        ),
        "class_0": int(
            (results["Anti_Aging_Status"].astype(str) == "0").sum()
        ),
        "hallmarks": hallmark_count,
    }
    (output_dir / "run_summary.json").write_text(
        json.dumps(summary, indent=2),
        encoding="utf-8",
    )
    print(json.dumps(summary, ensure_ascii=False))


def main() -> None:
    parser = argparse.ArgumentParser(
        description="Pont entre l'interface Projet Yes et AgeXtend."
    )
    parser.add_argument("--input", type=Path)
    parser.add_argument("--output-dir", type=Path)
    parser.add_argument("--agextend-root", type=Path)
    parser.add_argument("--activate", action="store_true")
    parser.add_argument("--license-status", action="store_true")
    parser.add_argument(
        "--mode",
        choices=("geroprotection", "full"),
        default="geroprotection",
    )
    parser.add_argument("--chunk-size", type=int, default=100)
    args = parser.parse_args()
    if args.activate and args.license_status:
        parser.error("--activate et --license-status sont incompatibles.")
    if args.activate or args.license_status:
        if args.agextend_root is None:
            parser.error("--agextend-root est requis pour la gestion de licence.")
        try:
            if args.license_status:
                marker = "ACTIVE" if license_is_active(args.agextend_root) else "INACTIVE"
                print(f"AGEXTEND_LICENSE_STATUS={marker}")
            else:
                key = sys.stdin.readline().rstrip("\r\n")
                activate_agextend_license(args.agextend_root, key)
                print("AGEXTEND_LICENSE_STATUS=ACTIVE")
        except (FileNotFoundError, ValueError, RuntimeError) as error:
            print(f"[ERREUR] {error}", file=sys.stderr)
            raise SystemExit(1) from error
        return
    if args.input is None or args.output_dir is None:
        parser.error("--input et --output-dir sont requis pour une prediction.")
    if args.chunk_size < 1:
        parser.error("--chunk-size doit etre superieur a zero.")
    try:
        run(
            args.input,
            args.output_dir,
            args.mode,
            args.chunk_size,
            args.agextend_root,
        )
    except (FileNotFoundError, FileExistsError, ValueError, RuntimeError) as error:
        print(f"[ERREUR] {error}", file=sys.stderr)
        raise SystemExit(1) from error


if __name__ == "__main__":
    main()
