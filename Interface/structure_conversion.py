"""Convert molecular structure files into canonical SMILES with Open Babel.

Open Babel reads a structure file (MOL, SDF, MOL2, PDB, CIF, XYZ, InChI...),
writes canonical SMILES in a `.smi` file, and the `.smi` is then turned into a
CSV usable by AgeXtend and ADMET-AI. The chemistry is left to Open Babel: this
module only locates the executable, runs it, and reshapes its text output.
"""

from __future__ import annotations

import csv
import os
import shutil
import subprocess
from dataclasses import dataclass, field
from pathlib import Path
from typing import Callable, List, Optional, Sequence, Tuple


# Extensions proposees dans la boite de dialogue. Open Babel en accepte
# davantage : toute extension qu'il reconnait reste utilisable via "*.*".
STRUCTURE_EXTENSIONS = (
	".mol",
	".mdl",
	".sdf",
	".sd",
	".mol2",
	".pdb",
	".ent",
	".pdbqt",
	".cif",
	".mmcif",
	".xyz",
	".cml",
	".inchi",
	".smi",
	".can",
	".smiles",
	".hin",
	".gro",
	".pqr",
	".cdxml",
	".mrv",
	".fch",
	".fchk",
	".log",
	".out",
)
OPENBABEL_SEARCH_GLOB = "OpenBabel*/obabel.exe"
CANONICAL_SMILES_FORMAT = "can"


class OpenBabelNotFound(FileNotFoundError):
	"""Raised when no Open Babel executable can be located."""


@dataclass
class ConversionResult:
	"""Files and counters produced by one structure conversion."""

	source_path: Path
	smi_path: Optional[Path]
	csv_path: Path
	log_path: Path
	molecule_count: int
	duplicate_count: int = 0
	notices: List[str] = field(default_factory=list)


def find_openbabel(explicit: Optional[Path] = None) -> Path:
	"""Return the obabel executable, looking at the usual Windows locations."""
	candidates: List[Path] = []
	if explicit is not None:
		candidates.append(Path(explicit))
	from_environment = os.environ.get("OBABEL_EXE", "").strip()
	if from_environment:
		candidates.append(Path(from_environment))
	on_path = shutil.which("obabel")
	if on_path:
		candidates.append(Path(on_path))
	# Copie installee dans le dossier du projet par l'installateur Windows.
	candidates.append(Path(__file__).resolve().parent.parent / "OpenBabel" / "obabel.exe")
	for variable, default in (
		("ProgramFiles", r"C:\Program Files"),
		("ProgramFiles(x86)", r"C:\Program Files (x86)"),
		("ProgramW6432", r"C:\Program Files"),
	):
		base = Path(os.environ.get(variable, default))
		candidates.extend(sorted(base.glob(OPENBABEL_SEARCH_GLOB), reverse=True))

	for candidate in candidates:
		if candidate.is_file():
			return candidate
	raise OpenBabelNotFound(
		"Open Babel est introuvable. Installez-le depuis "
		"https://openbabel.org (version Windows 3.x), ou definissez la "
		"variable d'environnement OBABEL_EXE avec le chemin complet de "
		"obabel.exe."
	)


def openbabel_version(executable: Optional[Path] = None) -> str:
	"""Return the Open Babel version string, or an empty string if unknown."""
	try:
		process = subprocess.run(
			[str(find_openbabel(executable)), "-V"],
			check=False,
			capture_output=True,
			text=True,
			errors="replace",
		)
	except OpenBabelNotFound:
		return ""
	lines = (process.stdout or process.stderr or "").strip().splitlines()
	return lines[0].strip() if lines else ""


def convert_to_canonical_smi(
	input_path: Path,
	output_path: Path,
	executable: Optional[Path] = None,
	log_path: Optional[Path] = None,
	process_hook: Optional[Callable[[subprocess.Popen], None]] = None,
) -> int:
	"""Write canonical SMILES for a structure file and return the line count.

	`process_hook` receives the Open Babel process as soon as it starts, so a
	caller can interrupt a long conversion.
	"""
	program = find_openbabel(executable)
	if not input_path.is_file():
		raise FileNotFoundError(f"Fichier a convertir introuvable : {input_path}")
	output_path.parent.mkdir(parents=True, exist_ok=True)
	command = [
		str(program),
		str(input_path),
		f"-o{CANONICAL_SMILES_FORMAT}",
		"-O",
		str(output_path),
	]
	process = subprocess.Popen(
		command,
		stdout=subprocess.PIPE,
		stderr=subprocess.PIPE,
		text=True,
		errors="replace",
	)
	if process_hook is not None:
		process_hook(process)
	stdout, stderr = process.communicate()
	report = (stdout or "") + (stderr or "")
	if log_path is not None:
		log_path.parent.mkdir(parents=True, exist_ok=True)
		log_path.write_text(
			"Commande : " + " ".join(command) + "\n\n" + report,
			encoding="utf-8",
		)
	if process.returncode != 0:
		raise RuntimeError(
			f"Open Babel a echoue (code {process.returncode}) sur "
			f"{input_path.name}.\n" + "\n".join(report.splitlines()[-15:])
		)
	if not output_path.is_file():
		raise RuntimeError(
			f"Open Babel n'a pas produit le fichier {output_path.name}.\n"
			+ "\n".join(report.splitlines()[-15:])
		)
	records = read_smi_records(output_path)
	if not records:
		raise RuntimeError(
			f"Open Babel n'a extrait aucune molecule de {input_path.name}. "
			"Verifiez que le format du fichier est bien reconnu.\n"
			+ "\n".join(report.splitlines()[-15:])
		)
	return len(records)


def read_smi_records(smi_path: Path) -> List[Tuple[str, str]]:
	"""Read a SMI/CAN file as (smiles, title) pairs, ignoring blank lines."""
	records: List[Tuple[str, str]] = []
	with smi_path.open("r", encoding="utf-8-sig", errors="replace") as source:
		for line in source:
			text = line.strip()
			if not text or text.startswith("#"):
				continue
			if "\t" in text:
				smiles, _, title = text.partition("\t")
			else:
				parts = text.split(None, 1)
				smiles = parts[0]
				title = parts[1] if len(parts) > 1 else ""
			smiles = smiles.strip()
			if smiles:
				records.append((smiles, title.strip()))
	return records


def write_csv_from_smi(
	smi_path: Path,
	csv_path: Path,
	name_prefix: Optional[str] = None,
) -> Tuple[int, int]:
	"""Write a `smiles,molecule` CSV from a SMI file, dropping repeated SMILES.

	Returns the number of molecules written and the number of duplicates
	removed. Duplicates are dropped because the fusion step joins the two
	prediction files on the SMILES value, which must stay unique.
	"""
	records = read_smi_records(smi_path)
	prefix = name_prefix or smi_path.stem
	csv_path.parent.mkdir(parents=True, exist_ok=True)
	seen = set()
	duplicates = 0
	written = 0
	with csv_path.open("w", encoding="utf-8-sig", newline="") as destination:
		writer = csv.writer(destination)
		writer.writerow(("smiles", "molecule"))
		for index, (smiles, title) in enumerate(records, start=1):
			if smiles in seen:
				duplicates += 1
				continue
			seen.add(smiles)
			writer.writerow((smiles, title or f"{prefix}_{index}"))
			written += 1
	return written, duplicates


def convert_structure_to_csv(
	input_path: Path,
	output_dir: Path,
	executable: Optional[Path] = None,
	stem: Optional[str] = None,
	keep_smi: bool = False,
	process_hook: Optional[Callable[[subprocess.Popen], None]] = None,
) -> ConversionResult:
	"""Run the whole conversion: structure file to canonical SMI, then to CSV.

	The `.smi` is an intermediate step: it is deleted once the CSV is written,
	so the bases folder only holds CSV files. Pass keep_smi to inspect it.
	"""
	base = stem or input_path.stem
	output_dir.mkdir(parents=True, exist_ok=True)
	smi_path = output_dir / f"{base}_canonique.smi"
	csv_path = output_dir / f"{base}_canonique.csv"
	log_path = output_dir / f"{base}_openbabel.log"
	converted = convert_to_canonical_smi(
		input_path,
		smi_path,
		executable=executable,
		log_path=log_path,
		process_hook=process_hook,
	)
	written, duplicates = write_csv_from_smi(smi_path, csv_path, name_prefix=base)
	if keep_smi:
		retained_smi: Optional[Path] = smi_path
	else:
		smi_path.unlink(missing_ok=True)
		retained_smi = None
	notices: List[str] = []
	if duplicates:
		notices.append(
			f"{duplicates} SMILES canonique(s) en double retire(s) du CSV "
			f"({converted} molecule(s) lue(s), {written} conservee(s))."
		)
	if written == 1:
		notices.append(
			"Le fichier ne contient qu'une molecule. ADMET-AI peut ignorer une "
			"entree unique : ajoutez d'autres molecules si le CSV de sortie "
			"reste vide."
		)
	return ConversionResult(
		source_path=input_path,
		smi_path=retained_smi,
		csv_path=csv_path,
		log_path=log_path,
		molecule_count=written,
		duplicate_count=duplicates,
		notices=notices,
	)


def file_dialog_patterns(extensions: Sequence[str] = STRUCTURE_EXTENSIONS) -> str:
	"""Return the Tk filetypes pattern string for the supported extensions."""
	return " ".join(f"*{extension}" for extension in extensions)


_READABLE_EXTENSIONS_CACHE: dict = {}


def _parse_format_identifiers(listing: str) -> List[str]:
	"""Read the format ids of an `obabel -L formats read` listing."""
	identifiers = []
	for line in listing.splitlines():
		name = line.split("--", 1)[0].strip()
		if name and all(
			character.isalnum() or character in "_-+" for character in name
		):
			identifiers.append(name.lower())
	return identifiers


def readable_extensions(executable: Optional[Path] = None) -> Tuple[str, ...]:
	"""Return every extension the installed Open Babel can read as input.

	The list is asked to Open Babel itself, so it follows the version actually
	installed. If Open Babel cannot be reached, the built-in list of common
	structure extensions is returned instead.
	"""
	key = str(executable or "")
	cached = _READABLE_EXTENSIONS_CACHE.get(key)
	if cached is not None:
		return cached
	extensions = set(STRUCTURE_EXTENSIONS)
	try:
		process = subprocess.run(
			[str(find_openbabel(executable)), "-L", "formats", "read"],
			check=False,
			capture_output=True,
			text=True,
			errors="replace",
		)
	except OpenBabelNotFound:
		process = None
	if process is not None and process.returncode == 0:
		for name in _parse_format_identifiers(process.stdout or ""):
			extensions.add(f".{name}")
	result = tuple(sorted(extensions))
	_READABLE_EXTENSIONS_CACHE[key] = result
	return result
