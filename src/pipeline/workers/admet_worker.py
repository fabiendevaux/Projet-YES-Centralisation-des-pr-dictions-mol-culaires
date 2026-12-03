# -*- coding: utf-8 -*-
"""Worker ADMET-AI : CSV de SMILES canoniques -> CSV de toutes les predictions.

Execute dans l'environnement 'admet' (Python >= 3.11, rdkit >= 2025.9,
torch >= 2.8, chemprop >= 2.2). Utilise l'API Python plutot que la commande
`admet_predict`, pour controler la sortie et obtenir un message clair quand
les modeles ne sont pas installes.

Appel :
    python admet_worker.py --input in.csv --output out.csv \
        --smiles-column smiles [--models-dir ...] [--no-drugbank] \
        [--chunk-size 0] [--mock]
"""

from __future__ import annotations

import argparse
import json
import os
import sys
import traceback
from pathlib import Path


def log(message: str) -> None:
    sys.stderr.write(f"[admet] {message}\n")
    sys.stderr.flush()


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="Worker ADMET-AI")
    parser.add_argument("--input", required=True)
    parser.add_argument("--output", required=True)
    parser.add_argument("--smiles-column", default="smiles")
    parser.add_argument("--models-dir", default="")
    parser.add_argument("--no-drugbank", action="store_true")
    parser.add_argument("--atc-code", default="")
    parser.add_argument("--chunk-size", type=int, default=0)
    parser.add_argument("--num-workers", type=int, default=-1)
    parser.add_argument("--mock", action="store_true")
    parser.add_argument("--report", default="")
    return parser.parse_args()


def read_smiles(path: str, column: str) -> list[str]:
    import csv

    csv.field_size_limit(2**31 - 1)
    with open(path, "r", encoding="utf-8-sig", newline="") as handle:
        reader = csv.DictReader(handle)
        names = reader.fieldnames or []
        resolved = next(
            (n for n in names if n and n.strip().lower() == column.strip().lower()),
            next((n for n in names if n and "smiles" in n.lower()), None),
        )
        if resolved is None:
            raise SystemExit(f"Colonne SMILES absente de {path} (colonnes : {names})")
        values = [(row.get(resolved) or "").strip() for row in reader]
    seen: set[str] = set()
    unique: list[str] = []
    for value in values:
        if value and value not in seen:
            seen.add(value)
            unique.append(value)
    return unique


def mock_frame(smiles: list[str]):
    """Predictions factices, pour tester la chaine sans torch ni modeles."""
    import hashlib

    import pandas as pd

    properties = [
        "molecular_weight", "logP", "hydrogen_bond_acceptors", "hydrogen_bond_donors",
        "QED", "tpsa", "AMES", "BBB_Martins", "Bioavailability_Ma", "CYP2D6_Veith",
        "Clearance_Hepatocyte_AZ", "DILI", "HIA_Hou", "Half_Life_Obach",
        "Pgp_Broccatelli", "Solubility_AqSolDB", "hERG", "LD50_Zhu",
    ]
    rows = []
    for value in smiles:
        digest = hashlib.sha256(value.encode("utf-8")).hexdigest()
        row: dict[str, object] = {"smiles": value}
        for index, name in enumerate(properties):
            raw = int(digest[index * 2 : index * 2 + 4] or "0", 16) % 10000
            row[name] = round(raw / 10000.0, 4)
            row[f"{name}_drugbank_approved_percentile"] = round(raw / 100.0, 2)
        rows.append(row)
    return pd.DataFrame(rows)


def main() -> None:
    args = parse_args()
    report: dict[str, object] = {"module": "admet", "input": args.input, "output": args.output}

    smiles = read_smiles(args.input, args.smiles_column)
    if not smiles:
        raise SystemExit(f"Aucun SMILES dans {args.input}")
    log(f"{len(smiles)} SMILES a traiter.")
    report["molecules_in"] = len(smiles)

    import pandas as pd

    if args.mock:
        log("MODE SIMULATION : aucune prediction reelle.")
        merged = mock_frame(smiles)
        report["mock"] = True
    else:
        try:
            from admet_ai import ADMETModel
        except ModuleNotFoundError as error:
            raise SystemExit(
                "ADMET-AI n'est pas installe dans cet environnement "
                f"({error}).\n  pip install admet-ai\n"
                "Relancez ensuite scripts/setup_envs.sh, ou utilisez --mock."
            ) from error

        kwargs: dict[str, object] = {"include_physchem": True}
        if args.models_dir:
            kwargs["models_dir"] = Path(args.models_dir)
        if args.no_drugbank:
            kwargs["drugbank_path"] = None
        if args.atc_code:
            kwargs["atc_code"] = args.atc_code
        if args.num_workers >= 0:
            kwargs["num_workers"] = args.num_workers

        log("Chargement des modeles ADMET-AI (peut prendre une minute).")
        try:
            model = ADMETModel(**kwargs)  # type: ignore[arg-type]
        except FileNotFoundError as error:
            raise SystemExit(
                "Les modeles ADMET-AI sont introuvables "
                f"({error}).\nReinstallez le paquet : pip install --force-reinstall "
                "admet-ai (les poids sont fournis avec le paquet)."
            ) from error

        chunk = args.chunk_size if args.chunk_size and args.chunk_size > 0 else len(smiles)
        frames = []
        for start in range(0, len(smiles), chunk):
            batch = smiles[start : start + chunk]
            log(f"Lot {start + 1}-{start + len(batch)} / {len(smiles)}")
            preds = model.predict(smiles=batch)
            if isinstance(preds, dict):  # une seule molecule
                preds = pd.DataFrame([preds], index=batch)
            frame = preds.reset_index()
            frame = frame.rename(columns={frame.columns[0]: "smiles"})
            frames.append(frame)
        merged = pd.concat(frames, ignore_index=True) if len(frames) > 1 else frames[0]

    output_dir = os.path.dirname(os.path.abspath(args.output))
    if output_dir:
        os.makedirs(output_dir, exist_ok=True)
    temporary = args.output + ".tmp"
    merged.to_csv(temporary, index=False)
    os.replace(temporary, args.output)
    log(f"Ecrit : {args.output} ({len(merged)} lignes, {len(merged.columns)} colonnes)")

    report["molecules_out"] = int(len(merged))
    report["columns"] = [str(c) for c in merged.columns]
    if args.report:
        with open(args.report, "w", encoding="utf-8") as handle:
            json.dump(report, handle, indent=2)


if __name__ == "__main__":
    try:
        main()
    except SystemExit:
        raise
    except Exception:
        traceback.print_exc()
        sys.exit(1)
