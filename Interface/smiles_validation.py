"""Validate SMILES values and retain their source row information."""

from __future__ import annotations

import csv
import unicodedata
from dataclasses import dataclass
from pathlib import Path
from typing import List, Optional, Sequence


SMILES_COLUMNS = ("smiles", "canonical_smiles", "smile")
IDENTIFIER_COLUMNS = (
	"molecule",
	"molecule_id",
	"molecule_name",
	"mol_id",
	"compound",
	"compound_id",
	"compound_name",
	"drug",
	"id",
	"identifier",
	"id_molecule",
	"name",
	"nom",
	"nom_de_la_molecule",
	"nom_de_molecule",
	"nom_molecule",
)


@dataclass(frozen=True)
class SmilesIssue:
	line: int
	molecule: str
	smiles: str
	reason: str


def _column_index(header: Sequence[str], candidates: Sequence[str]) -> Optional[int]:
	normalized = [
		"_".join(
			unicodedata.normalize("NFKD", value)
			.encode("ascii", "ignore")
			.decode("ascii")
			.lower()
			.replace("-", " ")
			.split()
		)
		for value in header
	]
	for candidate in candidates:
		if candidate in normalized:
			return normalized.index(candidate)
	return None


def detect_delimiter(input_path: Path) -> str:
	"""Detect common CSV delimiters, with a suffix-based fallback."""
	if input_path.suffix.lower() == ".tsv":
		return "\t"
	with input_path.open("r", encoding="utf-8-sig", newline="") as source:
		sample = source.read(8192)
	if not sample:
		return ","
	try:
		return csv.Sniffer().sniff(sample, delimiters=",;\t").delimiter
	except csv.Error:
		return ","


def get_smiles_column(input_path: Path) -> str:
	"""Return the original SMILES header, ignoring case and surrounding spaces."""
	with input_path.open("r", encoding="utf-8-sig", newline="") as source:
		reader = csv.reader(source, delimiter=detect_delimiter(input_path))
		try:
			header = next(reader)
		except StopIteration:
			raise ValueError("Le fichier est vide.") from None
	index = _column_index(header, SMILES_COLUMNS)
	if index is None:
		raise ValueError(
			"Colonne SMILES introuvable. En-tetes lus : "
			+ ", ".join(repr(value) for value in header)
			+ ". Une colonne SMILES, smiles, canonical_smiles ou smile est requise."
		)
	return header[index]


def write_normalized_admet_input(input_path: Path, output_path: Path) -> None:
	"""Copy a delimited input into a temporary CSV with a canonical smiles header."""
	delimiter = detect_delimiter(input_path)
	with input_path.open("r", encoding="utf-8-sig", newline="") as source:
		reader = csv.reader(source, delimiter=delimiter)
		try:
			header = next(reader)
		except StopIteration:
			raise ValueError("Le fichier est vide.") from None
		smiles_index = _column_index(header, SMILES_COLUMNS)
		if smiles_index is None:
			raise ValueError(
				"Colonne SMILES introuvable. En-tetes lus : "
				+ ", ".join(repr(value) for value in header)
				+ ". Une colonne SMILES, smiles, canonical_smiles ou smile est requise."
			)
		normalized_header = list(header)
		normalized_header[smiles_index] = "smiles"
		with output_path.open("w", encoding="utf-8-sig", newline="") as destination:
			writer = csv.writer(destination)
			writer.writerow(normalized_header)
			writer.writerows(reader)


def _smiles_error(smiles: str) -> Optional[str]:
	if not smiles.strip():
		return "SMILES vide"

	from rdkit import Chem, rdBase

	block_logs = rdBase.BlockLogs()
	try:
		molecule = Chem.MolFromSmiles(smiles, sanitize=False)
		if molecule is None:
			return "Syntaxe SMILES invalide"
		Chem.SanitizeMol(molecule)
	except Chem.rdchem.MolSanitizeException as error:
		details = str(error).strip()
		details_lower = details.lower()
		if "valence" in details_lower:
			return "Valence chimique impossible"
		if "kekulize" in details_lower:
			return "Structure aromatique invalide"
		return "Structure chimique invalide"
	finally:
		del block_logs
	return None


def validate_delimited_file(input_path: Path) -> List[SmilesIssue]:
	"""Validate a CSV or TSV and report physical source line numbers."""
	delimiter = detect_delimiter(input_path)
	issues: List[SmilesIssue] = []
	with input_path.open("r", encoding="utf-8-sig", newline="") as source:
		reader = csv.reader(source, delimiter=delimiter)
		try:
			header = next(reader)
		except StopIteration:
			return issues

		smiles_index = _column_index(header, SMILES_COLUMNS)
		if smiles_index is None:
			raise ValueError(
				"Le fichier doit contenir une colonne smiles, "
				"canonical_smiles ou smile."
			)
		identifier_index = _column_index(header, IDENTIFIER_COLUMNS)
		previous_line = reader.line_num
		for row in reader:
			start_line = previous_line + 1
			previous_line = reader.line_num
			if not row:
				continue
			smiles = row[smiles_index].strip() if smiles_index < len(row) else ""
			reason = _smiles_error(smiles)
			if reason is None:
				continue
			molecule = (
				row[identifier_index].strip()
				if identifier_index is not None and identifier_index < len(row)
				else ""
			)
			issues.append(SmilesIssue(start_line, molecule, smiles, reason))
	return issues


def validate_text_file(input_path: Path) -> List[SmilesIssue]:
	"""Validate one SMILES per text-file line, preserving physical line numbers."""
	issues: List[SmilesIssue] = []
	with input_path.open("r", encoding="utf-8-sig") as source:
		for line_number, line in enumerate(source, start=1):
			smiles = line.strip()
			if not smiles or smiles.startswith("#"):
				continue
			reason = _smiles_error(smiles)
			if reason is not None:
				issues.append(SmilesIssue(line_number, "", smiles, reason))
	return issues


def validate_smiles_file(input_path: Path) -> List[SmilesIssue]:
	"""Validate supported CSV, TSV, TXT, and SMI input files."""
	suffix = input_path.suffix.lower()
	if suffix in (".csv", ".tsv"):
		return validate_delimited_file(input_path)
	if suffix in (".txt", ".smi"):
		return validate_text_file(input_path)
	return []


def write_issue_report(issues: Sequence[SmilesIssue], output_path: Path) -> None:
	output_path.parent.mkdir(parents=True, exist_ok=True)
	with output_path.open("w", encoding="utf-8-sig", newline="") as destination:
		writer = csv.writer(destination)
		writer.writerow(("Ligne_CSV", "Molecule", "SMILES", "Erreur"))
		for issue in issues:
			writer.writerow((issue.line, issue.molecule, issue.smiles, issue.reason))
