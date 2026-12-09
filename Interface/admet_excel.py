"""Create a styled Excel view of ADMET-AI CSV predictions."""

from __future__ import annotations

import csv
import math
from pathlib import Path

from openpyxl import Workbook
from openpyxl.styles import Alignment, Font, PatternFill


GREEN_FILL = PatternFill(fill_type="solid", fgColor="FFD9EAD3")
RED_FILL = PatternFill(fill_type="solid", fgColor="FFF4CCCC")
HEADER_FILL = PatternFill(fill_type="solid", fgColor="FF1F4E78")
NORMALIZED_LIMIT = 0.5
LD50_LIMIT = 2.3

ADMET_GROUPS = {
	"A - Absorption": (
		"Bioavailability_Ma",
		"HIA_Hou",
		"PAMPA_NCATS",
		"Pgp_Broccatelli",
		"Caco2_Wang",
		"Solubility_AqSolDB",
		"Lipophilicity_AstraZeneca",
		"HydrationFreeEnergy_FreeSolv",
	),
	"D - Distribution": (
		"BBB_Martins",
		"PPBR_AZ",
		"VDss_Lombardo",
	),
	"M - Metabolism": (
		"CYP1A2_Veith",
		"CYP2C19_Veith",
		"CYP2C9_Veith",
		"CYP2D6_Veith",
		"CYP3A4_Veith",
		"CYP2C9_Substrate_CarbonMangels",
		"CYP2D6_Substrate_CarbonMangels",
		"CYP3A4_Substrate_CarbonMangels",
	),
	"E - Excretion": (
		"Clearance_Hepatocyte_AZ",
		"Clearance_Microsome_AZ",
		"Half_Life_Obach",
	),
	"T - Toxicity": (
		"AMES",
		"Carcinogens_Lagunin",
		"ClinTox",
		"DILI",
		"LD50_Zhu",
		"Skin_Reaction",
		"hERG",
		"NR-AR-LBD",
		"NR-AR",
		"NR-AhR",
		"NR-Aromatase",
		"NR-ER-LBD",
		"NR-ER",
		"NR-PPAR-gamma",
		"SR-ARE",
		"SR-ATAD5",
		"SR-HSE",
		"SR-MMP",
		"SR-p53",
	),
}
PHYSICOCHEMICAL_COLUMNS = (
	"molecular_weight",
	"logP",
	"hydrogen_bond_acceptors",
	"hydrogen_bond_donors",
	"Lipinski",
	"QED",
	"stereo_centers",
	"tpsa",
)
STRUCTURAL_ALERT_COLUMNS = ("PAINS_alert", "BRENK_alert", "NIH_alert")
EXPECTED_RESULT_COLUMNS = tuple(
	column
	for columns in ADMET_GROUPS.values()
	for column in columns
) + PHYSICOCHEMICAL_COLUMNS + STRUCTURAL_ALERT_COLUMNS


def normalized_probability_columns(metadata_path: Path) -> set[str]:
	columns = set()
	with metadata_path.open(encoding="utf-8", newline="") as metadata_file:
		for row in csv.DictReader(metadata_file):
			try:
				minimum = float(row["minimum"])
				maximum = float(row["maximum"])
			except (KeyError, ValueError):
				continue
			if minimum == 0.0 and maximum == 1.0:
				columns.add(row["id"])
	return columns


def read_metadata_units(metadata_path: Path) -> dict[str, str]:
	with metadata_path.open(encoding="utf-8", newline="") as metadata_file:
		return {
			row["id"]: row.get("units", "").strip()
			for row in csv.DictReader(metadata_file)
			if row.get("id")
		}


def is_identifier_column(header: str) -> bool:
	name = header.strip().casefold()
	tokens = name.replace("-", "_").split("_")
	return (
		"smiles" in name
		or "identifier" in tokens
		or "name" in tokens
		or "molecule" in tokens
		or "compound" in tokens
		or name == "id"
		or name.endswith("_id")
		or name == "cid"
	)


def ordered_result_columns(
	headers: list[str],
	metadata_units: dict[str, str],
	include_percentiles: bool,
) -> tuple[list[str], list[str]]:
	present = set(headers)
	smiles_columns = [
		header for header in headers if "smiles" in header.casefold()
	]
	identifier_columns = [
		header
		for header in headers
		if is_identifier_column(header) and header not in smiles_columns
	]
	ordered = smiles_columns + identifier_columns
	classified = set(ordered)
	missing = []

	for group_columns in ADMET_GROUPS.values():
		for column in group_columns:
			if column in present:
				ordered.append(column)
				classified.add(column)
			else:
				missing.append(column)

	for columns in (PHYSICOCHEMICAL_COLUMNS, STRUCTURAL_ALERT_COLUMNS):
		for column in columns:
			if column in present:
				ordered.append(column)
				classified.add(column)
			else:
				missing.append(column)

	percentile_columns = [
		header for header in headers
		if "percentile" in header.casefold()
	]
	if include_percentiles:
		ordered.extend(
			header for header in percentile_columns
			if header not in classified
		)
		classified.update(percentile_columns)
	else:
		classified.update(percentile_columns)

	review_columns = [
		header
		for header in headers
		if header not in classified
		and (
			"%" in header
			or "%" in metadata_units.get(header, "")
		)
	]
	ordered.extend(review_columns)
	classified.update(review_columns)

	unclassified_columns = [
		header for header in headers if header not in classified
	]
	ordered.extend(unclassified_columns)

	notices = []
	if missing:
		notices.append(
			"Colonnes ADMET attendues absentes : " + ", ".join(missing)
		)
	if review_columns:
		notices.append(
			"Colonnes avec unite pourcentage a verifier : "
			+ ", ".join(review_columns)
		)
	if unclassified_columns:
		notices.append(
			"Colonnes non classees ajoutees a la fin : "
			+ ", ".join(unclassified_columns)
		)
	return ordered, notices


def _text_column(header: str) -> bool:
	name = header.strip().lower()
	return (
		"smiles" in name
		or "name" in name
		or "molecule" in name
		or "identifier" in name
		or "status" in name
		or name == "id"
		or name.endswith("_id")
		or name == "cid"
	)


def excel_value(value: str, header: str):
	if value == "" or _text_column(header):
		return value or None
	try:
		number = float(value)
	except ValueError:
		return value
	return number if math.isfinite(number) else value


def cell_fill(header: str, value, normalized_columns: set[str]):
	if not isinstance(value, (int, float)):
		return None
	name = header.strip().lower()
	if "percentile" in name:
		return None
	if "ld50" in name:
		# Un seul seuil, sans zone neutre : vert au-dessus de LD50_LIMIT,
		# rouge en dessous.
		return GREEN_FILL if value >= LD50_LIMIT else RED_FILL
	if header in normalized_columns and 0.0 <= value <= 1.0:
		return GREEN_FILL if value < NORMALIZED_LIMIT else RED_FILL
	return None


RAW_SHEET_TITLE = "Resultats bruts"


def append_raw_sheet(
	workbook: Workbook,
	csv_path: Path,
	title: str = RAW_SHEET_TITLE,
) -> None:
	"""Add a sheet holding the CSV exactly as produced: every column, no colour.

	The ordered sheet hides nothing but reorders and leaves out the percentile
	columns, so this sheet keeps the untouched source available in the same
	file.
	"""
	worksheet = workbook.create_sheet(title=title)
	with csv_path.open(encoding="utf-8-sig", newline="") as csv_file:
		reader = csv.reader(csv_file)
		try:
			headers = next(reader)
		except StopIteration:
			return
		worksheet.append(headers)
		for cell in worksheet[1]:
			cell.fill = HEADER_FILL
			cell.font = Font(color="FFFFFFFF", bold=True)
			cell.alignment = Alignment(horizontal="center", vertical="center")
		for row in reader:
			worksheet.append([
				excel_value(value, headers[index] if index < len(headers) else "")
				for index, value in enumerate(row)
			])
	widths = [min(max(len(header) + 2, 10), 28) for header in headers]
	for index, width in enumerate(widths, start=1):
		letter = worksheet.cell(row=1, column=index).column_letter
		worksheet.column_dimensions[letter].width = width
	worksheet.freeze_panes = "A2"


def create_colored_workbook(
	csv_path: Path,
	workbook_path: Path,
	metadata_path: Path,
	include_percentiles: bool = True,
	include_raw_sheet: bool = True,
) -> list[str]:
	"""Write an ordered Excel view and return notices about unmatched columns."""
	normalized_columns = normalized_probability_columns(metadata_path)
	metadata_units = read_metadata_units(metadata_path)
	workbook = Workbook()
	worksheet = workbook.active
	worksheet.title = "ADMET-AI"
	column_widths: list[int] = []

	with csv_path.open(encoding="utf-8-sig", newline="") as csv_file:
		rows = csv.DictReader(csv_file)
		if not rows.fieldnames:
			raise ValueError(f"Le fichier ADMET-AI est vide ou sans en-tetes : {csv_path}")

		headers = rows.fieldnames
		if any(not header for header in headers) or len(set(headers)) != len(headers):
			raise ValueError(f"Les en-tetes du fichier ADMET-AI sont invalides : {csv_path}")
		output_headers, notices = ordered_result_columns(
			headers,
			metadata_units,
			include_percentiles,
		)
		worksheet.append(output_headers)
		for cell in worksheet[1]:
			cell.fill = HEADER_FILL
			cell.font = Font(color="FFFFFFFF", bold=True)
			cell.alignment = Alignment(horizontal="center", vertical="center")
		column_widths = [
			min(max(len(header) + 2, 12), 40) for header in output_headers
		]

		for row_number, row in enumerate(rows, start=2):
			if None in row or any(value is None for value in row.values()):
				raise ValueError(
					f"La ligne {row_number} du fichier ADMET-AI n'a pas le meme "
					f"nombre de cellules que l'en-tete : {csv_path}"
				)
			values = [
				excel_value(row.get(header, ""), header)
				for header in output_headers
			]
			worksheet.append(values)
			for index, (header, value) in enumerate(
				zip(output_headers, values),
				start=1,
			):
				fill = cell_fill(header, value, normalized_columns)
				if fill is not None:
					cell = worksheet.cell(row=worksheet.max_row, column=index)
					cell.fill = fill
					cell.font = Font(color="FF000000")
				if value is not None:
					width = min(len(str(value)) + 2, 55 if "smiles" in header.lower() else 40)
					column_widths[index - 1] = max(column_widths[index - 1], width)

	for index, width in enumerate(column_widths, start=1):
		worksheet.column_dimensions[worksheet.cell(row=1, column=index).column_letter].width = width
	worksheet.freeze_panes = "A2"
	worksheet.auto_filter.ref = worksheet.dimensions
	if include_raw_sheet:
		append_raw_sheet(workbook, csv_path)
	workbook.save(workbook_path)
	return notices
