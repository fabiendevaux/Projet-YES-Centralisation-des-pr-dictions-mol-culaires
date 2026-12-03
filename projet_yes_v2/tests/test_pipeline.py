"""Tests de la pipeline, executables sans Open Babel ni licence.

    python -m pytest tests -q          (ou : python tests/test_pipeline.py)

Les tests utilisent le mode simulation : ils verifient le cablage des etapes,
la normalisation des CSV, la fusion et le filtrage geroprotecteur, pas la
qualite des predictions.
"""

from __future__ import annotations

import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

from pipeline.config import load_config  # noqa: E402
from pipeline.pipeline import process_file, run  # noqa: E402
from pipeline.steps import merge as merge_step, to_csv  # noqa: E402
from pipeline.steps.merge import _is_geroprotective  # noqa: E402
from pipeline.tabular import detect_smiles_column, read_csv, write_csv  # noqa: E402


def make_config(tmp_path: Path):
    """Config isolee dans un dossier temporaire, en mode simulation."""
    (tmp_path / "config").mkdir()
    (tmp_path / "src").mkdir()
    config = load_config(
        root=tmp_path,
        overrides={
            "run": {"mock": True, "resume": False},
            "environments": {"core": {"kind": "system", "python": ""}},
        },
    )
    config.ensure_dirs()
    return config


# --------------------------------------------------------------------- unit --
def test_detect_smiles_column_insensible_a_la_casse():
    assert detect_smiles_column(["ID", "SMILES"], ["smiles"]) == "SMILES"
    assert detect_smiles_column(["id", "canonical_smiles"], ["smiles", "canonical_smiles"]) == "canonical_smiles"
    assert detect_smiles_column(["id", "nom"], ["smiles"]) is None


def test_filtre_geroprotecteur():
    assert _is_geroprotective("Anti_Aging_Status")
    assert _is_geroprotective("SCE_Prediction_Prob")
    # toxicite et cibles ne sont pas des facteurs geroprotecteurs
    assert not _is_geroprotective("CYP2D6_Prediction_Status")
    assert not _is_geroprotective("BindingDB_Target")
    assert not _is_geroprotective("Lipinski_pass")


def test_csv_atomique(tmp_path: Path):
    target = tmp_path / "out.csv"
    write_csv(target, ["a", "b"], [{"a": "1", "b": "2"}])
    columns, rows = read_csv(target)
    assert columns == ["a", "b"]
    assert rows == [{"a": "1", "b": "2"}]
    assert not list(tmp_path.glob("*.tmp"))


# ---------------------------------------------------------------- etape CSV --
def test_normalisation_csv_ajoute_a_la_main(tmp_path: Path):
    config = make_config(tmp_path)
    source = config.csv_dir / "manuel.csv"
    source.write_text(
        "Nom,SMILES\naspirine,CC(=O)Oc1ccccc1C(=O)O\ncafeine,CN1C=NC2=C1C(=O)N(C)C(=O)N2C\n"
        "doublon,CC(=O)Oc1ccccc1C(=O)O\nvide,\n",
        encoding="utf-8",
    )
    result = to_csv.build_csv(config, source, force=True)
    columns, rows = read_csv(result.csv_path)
    assert columns[:2] == ["mol_id", "smiles"]
    assert len(rows) == 2          # doublon et ligne vide ecartes
    assert result.dropped == 2
    assert rows[0]["Nom"] == "aspirine"   # metadonnees conservees


def test_smi_vers_csv(tmp_path: Path):
    config = make_config(tmp_path)
    source = config.smi_dir / "lot.smi"
    source.write_text("CCO\tethanol\nc1ccccc1\tbenzene\n", encoding="utf-8")
    result = to_csv.build_csv(config, source, force=True)
    _, rows = read_csv(result.csv_path)
    assert [row["smiles"] for row in rows] == ["CCO", "c1ccccc1"]
    assert rows[0]["name"] == "ethanol"


# ------------------------------------------------------------------- fusion --
def test_fusion_prefixe_et_cle_smiles(tmp_path: Path):
    config = make_config(tmp_path)
    base = config.csv_dir / "base.csv"
    write_csv(base, ["mol_id", "smiles"], [
        {"mol_id": "m1", "smiles": "CCO"},
        {"mol_id": "m2", "smiles": "c1ccccc1"},
    ])
    agextend = config.work_dir / "agextend" / "base_agextend.csv"
    write_csv(agextend, ["smiles", "Anti_Aging_Status", "CYP1A2_Prediction_Status"], [
        {"smiles": "CCO", "Anti_Aging_Status": "Anti-Aging", "CYP1A2_Prediction_Status": "Yes"},
    ])
    admet = config.work_dir / "admet" / "base_admet.csv"
    write_csv(admet, ["smiles", "logP"], [
        {"smiles": "CCO", "logP": "-0.2"},
        {"smiles": "c1ccccc1", "logP": "2.1"},
    ])

    result = merge_step.merge(config, base_csv=base, agextend_csv=agextend, admet_csv=admet)
    columns, rows = read_csv(result.output)
    # filtrage geroprotecteur : la colonne CYP est ecartee
    assert "agex_Anti_Aging_Status" in columns
    assert "agex_CYP1A2_Prediction_Status" not in columns
    assert "admet_logP" in columns
    assert len(rows) == 2
    assert rows[0]["agex_Anti_Aging_Status"] == "Anti-Aging"
    assert rows[1]["agex_Anti_Aging_Status"] == ""   # absent cote AgeXtend
    assert result.output.parent == config.result_dir
    assert result.manifest is not None and result.manifest.is_file()


def test_results_ne_contient_que_des_fusions(tmp_path: Path):
    config = make_config(tmp_path)
    source = config.csv_dir / "petit.csv"
    source.write_text("smiles\nCCO\nc1ccccc1\n", encoding="utf-8")
    outcome = process_file(config, source, run_id="test", steps=["csv", "agextend", "admet", "merge"])
    assert outcome.merged is not None
    produced = sorted(p.name for p in config.result_dir.glob("*"))
    assert all("_merged" in name for name in produced), produced
    # les sorties brutes des modules restent dans work/
    assert (config.work_dir / "agextend" / "petit_agextend.csv").is_file()
    assert (config.work_dir / "admet" / "petit_admet.csv").is_file()


def test_chaine_complete_en_simulation(tmp_path: Path):
    config = make_config(tmp_path)
    (config.csv_dir / "a.csv").write_text("smiles\nCCO\n", encoding="utf-8")
    (config.csv_dir / "b.csv").write_text("smiles\nCCN\n", encoding="utf-8")
    outcome = run(config, steps=["csv", "agextend", "admet", "merge"], run_id="run1")
    assert len(outcome.files) == 2
    assert all(f.ok for f in outcome.files), outcome.summary()
    assert len(outcome.merged_files) == 2


# ------------------------------------------------------------------ fallback --
def test_entree_sans_colonne_smiles_message_clair(tmp_path: Path):
    config = make_config(tmp_path)
    source = config.csv_dir / "sansmiles.csv"
    source.write_text("nom,masse\naspirine,180\n", encoding="utf-8")
    try:
        to_csv.build_csv(config, source, force=True)
    except Exception as error:
        assert "colonne SMILES" in str(error)
    else:
        raise AssertionError("une erreur explicite etait attendue")


if __name__ == "__main__":
    import tempfile
    import traceback

    tests = [value for name, value in sorted(globals().items()) if name.startswith("test_")]
    failed = 0
    for test in tests:
        name = test.__name__
        try:
            if "tmp_path" in test.__code__.co_varnames[: test.__code__.co_argcount]:
                with tempfile.TemporaryDirectory() as directory:
                    test(Path(directory))
            else:
                test()
            print(f"  OK   {name}")
        except Exception:
            failed += 1
            print(f"  FAIL {name}")
            traceback.print_exc()
    print(f"\n{len(tests) - failed}/{len(tests)} tests reussis.")
    raise SystemExit(1 if failed else 0)
