# -*- coding: utf-8 -*-
"""Worker AgeXtend : CSV de SMILES canoniques -> CSV de predictions.

Execute dans l'environnement 'agextend' (Python 3.8, rdkit 2022.3.1,
tensorflow 2.12, signaturizer). Compatible Python 3.8 : pas d'annotations
`X | None`, pas de match, pas de tomllib.

Appel :
    python agextend_worker.py --input in.csv --output out.csv \
        --smiles-column smiles [--license CLE] [--probs] [--hc] [--ts] [--bdl] \
        [--chunk-size 2000] [--modules-dir .../modules/agextend] [--mock]

Sortie : un CSV large, une ligne par SMILES, toutes les colonnes renvoyees
par AgeXtend (fusionnees sur 'smiles'). Le filtrage geroprotecteur est fait
par l'orchestrateur, pas ici : le worker produit tout, on jette ensuite.
"""

from __future__ import print_function

import argparse
import json
import os
import sys
import traceback


def log(message):
    sys.stderr.write("[agextend] %s\n" % message)
    sys.stderr.flush()


def parse_args():
    parser = argparse.ArgumentParser(description="Worker AgeXtend")
    parser.add_argument("--input", required=True)
    parser.add_argument("--output", required=True)
    parser.add_argument("--smiles-column", default="smiles")
    parser.add_argument("--license", default="")
    parser.add_argument("--modules-dir", default="")
    parser.add_argument("--chunk-size", type=int, default=2000)
    parser.add_argument("--probs", action="store_true")
    parser.add_argument("--hc", action="store_true")
    parser.add_argument("--ts", action="store_true")
    parser.add_argument("--bdl", action="store_true")
    parser.add_argument("--mock", action="store_true")
    parser.add_argument("--report", default="")
    return parser.parse_args()


def import_predictor(modules_dir):
    """Importe AgeXtend.Predictor, en priorite depuis le paquet installe.

    Le paquet installe est requis pour la licence : license() lit
    AgeXtend/license.lic via importlib.resources. Un import depuis
    modules/agextend/src/codes fonctionne pour le code mais echouera sur la
    licence : on l'autorise seulement en repli, avec un avertissement.
    """
    try:
        from AgeXtend import Predictor  # type: ignore

        log("AgeXtend importe depuis le paquet installe.")
        return Predictor, True
    except Exception as first_error:  # noqa: BLE001
        log("Paquet AgeXtend indisponible (%s)." % first_error)

    if modules_dir:
        codes = os.path.join(modules_dir, "src", "codes")
        if os.path.isdir(codes):
            sys.path.insert(0, codes)
            try:
                import Predictor  # type: ignore

                log("AgeXtend importe depuis les sources : %s" % codes)
                log("ATTENTION : la licence necessite le paquet installe "
                    "(pip install -i https://test.pypi.org/simple/ AgeXtend).")
                return Predictor, False
            except Exception as second_error:  # noqa: BLE001
                log("Import depuis les sources impossible : %s" % second_error)

    raise SystemExit(
        "AgeXtend est introuvable. Installez-le dans l'environnement 'agextend' :\n"
        "  pip install -i https://test.pypi.org/simple/ AgeXtend\n"
        "puis activez la licence : Predictor.license('VOTRE_CLE')"
    )


def read_smiles(path, column):
    import csv

    csv.field_size_limit(2 ** 31 - 1)
    with open(path, "r") as handle:
        reader = csv.DictReader(handle)
        names = reader.fieldnames or []
        resolved = None
        for name in names:
            if name and name.strip().lower() == column.strip().lower():
                resolved = name
                break
        if resolved is None:
            for name in names:
                if name and "smiles" in name.lower():
                    resolved = name
                    break
        if resolved is None:
            raise SystemExit("Colonne SMILES absente de %s (colonnes : %s)" % (path, names))
        values = []
        for row in reader:
            value = (row.get(resolved) or "").strip()
            if value:
                values.append(value)
    # dedoublonnage en conservant l'ordre
    seen = set()
    unique = []
    for value in values:
        if value not in seen:
            seen.add(value)
            unique.append(value)
    return unique


def mock_frame(smiles):
    """Predictions factices, pour tester la chaine sans licence."""
    import hashlib

    import pandas as pd

    rows = []
    for value in smiles:
        digest = hashlib.sha256(value.encode("utf-8")).hexdigest()
        probability = (int(digest[:8], 16) % 10000) / 10000.0
        row = {
            "smiles": value,
            "Anti_Aging_Status": "Anti-Aging" if probability >= 0.5 else "Non Anti-Aging",
            "Anti_Aging_Prob": round(probability, 4),
        }
        hallmarks = ["AIC", "CS", "DNS", "EA", "GI", "LP", "MD", "SCE", "TA"]
        for index, hallmark in enumerate(hallmarks):
            local = (int(digest[index * 2:index * 2 + 4], 16) % 10000) / 10000.0
            row["%s_Prediction_Status" % hallmark] = "Yes" if local >= 0.5 else "No"
            row["%s_Prediction_Prob" % hallmark] = round(local, 4)
        rows.append(row)
    return pd.DataFrame(rows)


def flatten(output, smiles_order):
    """Fusionne les DataFrames renvoyes par AgeXtend en une seule table."""
    import pandas as pd

    merged = pd.DataFrame({"smiles": smiles_order})
    for key in sorted(output.keys()):
        frame = output[key]
        if frame is None:
            continue
        try:
            if not isinstance(frame, pd.DataFrame) or frame.empty:
                continue
        except Exception:  # noqa: BLE001
            continue
        frame = frame.copy()
        if "smiles" not in frame.columns:
            for candidate in ("Query_smiles", "query_smiles", "SMILES"):
                if candidate in frame.columns:
                    frame = frame.rename(columns={candidate: "smiles"})
                    break
        if "smiles" not in frame.columns:
            log("Bloc '%s' ignore : pas de colonne smiles." % key)
            continue
        # une seule ligne par smiles (BindingDB peut en renvoyer plusieurs)
        if frame["smiles"].duplicated().any():
            frame = (frame.astype(object)
                          .groupby("smiles", as_index=False)
                          .agg(lambda values: " | ".join(
                              sorted(set(str(v) for v in values if str(v) != "nan")))))
        rename = {}
        for name in frame.columns:
            if name == "smiles":
                continue
            rename[name] = name if name not in merged.columns else "%s_%s" % (key, name)
        frame = frame.rename(columns=rename)
        merged = merged.merge(frame, on="smiles", how="left")
    return merged


def main():
    args = parse_args()
    report = {"module": "agextend", "input": args.input, "output": args.output}

    smiles = read_smiles(args.input, args.smiles_column)
    if not smiles:
        raise SystemExit("Aucun SMILES dans %s" % args.input)
    log("%d SMILES a traiter." % len(smiles))
    report["molecules_in"] = len(smiles)

    import pandas as pd

    if args.mock:
        log("MODE SIMULATION : aucune prediction reelle.")
        merged = mock_frame(smiles)
        report["mock"] = True
    else:
        Predictor, installed = import_predictor(args.modules_dir)
        report["installed_package"] = installed

        if args.license:
            log("Activation de la licence.")
            try:
                Predictor.license(args.license)
            except Exception as error:  # noqa: BLE001
                log("Activation de licence impossible : %s" % error)
        status = "GO"
        try:
            status = Predictor.license()
        except Exception as error:  # noqa: BLE001
            log("Verification de licence impossible : %s" % error)
        if status == "STOP":
            raise SystemExit(
                "AgeXtend n'est pas licencie. Demandez une cle "
                "(https://forms.gle/y1sCpSGEAML8XWGGA) puis renseignez-la dans "
                "config/secrets.toml ou la variable AGEXTEND_LICENSE.\n"
                "En attendant, lancez la pipeline avec --mock."
            )

        chunk = args.chunk_size if args.chunk_size and args.chunk_size > 0 else len(smiles)
        frames = []
        for start in range(0, len(smiles), chunk):
            batch = smiles[start:start + chunk]
            log("Lot %d-%d / %d" % (start + 1, start + len(batch), len(smiles)))
            features = Predictor.featurize(batch)
            if isinstance(features, int):
                raise SystemExit("featurize() a echoue (licence ou entree invalide).")
            output = Predictor.predict(
                features, probs=args.probs, HC=args.hc, TS=args.ts, BDL=args.bdl
            )
            if isinstance(output, int):
                raise SystemExit("predict() a echoue (licence ou entree invalide).")
            frames.append(flatten(output, batch))
        merged = pd.concat(frames, ignore_index=True) if len(frames) > 1 else frames[0]

    output_dir = os.path.dirname(os.path.abspath(args.output))
    if output_dir and not os.path.isdir(output_dir):
        os.makedirs(output_dir)
    temporary = args.output + ".tmp"
    merged.to_csv(temporary, index=False)
    os.replace(temporary, args.output)
    log("Ecrit : %s (%d lignes, %d colonnes)" % (args.output, len(merged), len(merged.columns)))

    report["molecules_out"] = int(len(merged))
    report["columns"] = [str(c) for c in merged.columns]
    if args.report:
        with open(args.report, "w") as handle:
            json.dump(report, handle, indent=2)


if __name__ == "__main__":
    try:
        main()
    except SystemExit:
        raise
    except Exception:  # noqa: BLE001
        traceback.print_exc()
        sys.exit(1)
