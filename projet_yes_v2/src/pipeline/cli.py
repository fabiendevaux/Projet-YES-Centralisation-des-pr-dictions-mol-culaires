"""Ligne de commande : chaque etape de la pipeline est lancable seule.

    python run.py doctor                  diagnostic complet
    python run.py formats                 formats lus par l'Open Babel installe
    python run.py list                     bases disponibles
    python run.py obabel [fichiers...]     etape 1 : -> bdd/smi canonisé/*.smi
    python run.py csv    [fichiers...]     etape 2 : -> bdd/csv/*.csv
    python run.py agextend [csv...]        etape 3 : -> work/agextend/
    python run.py admet    [csv...]        etape 4 : -> work/admet/
    python run.py merge <csv> [...]        etape 5 : -> results/
    python run.py all [fichiers...]        toute la chaine
    python run.py gui                      interface graphique
    python run.py precharger               modeles Signaturizer -> cache local
    python run.py migrer <ancien projet>   reprise des donnees d'un ancien zip

Options utiles : --mock (sans licence ni modeles), --force (ignore le resume),
--verbose, --config <fichier>.
"""

from __future__ import annotations

import argparse
import sys
from pathlib import Path
from typing import List, Optional

from .config import Config, find_project_root, load_config
from .doctor import format_report, run_doctor
from .errors import PipelineError
from .logging_setup import setup_logging
from .pipeline import describe_steps, new_run_id, process_file, run
from .steps import ingest, merge as merge_step, predict, to_csv


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="projet_yes",
        description="Pipeline Open Babel -> AgeXtend -> ADMET-AI -> CSV fusionne.",
        formatter_class=argparse.RawDescriptionHelpFormatter,
        epilog="Etapes :\n" + "\n".join(f"  {k:10s} {v}" for k, v in describe_steps().items()),
    )
    # Options globales, acceptees avant ET apres la sous-commande :
    #   python run.py --mock all   et   python run.py all --mock
    common = argparse.ArgumentParser(add_help=False)
    common.add_argument("--root", default="", help="racine du projet (defaut : auto)")
    common.add_argument("--mock", action="store_true",
                        help="remplace les predicteurs par des modeles factices")
    common.add_argument("--force", action="store_true", help="recalcule meme si a jour")
    common.add_argument("--verbose", "-v", action="store_true")
    for action in common._actions:
        parser._add_action(action)

    subparsers = parser.add_subparsers(dest="command", required=True)

    for name, help_text in (
        ("doctor", "verifie l'installation et les environnements"),
        ("formats", "liste les formats lus par Open Babel"),
        ("list", "liste les bases disponibles"),
        ("gui", "lance l'interface graphique"),
        ("precharger", "telecharge les modeles Signaturizer dans le cache local"),
    ):
        subparsers.add_parser(name, help=help_text, parents=[common])

    migrer_parser = subparsers.add_parser(
        "migrer", help="reprend les donnees d'un ancien projet_yes", parents=[common])
    migrer_parser.add_argument("ancien", type=Path, help="dossier de l'ancien projet")

    for name, help_text in (
        ("obabel", "etape 1 : conversion en SMILES canonique"),
        ("csv", "etape 2 : normalisation CSV"),
        ("agextend", "etape 3 : predictions AgeXtend"),
        ("admet", "etape 4 : predictions ADMET-AI"),
        ("all", "toute la chaine"),
    ):
        sub = subparsers.add_parser(name, help=help_text, parents=[common])
        sub.add_argument("files", nargs="*", help="fichiers a traiter (defaut : tous)")

    merge_parser = subparsers.add_parser("merge", help="etape 5 : fusion dans results/",
                                         parents=[common])
    merge_parser.add_argument("files", nargs="*", help="CSV de base (defaut : tous bdd/csv)")

    return parser


def _resolve_files(config: Config, names: List[str], default_dir: Path) -> List[Path]:
    """Accepte un chemin complet, un nom de fichier ou rien (= tout le dossier)."""
    if not names:
        return []
    resolved: List[Path] = []
    for name in names:
        candidate = Path(name)
        for option in (candidate, config.root / candidate, default_dir / candidate,
                       config.input_dir / candidate, config.csv_dir / candidate,
                       config.smi_dir / candidate):
            if option.is_file():
                resolved.append(option.resolve())
                break
        else:
            raise PipelineError(f"Fichier introuvable : {name}",
                                f"Cherche dans {default_dir}, {config.input_dir} et {config.csv_dir}.")
    return resolved


def main(argv: Optional[List[str]] = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)

    root = Path(args.root).resolve() if args.root else find_project_root()
    overrides = {"run": {}}
    if args.mock:
        overrides["run"]["mock"] = True
    if args.force:
        overrides["run"]["resume"] = False
    config = load_config(root=root, overrides=overrides)
    config.ensure_dirs()
    run_id = new_run_id()
    setup_logging(config.log_dir, run_id, verbose=args.verbose)

    try:
        return _dispatch(args, config, run_id)
    except PipelineError as error:
        print(f"\nERREUR : {error}", file=sys.stderr)
        print("\nAstuce : lancez `python run.py doctor` pour un diagnostic complet.",
              file=sys.stderr)
        return 2
    except KeyboardInterrupt:
        print("\nInterrompu.", file=sys.stderr)
        return 130


def _dispatch(args: argparse.Namespace, config: Config, run_id: str) -> int:
    command = args.command

    if command == "doctor":
        print(format_report(run_doctor(config), config))
        return 0

    if command == "formats":
        formats = sorted(ingest.readable_formats(config))
        print(f"{len(formats)} formats lus par Open Babel :")
        for index in range(0, len(formats), 10):
            print("  " + "  ".join(formats[index:index + 10]))
        return 0

    if command == "list":
        inputs = ingest.list_inputs(config)
        print(f"Bases dans {config.input_dir} :")
        for path in inputs:
            print(f"  {path.relative_to(config.input_dir)}")
        smi = sorted(config.smi_dir.glob("*.smi"))
        csvs = sorted(config.csv_dir.glob("*.csv"))
        print(f"\n.smi generes ({len(smi)}) : " + ", ".join(p.name for p in smi[:10]))
        print(f"CSV normalises ({len(csvs)}) : " + ", ".join(p.name for p in csvs[:10]))
        results = sorted(config.result_dir.glob("*.csv"))
        print(f"Resultats fusionnes ({len(results)}) : " + ", ".join(p.name for p in results[:10]))
        return 0

    if command == "gui":
        from .gui import launch

        launch(config)
        return 0

    if command == "precharger":
        from .precharge import precharger

        return precharger(config)

    if command == "migrer":
        from .migrate import migrer

        return migrer(args.ancien, config.root)

    if command == "obabel":
        sources = _resolve_files(config, args.files, config.input_dir) or ingest.list_inputs(config)
        results = ingest.ingest(config, sources, force=args.force)
        for result in results:
            state = result.message or ("ignore" if result.skipped else "ok")
            print(f"  {result.source.name:40s} -> {result.smi_path.name:30s} "
                  f"{result.molecules:>7d} molecules  [{state}]")
        return 0 if any(r.molecules for r in results) else 1

    if command == "csv":
        sources = _resolve_files(config, args.files, config.smi_dir)
        if not sources:
            sources = sorted(config.smi_dir.glob("*.smi")) or ingest.list_inputs(config)
        code = 0
        for source in sources:
            try:
                result = to_csv.build_csv(config, source, force=args.force)
                print(f"  {source.name:40s} -> {result.csv_path.name:30s} "
                      f"{result.molecules:>7d} molecules ({result.dropped} ecartees)")
            except PipelineError as error:
                print(f"  {source.name:40s} -> ECHEC : {error.message}", file=sys.stderr)
                code = 1
        return code

    if command in ("agextend", "admet"):
        sources = _resolve_files(config, args.files, config.csv_dir)
        if not sources:
            sources = sorted(config.csv_dir.glob("*.csv"))
        if not sources:
            raise PipelineError(
                f"Aucun CSV dans {config.csv_dir}.",
                "Lancez d'abord `python run.py obabel` puis `python run.py csv`.",
            )
        runner = predict.run_agextend if command == "agextend" else predict.run_admet
        code = 0
        for source in sources:
            try:
                result = runner(config, source, force=args.force,
                                mock=args.mock or config.mock,
                                reporter=lambda line: print(line, flush=True))
                print(f"  {source.name:40s} -> {result.csv_path}"
                      f"{' [simulation]' if result.mock else ''}")
            except PipelineError as error:
                print(f"  {source.name:40s} -> ECHEC : {error}", file=sys.stderr)
                code = 1
        return code

    if command == "merge":
        sources = _resolve_files(config, args.files, config.csv_dir)
        if not sources:
            sources = sorted(config.csv_dir.glob("*.csv"))
        code = 0
        for source in sources:
            agextend_csv = config.work_dir / "agextend" / f"{source.stem}_agextend.csv"
            admet_csv = config.work_dir / "admet" / f"{source.stem}_admet.csv"
            try:
                result = merge_step.merge(
                    config, base_csv=source,
                    agextend_csv=agextend_csv if agextend_csv.is_file() else None,
                    admet_csv=admet_csv if admet_csv.is_file() else None,
                    run_id=run_id,
                )
                print(f"  {source.name:40s} -> {result.output.name} "
                      f"({result.rows} molecules, {result.columns} colonnes)")
            except PipelineError as error:
                print(f"  {source.name:40s} -> ECHEC : {error.message}", file=sys.stderr)
                code = 1
        return code

    if command == "all":
        sources = _resolve_files(config, args.files, config.input_dir) or None
        # pas de reporter ici : la journalisation ecrit deja la progression
        # sur la console, un reporter ferait doublon.
        outcome = run(config, sources=sources, force=args.force,
                      mock=args.mock or config.mock, run_id=run_id)
        for path in outcome.merged_files:
            print(f"  -> {path}")
        return 0 if all(f.ok for f in outcome.files) else 1

    parser = build_parser()
    parser.print_help()
    return 1
