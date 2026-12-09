"""Merge AgeXtend and ADMET-AI results, rank and colour them by geroprotection.

The two prediction files are joined on their SMILES value, the AgeXtend
anti-aging probability is turned into a class using the thresholds below, and
the molecules are sorted from the most to the least promising. A CSV keeps the
values readable by scripts; an Excel workbook adds the colours, reusing the
ADMET-AI thresholds so both views stay consistent.
"""

from __future__ import annotations

import csv
from pathlib import Path
from typing import Dict, List, Optional, Sequence, Tuple

from openpyxl import Workbook
from openpyxl.styles import Alignment, Border, Font, PatternFill, Side
from openpyxl.utils import get_column_letter

from admet_excel import (
	ADMET_GROUPS,
	HEADER_FILL,
	PHYSICOCHEMICAL_COLUMNS,
	STRUCTURAL_ALERT_COLUMNS,
	append_raw_sheet,
	cell_fill,
	excel_value,
	is_identifier_column,
	normalized_probability_columns,
	ordered_result_columns,
	read_metadata_units,
)

# Seuils de classement de la probabilite anti-aging AgeXtend (classe 1).
# Chaque entree est (seuil minimal inclus, libelle, couleur de remplissage).
GEROPROTECTION_THRESHOLDS: Tuple[Tuple[float, str, str], ...] = (
	(0.90, "1 - Geroprotection tres probable", "FFB6D7A8"),
	(0.75, "2 - Geroprotection probable", "FFD9EAD3"),
	(0.50, "3 - Geroprotection possible", "FFFFF2CC"),
	(0.25, "4 - Geroprotection peu probable", "FFFCE5CD"),
	(0.00, "5 - Geroprotection improbable", "FFF4CCCC"),
)
UNRATED_LABEL = "6 - Non evaluee"
UNRATED_COLOR = "FFE4E7EB"

RANK_COLUMN = "Rang_Geroprotection"
CLASS_COLUMN = "Classe_Geroprotection"
PROBABILITY_COLUMN = "Anti_Aging_Prob"
STATUS_COLUMN = "Anti_Aging_Status"
ADMET_STATUS_COLUMN = "Statut_ADMET"
SMILES_COLUMN = "smiles"
FUSION_SHEET_TITLE = "Fusion geroprotection"
GEROPROTECTION_SHEET_TITLE = "Geroprotection classee"

# Bandeau place au-dessus des en-tetes : un libelle par famille de colonnes.
INFORMATION_BAND = "Informations"
GEROPROTECTION_BAND = "Geroprotection (AgeXtend)"
HALLMARK_BAND = "Hallmarks du vieillissement (AgeXtend)"
# Prefixe des colonnes ecrites par le pont pour les neuf hallmarks.
HALLMARK_PREFIX = "hallmark_"
PHYSICOCHEMICAL_BAND = "Physicochimie (ADMET-AI)"
ALERT_BAND = "Alertes structurales (ADMET-AI)"
OTHER_BAND = "Autres colonnes"
ADMET_BAND_LABELS = {
	"A - Absorption": "Absorption (ADMET-AI)",
	"D - Distribution": "Distribution (ADMET-AI)",
	"M - Metabolism": "Metabolisme (ADMET-AI)",
	"E - Excretion": "Excretion (ADMET-AI)",
	"T - Toxicity": "Toxicite (ADMET-AI)",
}
BAND_COLORS = {
	INFORMATION_BAND: "FF1F4E78",
	GEROPROTECTION_BAND: "FF2E7D5B",
	HALLMARK_BAND: "FF1E6E4E",
	"Absorption (ADMET-AI)": "FF4472C4",
	"Distribution (ADMET-AI)": "FF7030A0",
	"Metabolisme (ADMET-AI)": "FFBF8F00",
	"Excretion (ADMET-AI)": "FF2F8F9D",
	"Toxicite (ADMET-AI)": "FFC00000",
	PHYSICOCHEMICAL_BAND: "FF595959",
	ALERT_BAND: "FF806000",
	OTHER_BAND: "FF7F7F7F",
}
THIN_BORDER = Side(style="thin", color="FFFFFFFF")


def _admet_band_by_column() -> Dict[str, str]:
	"""Map every known ADMET-AI column to the band it belongs to."""
	mapping: Dict[str, str] = {}
	for group, columns in ADMET_GROUPS.items():
		label = ADMET_BAND_LABELS.get(group, group)
		for column in columns:
			mapping[column.casefold()] = label
	for column in PHYSICOCHEMICAL_COLUMNS:
		mapping[column.casefold()] = PHYSICOCHEMICAL_BAND
	for column in STRUCTURAL_ALERT_COLUMNS:
		mapping[column.casefold()] = ALERT_BAND
	return mapping


def column_bands(
	headers: Sequence[str],
	geroprotection_headers: Sequence[str] = (),
) -> List[str]:
	"""Return the band label of each header, in the same order."""
	admet_bands = _admet_band_by_column()
	gero_columns = {
		name.casefold()
		for name in (
			*geroprotection_headers,
			PROBABILITY_COLUMN,
			STATUS_COLUMN,
		)
	}
	information_columns = {
		RANK_COLUMN.casefold(),
		CLASS_COLUMN.casefold(),
		SMILES_COLUMN.casefold(),
		ADMET_STATUS_COLUMN.casefold(),
	}
	bands = []
	for header in headers:
		key = header.casefold()
		if key in information_columns or is_identifier_column(header):
			bands.append(INFORMATION_BAND)
		elif key.startswith(HALLMARK_PREFIX):
			bands.append(HALLMARK_BAND)
		elif key in admet_bands:
			bands.append(admet_bands[key])
		elif key in gero_columns:
			bands.append(GEROPROTECTION_BAND)
		else:
			bands.append(OTHER_BAND)
	return bands


def classify_probability(value: Optional[float]) -> Tuple[str, str]:
	"""Return the (label, fill colour) for an anti-aging probability."""
	if value is None:
		return UNRATED_LABEL, UNRATED_COLOR
	for minimum, label, color in GEROPROTECTION_THRESHOLDS:
		if value >= minimum:
			return label, color
	return UNRATED_LABEL, UNRATED_COLOR


def _probability(raw: str) -> Optional[float]:
	text = (raw or "").strip()
	if not text:
		return None
	try:
		value = float(text.replace(",", "."))
	except ValueError:
		return None
	return value if 0.0 <= value <= 1.0 else None


def _read_rows(path: Path) -> Tuple[List[str], List[Dict[str, str]]]:
	with path.open(encoding="utf-8-sig", newline="") as source:
		reader = csv.DictReader(source)
		if not reader.fieldnames:
			raise ValueError(f"Fichier vide ou sans en-tetes : {path}")
		headers = [name for name in reader.fieldnames if name]
		rows = [
			{name: (row.get(name) or "") for name in headers}
			for row in reader
		]
	return headers, rows


def _resolve_smiles_header(headers: Sequence[str], path: Path) -> str:
	for name in headers:
		if name.strip().casefold() == SMILES_COLUMN:
			return name
	raise ValueError(
		f"Colonne smiles introuvable dans {path.name}. En-tetes lus : "
		+ ", ".join(repr(name) for name in headers)
	)


def _fusion_column_order(
	gero_headers: Sequence[str],
	admet_headers: Sequence[str],
	metadata_path: Path,
	include_percentiles: bool,
) -> Tuple[List[str], List[str]]:
	"""Build the fused header: ranking first, then AgeXtend, then ADMET-AI."""
	admet_ordered, notices = ordered_result_columns(
		list(admet_headers),
		read_metadata_units(metadata_path),
		include_percentiles,
	)
	columns = [RANK_COLUMN, CLASS_COLUMN, SMILES_COLUMN]
	placed = {name.casefold() for name in columns}

	def add(name: str) -> None:
		if name.casefold() not in placed:
			columns.append(name)
			placed.add(name.casefold())

	for name in admet_ordered:
		if is_identifier_column(name) and "smiles" not in name.casefold():
			add(name)
	for name in gero_headers:
		if is_identifier_column(name) and "smiles" not in name.casefold():
			add(name)
	add(ADMET_STATUS_COLUMN)
	add(PROBABILITY_COLUMN)
	add(STATUS_COLUMN)
	# Les colonnes de hallmark passent apres les autres colonnes AgeXtend,
	# pour que chaque bandeau reste d'un seul morceau.
	for name in gero_headers:
		if not name.casefold().startswith(HALLMARK_PREFIX):
			add(name)
	for name in gero_headers:
		add(name)
	for name in admet_ordered:
		add(name)
	return columns, notices


def rank_by_geroprotection(
	rows: List[Dict[str, str]],
) -> List[Tuple[Dict[str, str], Optional[float]]]:
	"""Set the class and rank columns, then sort from most to least promising.

	Rows without a usable probability keep their input order and are placed
	after every ranked row, with an empty rank.
	"""
	probabilities = [
		_probability(row.get(PROBABILITY_COLUMN, ""))
		for row in rows
	]
	for row, probability in zip(rows, probabilities):
		row[CLASS_COLUMN] = classify_probability(probability)[0]

	order = sorted(
		range(len(rows)),
		key=lambda index: (
			probabilities[index] is None,
			-(probabilities[index] or 0.0),
			index,
		),
	)
	ranked: List[Tuple[Dict[str, str], Optional[float]]] = []
	rank = 0
	for index in order:
		probability = probabilities[index]
		row = rows[index]
		if probability is None:
			row[RANK_COLUMN] = ""
		else:
			rank += 1
			row[RANK_COLUMN] = str(rank)
		ranked.append((row, probability))
	return ranked


def build_geroprotection_workbook(
	geroprotection_csv: Path,
	workbook_path: Path,
) -> dict:
	"""Write the coloured, ranked workbook for a standalone AgeXtend result.

	The CSV is left untouched: it stays the faithful record of what AgeXtend
	produced, and the workbook is the ranked reading view of the same rows.
	"""
	source_headers, rows = _read_rows(geroprotection_csv)
	smiles_header = _resolve_smiles_header(source_headers, geroprotection_csv)
	headers = [RANK_COLUMN, CLASS_COLUMN, SMILES_COLUMN]
	placed = {name.casefold() for name in headers}
	identifiers = [
		name
		for name in source_headers
		if is_identifier_column(name) and "smiles" not in name.casefold()
	]
	# Les colonnes de hallmark viennent en dernier, pour que leur bandeau ne
	# coupe pas celui de la geroprotection.
	autres = [
		name
		for name in source_headers
		if not name.casefold().startswith(HALLMARK_PREFIX)
	]
	for name in (
		*identifiers,
		PROBABILITY_COLUMN,
		STATUS_COLUMN,
		*autres,
		*source_headers,
	):
		if name.casefold() not in placed:
			headers.append(name)
			placed.add(name.casefold())

	prepared = []
	for row in rows:
		values = {name: "" for name in headers}
		for name, value in row.items():
			target = SMILES_COLUMN if name == smiles_header else name
			if target in values:
				values[target] = value
		prepared.append(values)

	ranked = rank_by_geroprotection(prepared)
	_write_workbook(
		ranked,
		headers,
		workbook_path,
		set(),
		geroprotection_csv,
		sheet_title=GEROPROTECTION_SHEET_TITLE,
		bands=column_bands(headers, source_headers),
	)
	counts: Dict[str, int] = {}
	for _, probability in ranked:
		label = classify_probability(probability)[0]
		counts[label] = counts.get(label, 0) + 1
	return {
		"rows": len(ranked),
		"ranked": sum(1 for _, value in ranked if value is not None),
		"classes": counts,
		"workbook": str(workbook_path),
	}


def build_fusion(
	geroprotection_csv: Path,
	admet_csv: Path,
	output_csv: Path,
	output_workbook: Path,
	metadata_path: Path,
	include_percentiles: bool = False,
) -> dict:
	"""Write the merged, ranked and coloured results; return a run summary."""
	gero_headers, gero_rows = _read_rows(geroprotection_csv)
	admet_headers, admet_rows = _read_rows(admet_csv)
	gero_smiles_header = _resolve_smiles_header(gero_headers, geroprotection_csv)
	admet_smiles_header = _resolve_smiles_header(admet_headers, admet_csv)

	admet_by_smiles: Dict[str, Dict[str, str]] = {}
	for row in admet_rows:
		key = (row.get(admet_smiles_header) or "").strip()
		if key and key not in admet_by_smiles:
			admet_by_smiles[key] = row

	headers, notices = _fusion_column_order(
		gero_headers,
		admet_headers,
		metadata_path,
		include_percentiles,
	)

	merged: List[Dict[str, str]] = []
	matched_keys = set()
	without_admet = 0
	for row in gero_rows:
		key = (row.get(gero_smiles_header) or "").strip()
		admet_row = admet_by_smiles.get(key)
		fused = {name: "" for name in headers}
		for name, value in row.items():
			target = SMILES_COLUMN if name == gero_smiles_header else name
			if target in fused:
				fused[target] = value
		if admet_row is None:
			without_admet += 1
			fused[ADMET_STATUS_COLUMN] = "Aucune prediction ADMET-AI"
		else:
			matched_keys.add(key)
			fused[ADMET_STATUS_COLUMN] = "Predictions ADMET-AI disponibles"
			for name, value in admet_row.items():
				if name == admet_smiles_header or name not in fused:
					continue
				if not fused[name]:
					fused[name] = value
		merged.append(fused)

	for key, row in admet_by_smiles.items():
		if key in matched_keys:
			continue
		fused = {name: "" for name in headers}
		fused[SMILES_COLUMN] = key
		for name, value in row.items():
			if name != admet_smiles_header and name in fused:
				fused[name] = value
		fused[ADMET_STATUS_COLUMN] = "Aucune prediction AgeXtend"
		merged.append(fused)
	admet_only = len(admet_by_smiles) - len(matched_keys)

	ranked = rank_by_geroprotection(merged)
	rank = sum(1 for _, probability in ranked if probability is not None)

	output_csv.parent.mkdir(parents=True, exist_ok=True)
	with output_csv.open("w", encoding="utf-8-sig", newline="") as destination:
		writer = csv.DictWriter(destination, fieldnames=headers)
		writer.writeheader()
		for row, _ in ranked:
			writer.writerow(row)
	_write_workbook(
		ranked,
		headers,
		output_workbook,
		normalized_probability_columns(metadata_path),
		output_csv,
		bands=column_bands(headers, gero_headers),
	)

	counts: Dict[str, int] = {}
	for _, probability in ranked:
		label = classify_probability(probability)[0]
		counts[label] = counts.get(label, 0) + 1
	return {
		"rows": len(ranked),
		"ranked": rank,
		"matched": len(matched_keys),
		"agextend_only": without_admet,
		"admet_only": admet_only,
		"classes": counts,
		"csv": str(output_csv),
		"workbook": str(output_workbook),
		"notices": notices,
	}


def _write_band_row(worksheet, bands: Sequence[str]) -> None:
	"""Write the band row above the headers, merging each run of columns."""
	worksheet.append(list(bands))
	start = 1
	for index in range(1, len(bands) + 1):
		if index < len(bands) and bands[index] == bands[start - 1]:
			continue
		label = bands[start - 1]
		if index > start:
			worksheet.merge_cells(
				start_row=1,
				start_column=start,
				end_row=1,
				end_column=index,
			)
		for column in range(start, index + 1):
			cell = worksheet.cell(row=1, column=column)
			cell.fill = PatternFill(
				fill_type="solid",
				fgColor=BAND_COLORS.get(label, BAND_COLORS[OTHER_BAND]),
			)
			cell.font = Font(color="FFFFFFFF", bold=True, size=12)
			cell.alignment = Alignment(horizontal="center", vertical="center")
			cell.border = Border(left=THIN_BORDER, right=THIN_BORDER)
		start = index + 1
	worksheet.row_dimensions[1].height = 22


def _write_workbook(
	ranked: Sequence[Tuple[Dict[str, str], Optional[float]]],
	headers: Sequence[str],
	workbook_path: Path,
	normalized_columns: set,
	raw_csv_path: Optional[Path] = None,
	sheet_title: str = FUSION_SHEET_TITLE,
	bands: Optional[Sequence[str]] = None,
) -> None:
	workbook = Workbook()
	worksheet = workbook.active
	worksheet.title = sheet_title
	if bands is None:
		bands = column_bands(headers)
	_write_band_row(worksheet, bands)
	worksheet.append(list(headers))
	for cell in worksheet[2]:
		cell.fill = HEADER_FILL
		cell.font = Font(color="FFFFFFFF", bold=True)
		cell.alignment = Alignment(horizontal="center", vertical="center")
	widths = [min(max(len(header) + 2, 12), 40) for header in headers]

	for row, probability in ranked:
		class_color = classify_probability(probability)[1]
		values = [excel_value(row.get(header, ""), header) for header in headers]
		worksheet.append(values)
		for index, (header, value) in enumerate(zip(headers, values), start=1):
			cell = worksheet.cell(row=worksheet.max_row, column=index)
			if header in (RANK_COLUMN, CLASS_COLUMN, PROBABILITY_COLUMN):
				cell.fill = PatternFill(fill_type="solid", fgColor=class_color)
				cell.font = Font(color="FF000000", bold=header == CLASS_COLUMN)
			else:
				fill = cell_fill(header, value, normalized_columns)
				if fill is not None:
					cell.fill = fill
					cell.font = Font(color="FF000000")
			if value is not None:
				limit = 55 if "smiles" in header.lower() else 40
				widths[index - 1] = max(
					widths[index - 1],
					min(len(str(value)) + 2, limit),
				)

	for index, width in enumerate(widths, start=1):
		worksheet.column_dimensions[get_column_letter(index)].width = width
	worksheet.freeze_panes = "A3"
	last_column = get_column_letter(len(headers))
	worksheet.auto_filter.ref = f"A2:{last_column}{worksheet.max_row}"
	if raw_csv_path is not None:
		append_raw_sheet(workbook, raw_csv_path)
	workbook_path.parent.mkdir(parents=True, exist_ok=True)
	workbook.save(workbook_path)


def threshold_legend() -> List[str]:
	"""Describe the geroprotection thresholds for logs and documentation."""
	legend = []
	previous = None
	for minimum, label, _ in GEROPROTECTION_THRESHOLDS:
		if previous is None:
			legend.append(f"{label} : probabilite >= {minimum:.2f}")
		else:
			legend.append(
				f"{label} : probabilite de {minimum:.2f} a {previous:.2f} exclu"
			)
		previous = minimum
	legend.append(f"{UNRATED_LABEL} : aucune probabilite exploitable")
	return legend
