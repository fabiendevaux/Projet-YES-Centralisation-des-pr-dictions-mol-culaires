#!/usr/bin/env python3
"""Point d'entree unique du projet.

    python run.py doctor        # verifie l'installation
    python run.py all --mock    # teste toute la chaine sans licence
    python run.py gui           # interface graphique

Ce fichier ajoute src/ au sys.path : aucune installation (pip install -e) n'est
necessaire, et le script fonctionne depuis n'importe quel repertoire courant.
"""

from __future__ import annotations

import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent
SRC = ROOT / "src"
if str(SRC) not in sys.path:
    sys.path.insert(0, str(SRC))

if sys.version_info < (3, 11):
    sys.exit(
        "projet_yes a besoin de Python 3.11 ou plus recent pour l'orchestrateur "
        "(detecte : {sys.version.split()[0]}).\n"
        "Les modules AgeXtend (3.8) et ADMET-AI (3.11+) gardent leurs propres "
        "environnements : seul ce lanceur demande 3.11+."
    )

from pipeline.cli import main  # noqa: E402

if __name__ == "__main__":
    raise SystemExit(main())
