"""Interface graphique du projet projet_yes.

Les bases d'entree sont lues depuis ../Bdd et les sorties sont ecrites dans
../Result. Les modules lourds sont lances en arriere-plan pour garder la
fenetre utilisable pendant les predictions.
"""

from __future__ import annotations

import os
import re
import tempfile
import json
import shutil
import subprocess
import sys
import threading
import time
from concurrent.futures import ThreadPoolExecutor, as_completed
from datetime import datetime
from pathlib import Path
from tkinter import END, BOTH, BOTTOM, LEFT, RIGHT, X, Listbox, StringVar, Text, Tk, Toplevel, messagebox
from tkinter import filedialog, simpledialog
from tkinter import ttk


PROJECT_DIR = Path(__file__).resolve().parents[1]
# Interface est le dossier source : il contient cette fenetre et les modules
# du projet. Module ne contient plus que les deux moteurs tiers.
SOURCE_DIR = Path(__file__).resolve().parent
ENGINES_DIR = PROJECT_DIR / "Module"
Bdd_DIR = PROJECT_DIR / "Bdd"
# Result ne contient que des .csv et des .xlsx, tous a plat, sans sous-dossier.
# Les fichiers techniques (journaux, bilans JSON) vont dans Journaux.
RESULT_DIR = PROJECT_DIR / "Result"
LOG_DIR = PROJECT_DIR / "Journaux"
RESULT_EXTENSIONS = (".csv", ".xlsx")
if str(SOURCE_DIR) not in sys.path:
	sys.path.insert(0, str(SOURCE_DIR))
from smiles_validation import (
	SmilesIssue,
	validate_smiles_file,
	write_issue_report,
	write_normalized_admet_input,
)
from structure_conversion import (
	ConversionResult,
	OpenBabelNotFound,
	convert_structure_to_csv,
	file_dialog_patterns,
	find_openbabel,
	openbabel_version,
	readable_extensions,
)


BUNDLED_RUNTIME_DIR = ENGINES_DIR / "AgeXtendRuntime"
PORTABLE_BUNDLE = (BUNDLED_RUNTIME_DIR / "AgeXtend" / "Predictor.py").is_file()
AGEXTEND_ROOT = BUNDLED_RUNTIME_DIR if PORTABLE_BUNDLE else PROJECT_DIR.parent
AGEXTEND_PYTHON = (
	BUNDLED_RUNTIME_DIR / ".venv" / "Scripts" / "python.exe"
	if PORTABLE_BUNDLE
	else PROJECT_DIR.parent / ".venv" / "Scripts" / "python.exe"
)
SETUP_SCRIPT = PROJECT_DIR / "INSTALLATION_PROJET_YES.bat"
ADMET_ROOT = ENGINES_DIR / "admet_ai-main"
ADMET_PYTHON = ADMET_ROOT / ".venv" / "Scripts" / "python.exe"
ADMET_PREDICT_COMMAND = ADMET_ROOT / ".venv" / "Scripts" / "admet_predict.exe"
ADMET_SETUP_SCRIPT = PROJECT_DIR / "INSTALLATION_PROJET_YES.bat"
SUPPORTED_INPUTS = {".csv", ".tsv", ".txt", ".smi", ".xlsx", ".xls"}
# Marqueur ecrit par les modules pour annoncer une etape intermediaire.
STEP_PREFIX = "[ETAPE]"
MODULE_LABELS = {
	"admet": "ADMET-AI",
	"agextend": "AgeXtend geroprotection",
	"both": "ADMET-AI et AgeXtend",
}
CONVERSION_DIR = Bdd_DIR / "Conversions"
ADMET_METADATA_PATH = ADMET_ROOT / "admet_ai" / "resources" / "data" / "admet.csv"


def run_stamp() -> str:
	"""Return the timestamp that makes one run's file names unique."""
	return datetime.now().strftime("%Y%m%d_%H%M%S")


def result_file(base: str, label: str, stamp: str, extension: str) -> Path:
	"""Build a result path in the flat Result folder, named base_label_stamp."""
	return RESULT_DIR / f"{base}_{label}_{stamp}.{extension}"


def journal_file(base: str, label: str, stamp: str, extension: str) -> Path:
	"""Build a technical-file path in the Journaux folder.

	Not named log_file: that name is bound locally by the `with ... as log_file`
	statements below, which would shadow this function inside those methods.
	"""
	return LOG_DIR / f"{base}_{label}_{stamp}.{extension}"


class ExecutionCancelled(Exception):
	pass


class ProjectInterface:
	def __init__(self, root: Tk) -> None:
		self.root = root
		self.root.title("Projet YES | Predictions moleculaires")
		self.root.geometry("1080x740")
		self.root.minsize(800, 600)
		self.input_path: Path | None = None

		Bdd_DIR.mkdir(parents=True, exist_ok=True)
		RESULT_DIR.mkdir(parents=True, exist_ok=True)
		LOG_DIR.mkdir(parents=True, exist_ok=True)
		CONVERSION_DIR.mkdir(parents=True, exist_ok=True)

		self.status = StringVar(value="Selectionnez une base pour commencer.")
		self.selected_file = StringVar(value="Aucune base selectionnee")
		self.progress_visible = False
		# Arret de l'execution : le drapeau previent les threads de travail et
		# la liste garde les commandes externes a interrompre.
		self.cancel_event = threading.Event()
		self._processes: list[subprocess.Popen] = []
		self._process_lock = threading.Lock()
		self._configure_theme()
		self._build_ui()
		self.refresh_inputs()
		self.refresh_results()

	def _configure_theme(self) -> None:
		self.root.configure(bg="#F3F6FA")
		style = ttk.Style(self.root)
		style.theme_use("clam")
		style.configure("App.TFrame", background="#F3F6FA")
		style.configure("Panel.TFrame", background="#FFFFFF")
		style.configure("Header.TFrame", background="#14243D")
		style.configure("PanelTitle.TLabel", background="#FFFFFF", foreground="#172B4D", font=("Segoe UI", 11, "bold"))
		style.configure("Body.TLabel", background="#FFFFFF", foreground="#344563", font=("Segoe UI", 9))
		style.configure("Muted.TLabel", background="#FFFFFF", foreground="#6B778C", font=("Segoe UI", 9))
		style.configure("Body.TCheckbutton", background="#FFFFFF", foreground="#344563", font=("Segoe UI", 9))
		style.configure("HeaderTitle.TLabel", background="#14243D", foreground="#FFFFFF", font=("Segoe UI", 20, "bold"))
		style.configure("HeaderSubtitle.TLabel", background="#14243D", foreground="#C6D2E2", font=("Segoe UI", 10))
		style.configure("SelectedFile.TLabel", background="#FFFFFF", foreground="#172B4D", font=("Segoe UI", 10, "bold"))
		style.configure("Primary.TButton", background="#2463B5", foreground="#FFFFFF", padding=(12, 9), font=("Segoe UI", 9, "bold"), borderwidth=0)
		style.map("Primary.TButton", background=[("active", "#1C4E91"), ("disabled", "#A9B7C9")], foreground=[("disabled", "#EEF2F7")])
		style.configure("Teal.TButton", background="#087F8C", foreground="#FFFFFF", padding=(12, 9), font=("Segoe UI", 9, "bold"), borderwidth=0)
		style.map("Teal.TButton", background=[("active", "#06636D"), ("disabled", "#A9B7C9")], foreground=[("disabled", "#EEF2F7")])
		style.configure("Secondary.TButton", background="#E8EEF6", foreground="#23395B", padding=(10, 7), font=("Segoe UI", 9, "bold"), borderwidth=0)
		style.map("Secondary.TButton", background=[("active", "#D7E2EF"), ("disabled", "#E8EDF3")])
		style.configure("Success.TButton", background="#20856B", foreground="#FFFFFF", padding=(10, 7), font=("Segoe UI", 9, "bold"), borderwidth=0)
		style.map("Success.TButton", background=[("active", "#176A55"), ("disabled", "#A9B7C9")], foreground=[("disabled", "#EEF2F7")])
		style.configure("Warning.TButton", background="#F0F4FA", foreground="#42526E", padding=(10, 7), font=("Segoe UI", 9, "bold"), borderwidth=0)
		style.map("Warning.TButton", background=[("active", "#E1E9F3")])
		style.configure("Danger.TButton", background="#B3261E", foreground="#FFFFFF", padding=(10, 7), font=("Segoe UI", 9, "bold"), borderwidth=0)
		style.map("Danger.TButton", background=[("active", "#8F1D17"), ("disabled", "#E3C9C7")], foreground=[("disabled", "#F7EEEE")])
		style.configure("Treeview", background="#FFFFFF", fieldbackground="#FFFFFF", foreground="#243B53", rowheight=27, font=("Segoe UI", 9))
		style.configure("Treeview.Heading", background="#EAF0F7", foreground="#334E68", font=("Segoe UI", 9, "bold"), padding=(7, 7))
		style.map("Treeview", background=[("selected", "#D7E8FC")], foreground=[("selected", "#172B4D")])

	def _build_ui(self) -> None:
		header = ttk.Frame(self.root, style="Header.TFrame", padding=(26, 20))
		header.pack(fill=X)
		brand = ttk.Frame(header, style="Header.TFrame")
		brand.pack(fill=X)
		ttk.Label(brand, text="PROJET YES", style="HeaderTitle.TLabel").pack(anchor="w")
		ttk.Label(
			brand,
			text="Plateforme de predictions moleculaires | ADMET-AI et AgeXtend",
			style="HeaderSubtitle.TLabel",
		).pack(anchor="w", pady=(3, 0))

		content = ttk.Frame(self.root, style="App.TFrame", padding=(20, 18, 20, 14))
		content.pack(fill=BOTH, expand=True)
		content.grid_columnconfigure(0, minsize=270, weight=0)
		content.grid_columnconfigure(1, weight=1)
		content.grid_rowconfigure(0, weight=1)

		left = ttk.Frame(content, style="Panel.TFrame", padding=16)
		left.grid(row=0, column=0, sticky="nsew", padx=(0, 14))
		left.grid_rowconfigure(2, weight=1)
		left.grid_columnconfigure(0, weight=1)
		ttk.Label(left, text="01  |  BASES DE DONNEES", style="PanelTitle.TLabel").grid(row=0, column=0, sticky="w")
		ttk.Label(left, text="Selectionnez ou importez un fichier moleculaire.", style="Muted.TLabel", wraplength=230).grid(row=1, column=0, sticky="w", pady=(5, 10))
		input_frame = ttk.Frame(left, style="Panel.TFrame")
		input_frame.grid(row=2, column=0, sticky="nsew")
		input_frame.grid_rowconfigure(0, weight=1)
		input_frame.grid_columnconfigure(0, weight=1)
		self.input_list = Listbox(
			input_frame,
			width=30,
			height=16,
			exportselection=False,
			font=("Segoe UI", 9),
			bg="#F8FAFC",
			fg="#243B53",
			selectbackground="#D7E8FC",
			selectforeground="#172B4D",
			highlightthickness=1,
			highlightbackground="#D9E2EC",
			relief="flat",
			borderwidth=0,
			activestyle="none",
		)
		self.input_list.grid(row=0, column=0, sticky="nsew")
		input_scroll = ttk.Scrollbar(input_frame, orient="vertical", command=self.input_list.yview)
		input_scroll.grid(row=0, column=1, sticky="ns")
		input_horizontal = ttk.Scrollbar(input_frame, orient="horizontal", command=self.input_list.xview)
		input_horizontal.grid(row=1, column=0, sticky="ew")
		self.input_list.configure(yscrollcommand=input_scroll.set, xscrollcommand=input_horizontal.set)
		self.input_list.bind("<<ListboxSelect>>", self._select_input)
		input_actions = ttk.Frame(left, style="Panel.TFrame")
		input_actions.grid(row=3, column=0, sticky="ew", pady=(12, 0))
		input_actions.grid_columnconfigure((0, 1), weight=1)
		ttk.Button(input_actions, text="Actualiser", style="Secondary.TButton", command=self.refresh_inputs).grid(row=0, column=0, sticky="ew", padx=(0, 4))
		ttk.Button(input_actions, text="Ajouter une base...", style="Secondary.TButton", command=self.add_input).grid(row=0, column=1, sticky="ew", padx=(4, 0))
		self.convert_button = ttk.Button(
			input_actions,
			text="Importer un fichier non .csv",
			style="Secondary.TButton",
			command=self.convert_structure,
		)
		self.convert_button.grid(row=1, column=0, columnspan=2, sticky="ew", pady=(6, 0))
		ttk.Label(
			left,
			text=f"Open Babel : {self._openbabel_label()}",
			style="Muted.TLabel",
			wraplength=230,
		).grid(row=4, column=0, sticky="w", pady=(8, 0))

		right = ttk.Frame(content, style="App.TFrame")
		right.grid(row=0, column=1, sticky="nsew")
		right.grid_columnconfigure(0, weight=1)
		right.grid_rowconfigure(6, weight=1)
		right.grid_rowconfigure(7, weight=1)
		selected_card = ttk.Frame(right, style="Panel.TFrame", padding=(15, 11))
		selected_card.grid(row=0, column=0, sticky="ew")
		ttk.Label(selected_card, text="BASE SELECTIONNEE", style="Muted.TLabel").pack(anchor="w")
		ttk.Label(selected_card, textvariable=self.selected_file, style="SelectedFile.TLabel").pack(anchor="w", pady=(3, 0))

		license_frame = ttk.Frame(right, style="App.TFrame")
		license_frame.grid(row=1, column=0, sticky="ew", pady=(8, 0))
		license_frame.grid_columnconfigure(0, weight=1)

		module_title = ttk.Frame(right, style="App.TFrame")
		module_title.grid(row=2, column=0, sticky="ew", pady=(16, 8))
		ttk.Label(module_title, text="02  |  MODULES DE PREDICTION", style="PanelTitle.TLabel").pack(anchor="w")

		actions = ttk.Frame(right, style="App.TFrame")
		actions.grid(row=3, column=0, sticky="ew")
		actions.grid_columnconfigure(0, weight=1)
		actions.grid_columnconfigure(1, weight=1)
		admet_card = ttk.Frame(actions, style="Panel.TFrame", padding=13)
		admet_card.grid(row=0, column=0, sticky="nsew", padx=(0, 6))
		agextend_card = ttk.Frame(actions, style="Panel.TFrame", padding=13)
		agextend_card.grid(row=0, column=1, sticky="nsew", padx=(6, 0))
		ttk.Label(admet_card, text="ADMET-AI", style="PanelTitle.TLabel").pack(anchor="w")
		ttk.Label(admet_card, text="Proprietes d'absorption, distribution, metabolisme, excretion et toxicite.", style="Muted.TLabel", wraplength=230, justify="left").pack(anchor="w", pady=(4, 8))
		ttk.Label(
			admet_card,
			text=(
				"Sortie : un CSV et un Excel colore selon les seuils, dont la "
				"2e feuille conserve les resultats bruts."
			),
			style="Muted.TLabel",
			wraplength=230,
			justify="left",
		).pack(anchor="w", pady=(0, 10))
		# Les deux boutons de lancement sont ancres en bas de leur carte pour
		# rester alignes malgre des descriptions de hauteurs differentes.
		self.admet_button = ttk.Button(admet_card, text="Lancer ADMET-AI", style="Primary.TButton", command=lambda: self.start_job("admet"))
		self.admet_button.pack(side=BOTTOM, fill=X)
		self.install_admet_button = ttk.Button(
			admet_card,
			text="Installer ADMET-AI pour ce PC",
			style="Secondary.TButton",
			command=self.install_admet,
		)
		ttk.Label(agextend_card, text="AgeXtend", style="PanelTitle.TLabel").pack(anchor="w")
		ttk.Label(agextend_card, text="Evaluation informatique du potentiel de geroprotection.", style="Muted.TLabel", wraplength=230, justify="left").pack(anchor="w", pady=(4, 10))
		self.agextend_button = ttk.Button(agextend_card, text="Lancer la geroprotection", style="Teal.TButton", command=lambda: self.start_job("agextend"))
		self.agextend_button.pack(side=BOTTOM, fill=X)
		self.both_button = ttk.Button(
			right,
			text="Lancer les predictions ADMET-AI et geroprotection",
			style="Success.TButton",
			command=lambda: self.start_job("both"),
		)
		self.both_button.grid(row=4, column=0, sticky="ew", pady=(10, 0))

		self.pipeline_button = ttk.Button(
			right,
			text="Lancer les predictions avec un fichier non .csv",
			style="Teal.TButton",
			command=self.start_pipeline,
		)
		self.pipeline_button.grid(row=5, column=0, sticky="ew", pady=(8, 0))

		self.install_agextend_button = ttk.Button(
			license_frame,
			text="Installer AgeXtend pour ce PC",
			style="Secondary.TButton",
			command=self.install_bundled_agextend,
		)
		self.activate_agextend_button = ttk.Button(
			license_frame,
			text="Activer ma licence AgeXtend",
			style="Secondary.TButton",
			command=self.activate_agextend_license,
		)
		if ADMET_PREDICT_COMMAND.is_file():
			self.install_admet_button.pack_forget()
		else:
			self.install_admet_button.pack(
				side=BOTTOM,
				fill=X,
				pady=(6, 0),
				before=self.admet_button,
			)
		if AGEXTEND_PYTHON.is_file():
			self.install_agextend_button.grid_remove()
		else:
			self.install_agextend_button.grid(row=0, column=0, sticky="ew")
		self.activate_agextend_button.grid(
			row=1,
			column=0,
			sticky="ew",
			pady=(6, 0) if not AGEXTEND_PYTHON.is_file() else (0, 0),
		)

		journal_card = ttk.Frame(right, style="Panel.TFrame", padding=14)
		journal_card.grid(row=6, column=0, sticky="nsew", pady=(14, 0))
		journal_card.grid_rowconfigure(1, weight=1)
		journal_card.grid_columnconfigure(0, weight=1)
		journal_heading = ttk.Frame(journal_card, style="Panel.TFrame")
		journal_heading.grid(row=0, column=0, sticky="ew", pady=(0, 8))
		ttk.Label(
			journal_heading,
			text="03  |  JOURNAL D'EXECUTION",
			style="PanelTitle.TLabel",
		).pack(side=LEFT, anchor="w")
		ttk.Button(
			journal_heading,
			text="Vider",
			style="Warning.TButton",
			command=self.clear_journal,
		).pack(side=RIGHT)
		ttk.Button(
			journal_heading,
			text="Ouvrir les journaux",
			style="Warning.TButton",
			command=self.open_log_folder,
		).pack(side=RIGHT, padx=(0, 8))
		self.stop_button = ttk.Button(
			journal_heading,
			text="Arreter l'execution",
			style="Danger.TButton",
			command=self.stop_execution,
			state="disabled",
		)
		self.stop_button.pack(side=RIGHT, padx=(0, 8))
		journal_frame = ttk.Frame(journal_card, style="Panel.TFrame")
		journal_frame.grid(row=1, column=0, sticky="nsew")
		journal_frame.grid_rowconfigure(0, weight=1)
		journal_frame.grid_columnconfigure(0, weight=1)
		self.journal = Text(
			journal_frame,
			height=7,
			wrap="word",
			font=("Consolas", 9),
			bg="#F8FAFC",
			fg="#243B53",
			highlightthickness=1,
			highlightbackground="#D9E2EC",
			relief="flat",
			borderwidth=0,
			state="disabled",
		)
		self.journal.grid(row=0, column=0, sticky="nsew")
		journal_scroll = ttk.Scrollbar(journal_frame, orient="vertical", command=self.journal.yview)
		journal_scroll.grid(row=0, column=1, sticky="ns")
		self.journal.configure(yscrollcommand=journal_scroll.set)
		self.journal.tag_configure("step", foreground="#1C4E91")
		self.journal.tag_configure("done", foreground="#176A55")
		self.journal.tag_configure("warn", foreground="#A6451E")
		self.journal.tag_configure("fail", foreground="#B3261E")

		results_card = ttk.Frame(right, style="Panel.TFrame", padding=14)
		results_card.grid(row=7, column=0, sticky="nsew", pady=(14, 0))
		results_card.grid_rowconfigure(1, weight=1)
		results_card.grid_columnconfigure(0, weight=1)
		results_heading = ttk.Frame(results_card, style="Panel.TFrame")
		results_heading.grid(row=0, column=0, sticky="ew", pady=(0, 8))
		ttk.Label(results_heading, text="04  |  RESULTATS DISPONIBLES", style="PanelTitle.TLabel").pack(side=LEFT, anchor="w")
		ttk.Button(results_heading, text="Actualiser", style="Warning.TButton", command=self.refresh_results).pack(side=RIGHT)
		result_frame = ttk.Frame(results_card, style="Panel.TFrame")
		result_frame.grid(row=1, column=0, sticky="nsew")
		result_frame.grid_rowconfigure(1, weight=1)
		result_frame.grid_columnconfigure(0, weight=1, uniform="results")
		result_frame.grid_columnconfigure(1, weight=1, uniform="results")
		self.csv_list = self._build_result_column(
			result_frame,
			column=0,
			title="Donnees  .csv",
			hint="valeurs brutes, pour les scripts",
		)
		self.xlsx_list = self._build_result_column(
			result_frame,
			column=1,
			title="Classeurs  .xlsx",
			hint="couleurs et classement, pour la lecture",
		)

		open_buttons = ttk.Frame(right, style="App.TFrame")
		open_buttons.grid(row=8, column=0, sticky="e", pady=(8, 0))
		ttk.Button(
			open_buttons,
			text="Ouvrir le dossier Result",
			style="Warning.TButton",
			command=self.open_results_folder,
		).pack(side=LEFT)

		footer = ttk.Frame(self.root, style="Panel.TFrame", padding=(18, 9))
		footer.pack(fill=X, side="bottom")
		self.progress = ttk.Progressbar(footer, mode="indeterminate", length=140)
		self.progress.pack(side=RIGHT, padx=(12, 0))
		self.progress.pack_forget()
		ttk.Label(footer, textvariable=self.status, style="Body.TLabel", anchor="w").pack(fill=X)

	def _build_result_column(
		self,
		parent: ttk.Frame,
		column: int,
		title: str,
		hint: str,
	) -> Listbox:
		"""Build one of the two result lists, each holding a single format."""
		padding = (0, 6) if column == 0 else (6, 0)
		header = ttk.Frame(parent, style="Panel.TFrame")
		header.grid(row=0, column=column, sticky="ew", padx=padding, pady=(0, 4))
		ttk.Label(header, text=title, style="Body.TLabel").pack(anchor="w")
		ttk.Label(header, text=hint, style="Muted.TLabel").pack(anchor="w")
		holder = ttk.Frame(parent, style="Panel.TFrame")
		holder.grid(row=1, column=column, sticky="nsew", padx=padding)
		holder.grid_rowconfigure(0, weight=1)
		holder.grid_columnconfigure(0, weight=1)
		listbox = Listbox(
			holder,
			height=6,
			exportselection=False,
			font=("Segoe UI", 9),
			bg="#F8FAFC",
			fg="#243B53",
			selectbackground="#D7E8FC",
			selectforeground="#172B4D",
			highlightthickness=1,
			highlightbackground="#D9E2EC",
			relief="flat",
			borderwidth=0,
			activestyle="none",
		)
		listbox.grid(row=0, column=0, sticky="nsew")
		vertical = ttk.Scrollbar(holder, orient="vertical", command=listbox.yview)
		vertical.grid(row=0, column=1, sticky="ns")
		horizontal = ttk.Scrollbar(holder, orient="horizontal", command=listbox.xview)
		horizontal.grid(row=1, column=0, sticky="ew")
		listbox.configure(yscrollcommand=vertical.set, xscrollcommand=horizontal.set)
		listbox.bind(
			"<Double-Button-1>",
			lambda _event, widget=listbox: self._open_from_list(widget),
		)
		return listbox

	def log(self, message: str, kind: str = "step") -> None:
		"""Add a timestamped line to the journal, from any thread."""
		self.root.after(0, self._write_journal, message, kind)

	def log_status(self, message: str, kind: str = "step") -> None:
		"""Show a message in the footer and keep it in the journal."""
		self.root.after(0, self._write_status, message, kind)

	def _write_journal(self, message: str, kind: str = "step") -> None:
		stamp = datetime.now().strftime("%H:%M:%S")
		self.journal.configure(state="normal")
		self.journal.insert(END, f"{stamp}  {message}\n", kind)
		self.journal.see(END)
		self.journal.configure(state="disabled")

	def _write_status(self, message: str, kind: str = "step") -> None:
		self.status.set(message)
		self._write_journal(message, kind)

	def clear_journal(self) -> None:
		self.journal.configure(state="normal")
		self.journal.delete("1.0", END)
		self.journal.configure(state="disabled")

	def _journal_separator(self, title: str) -> None:
		self.log(f"----- {title} -----")

	def refresh_inputs(self) -> None:
		self.input_list.delete(0, END)
		files = sorted(path for path in Bdd_DIR.rglob("*") if path.is_file() and path.suffix.lower() in SUPPORTED_INPUTS)
		for path in files:
			self.input_list.insert(END, str(path.relative_to(Bdd_DIR)))
		if not files:
			self._write_status(f"Aucune base trouvee dans {Bdd_DIR}")

	def refresh_results(self) -> None:
		"""Fill the two lists from the flat Result folder, newest first."""
		files = sorted(
			(
				path
				for path in RESULT_DIR.glob("*")
				if path.is_file()
				and path.suffix.lower() in RESULT_EXTENSIONS
				and not path.name.startswith("~$")
			),
			key=lambda item: item.stat().st_mtime,
			reverse=True,
		)
		for listbox, extension in (
			(self.csv_list, ".csv"),
			(self.xlsx_list, ".xlsx"),
		):
			listbox.delete(0, END)
			for path in files:
				if path.suffix.lower() == extension:
					listbox.insert(END, path.name)

	def _select_input(self, _event=None) -> None:
		selection = self.input_list.curselection()
		if selection:
			self.input_path = Bdd_DIR / self.input_list.get(selection[0])
			self.selected_file.set(f"Base : {self.input_path.name}")
			self._write_status("Base prete. Choisissez un module a executer.")

	def add_input(self) -> None:
		selected = filedialog.askopenfilename(title="Choisir une base", filetypes=[("Fichiers de donnees", "*.csv *.tsv *.txt *.smi *.xlsx *.xls"), ("Tous les fichiers", "*.*")])
		if selected:
			source = Path(selected)
			destination = Bdd_DIR / source.name
			shutil.copy2(source, destination)
			self.refresh_inputs()
			matches = self.input_list.get(0, END)
			if source.name in matches:
				index = matches.index(source.name)
				self.input_list.selection_set(index)
				self.input_list.event_generate("<<ListboxSelect>>")

	def _openbabel_label(self) -> str:
		version = openbabel_version()
		if not version:
			return "non detecte (installation requise)"
		return version.split(" -- ")[0].strip()

	def _ask_structure_file(self) -> Path | None:
		selected = filedialog.askopenfilename(
			title="Choisir un fichier de structure a convertir",
			filetypes=[
				(
					"Tous les formats lus par Open Babel",
					file_dialog_patterns(readable_extensions()),
				),
				("Formats de structure courants", file_dialog_patterns()),
				("Tous les fichiers", "*.*"),
			],
		)
		return Path(selected) if selected else None

	def _convert_structure_file(self, source: Path) -> ConversionResult:
		"""Steps 1 to 3 : structure file, canonical SMI, then CSV."""
		self.log(f"Open Babel : lecture de {source.name}...")
		self._raise_if_cancelled()
		result = convert_structure_to_csv(
			source,
			CONVERSION_DIR,
			process_hook=self._register_process,
		)
		self._raise_if_cancelled()
		self.log(
			f"Open Babel : {result.molecule_count} SMILES canonique(s) ecrit(s) "
			f"dans {result.csv_path.name} (fichier .smi intermediaire supprime).",
			"done",
		)
		for notice in result.notices:
			self.log(f"Open Babel : {notice}", "warn")
		self.root.after(0, self._use_converted_input, result)
		return result

	def _use_converted_input(self, result: ConversionResult) -> None:
		self.refresh_inputs()
		self.input_path = result.csv_path
		self.selected_file.set(f"Base : {result.csv_path.name}")
		try:
			relative = str(result.csv_path.relative_to(Bdd_DIR))
		except ValueError:
			return
		names = self.input_list.get(0, END)
		if relative in names:
			index = names.index(relative)
			self.input_list.selection_clear(0, END)
			self.input_list.selection_set(index)
			self.input_list.see(index)

	def convert_structure(self) -> None:
		"""Convert a structure file to canonical SMILES without predicting."""
		source = self._ask_structure_file()
		if source is None:
			return
		self._set_buttons(False)
		self.clear_journal()
		self._journal_separator(f"Conversion Open Babel : {source.name}")
		self._write_status(f"Conversion Open Babel de {source.name}...")
		threading.Thread(
			target=self._run_conversion_only,
			args=(source,),
			daemon=True,
		).start()

	def _run_conversion_only(self, source: Path) -> None:
		try:
			result = self._convert_structure_file(source)
			message = (
				f"{result.molecule_count} molecule(s) convertie(s) en SMILES "
				f"canoniques.\nCSV : {result.csv_path}"
			)
			if result.notices:
				message += "\n\n" + "\n".join(result.notices)
			self.root.after(
				0,
				self._write_status,
				f"Conversion terminee : {result.csv_path.name}",
			)
			self.root.after(
				0,
				lambda text=message: messagebox.showinfo(
					"Conversion Open Babel",
					text,
					parent=self.root,
				),
			)
		except ExecutionCancelled:
			self.root.after(0, self._write_status, "Conversion arretee.")
		except Exception as error:
			self._report_error("Conversion Open Babel impossible", str(error))
		finally:
			self.root.after(0, self._set_buttons, True)
			self.root.after(0, self.refresh_results)

	def start_pipeline(self) -> None:
		"""Run the six pipeline steps on a structure file chosen by the user."""
		try:
			find_openbabel()
		except OpenBabelNotFound as error:
			messagebox.showerror("Open Babel introuvable", str(error))
			return
		source = self._ask_structure_file()
		if source is None:
			return
		self._set_buttons(False)
		self._write_status(f"Chaine complete : conversion de {source.name}...")
		self.clear_journal()
		self._journal_separator(f"Chaine complete : {source.name}")
		threading.Thread(
			target=self._run_pipeline,
			args=(source,),
			daemon=True,
		).start()

	def _run_pipeline(self, source: Path) -> None:
		from geroprotection_fusion import build_fusion, threshold_legend

		try:
			self.log("Etape 1/4 : conversion de la structure en SMILES canoniques.")
			conversion = self._convert_structure_file(source)
			input_path = conversion.csv_path
			self.root.after(
				0,
				self._write_status,
				f"{conversion.molecule_count} molecule(s) convertie(s). "
				"Verification des SMILES...",
			)
			self.log("Etape 2/4 : controle des SMILES.")
			issues = self._validate_or_cancel(input_path)
			if not self._ensure_agextend_license_active():
				self.root.after(
					0,
					self._write_status,
					"Chaine annulee : activation AgeXtend non effectuee.",
				)
				return

			self.root.after(
				0,
				self._write_status,
				"AgeXtend et ADMET-AI en cours sur les SMILES canoniques...",
			)
			self.log("Etape 3/4 : ADMET-AI et AgeXtend en parallele.")
			stamp = run_stamp()
			jobs = {}
			results = {}
			errors = []
			with ThreadPoolExecutor(max_workers=2) as executor:
				jobs[executor.submit(self._run_agextend, input_path, "geroprotection", stamp)] = "AgeXtend"
				jobs[executor.submit(self._run_admet, input_path, stamp)] = "ADMET-AI"
				cancelled = False
				for future in as_completed(jobs):
					try:
						results[jobs[future]] = future.result()
					except ExecutionCancelled:
						cancelled = True
					except Exception as error:
						errors.append(f"{jobs[future]} : {error}")
			if errors:
				raise RuntimeError(
					"La chaine s'est arretee :\n" + "\n".join(errors)
				)
			if cancelled or len(results) < len(jobs):
				raise ExecutionCancelled()

			agextend_summary = results["AgeXtend"]
			geroprotection_csv = Path(agextend_summary["files"]["geroprotection"])
			admet_csv = results["ADMET-AI"]
			self.log_status("Etape 4/4 : fusion des deux resultats, seuils et classement...")
			fusion_csv = result_file(source.stem, "fusion", stamp, "csv")
			fusion_workbook = result_file(source.stem, "fusion", stamp, "xlsx")
			self._raise_if_cancelled()
			fusion = build_fusion(
				geroprotection_csv,
				admet_csv,
				fusion_csv,
				fusion_workbook,
				ADMET_METADATA_PATH,
			)
			journal_file(source.stem, "pipeline", stamp, "json").write_text(
				json.dumps(
					{
						"source_structure": str(source),
						"csv": str(input_path),
						"molecules": conversion.molecule_count,
						"smiles_invalides_signales": len(issues),
						"agextend": agextend_summary,
						"admet_csv": str(admet_csv),
						"fusion": fusion,
						"seuils_geroprotection": threshold_legend(),
					},
					indent=2,
					ensure_ascii=False,
				),
				encoding="utf-8",
			)
			self._announce_pipeline(conversion, fusion, issues)
		except ExecutionCancelled:
			self.root.after(
				0,
				self._write_status,
				self._cancellation_message("Chaine"),
			)
		except Exception as error:
			self._report_error("Chaine complete interrompue", str(error))
		finally:
			self.root.after(0, self._set_buttons, True)
			self.root.after(0, self.refresh_results)

	def _announce_pipeline(
		self,
		conversion: ConversionResult,
		fusion: dict,
		issues: list,
	) -> None:
		for label, count in sorted(fusion["classes"].items()):
			self.log(f"Classement : {label} -> {count} molecule(s)", "done")
		ranking = "\n".join(
			f"  - {label} : {count}"
			for label, count in sorted(fusion["classes"].items())
		)
		message = (
			f"Chaine complete terminee pour {conversion.source_path.name}.\n\n"
			f"{conversion.molecule_count} molecule(s) converties en SMILES "
			f"canoniques.\n"
			f"{fusion['matched']} molecule(s) avec les deux predictions, "
			f"{fusion['ranked']} classee(s) par geroprotection.\n\n"
			f"Classement :\n{ranking}\n\n"
			f"CSV fusionne : {Path(fusion['csv']).name}\n"
			f"Excel colore : {Path(fusion['workbook']).name}\n"
			f"Dossier : {RESULT_DIR}"
		)
		notices = list(conversion.notices) + list(fusion.get("notices", []))
		if fusion["agextend_only"]:
			notices.append(
				f"{fusion['agextend_only']} molecule(s) sans prediction ADMET-AI."
			)
		if fusion["admet_only"]:
			notices.append(
				f"{fusion['admet_only']} molecule(s) sans prediction AgeXtend."
			)
		if issues:
			notices.append(f"{len(issues)} SMILES invalide(s) signale(s).")
		if notices:
			message += "\n\nA verifier :\n" + "\n".join(
				f"  - {notice}" for notice in notices
			)
		self.root.after(
			0,
			self._write_status,
			f"Chaine complete terminee : {Path(fusion['workbook']).name}",
		)
		self.root.after(
			0,
			lambda text=message: messagebox.showinfo(
				"Chaine complete terminee",
				text,
				parent=self.root,
			),
		)

	def stop_execution(self) -> None:
		"""Ask the running job to stop and kill the external commands."""
		if self.cancel_event.is_set():
			return
		self.cancel_event.set()
		self.stop_button.configure(state="disabled")
		with self._process_lock:
			running = list(self._processes)
		if running:
			self.log_status(
				f"Arret demande : fermeture de {len(running)} calcul(s) en cours...",
				"warn",
			)
		else:
			self.log_status(
				"Arret demande : mise en forme en cours, fin dans un instant.",
				"warn",
			)
		for process in running:
			self._terminate_process_tree(process)

	def _terminate_process_tree(self, process: subprocess.Popen) -> None:
		"""Kill a command and its children; Open Babel and the modules fork."""
		if process.poll() is not None:
			return
		try:
			subprocess.run(
				["taskkill", "/F", "/T", "/PID", str(process.pid)],
				check=False,
				capture_output=True,
			)
		except OSError:
			pass
		if process.poll() is None:
			try:
				process.kill()
			except OSError:
				pass

	def _register_process(self, process: subprocess.Popen) -> None:
		"""Follow a command started elsewhere so the stop button reaches it."""
		with self._process_lock:
			self._processes = [
				known for known in self._processes if known.poll() is None
			]
			self._processes.append(process)
		if self.cancel_event.is_set():
			self._terminate_process_tree(process)

	def _cancellation_message(self, subject: str) -> str:
		if self.cancel_event.is_set():
			return f"{subject} arretee a votre demande."
		return f"{subject} annulee. Aucune prediction lancee."

	def _stream_process(
		self,
		command: list[str],
		log_path: Path,
		label: str,
		cwd: str | None = None,
	) -> subprocess.Popen:
		"""Run a command, write its whole output to the log and report progress.

		Everything the module prints lands in the log file; only the step
		markers and the progress bars reach the journal, at most one line
		every few seconds so the panel stays readable.
		"""
		self._raise_if_cancelled()
		log_path.parent.mkdir(parents=True, exist_ok=True)
		process = subprocess.Popen(
			command,
			cwd=cwd,
			stdout=subprocess.PIPE,
			stderr=subprocess.STDOUT,
			text=True,
			errors="replace",
			bufsize=1,
		)
		self._register_process(process)
		started = time.monotonic()
		heartbeat = threading.Thread(
			target=self._heartbeat,
			args=(process, label, started),
			daemon=True,
		)
		heartbeat.start()
		last_shown = 0.0
		try:
			with log_path.open("w", encoding="utf-8") as log_file:
				log_file.write("Commande : " + " ".join(command) + "\n\n")
				for line in process.stdout:
					log_file.write(line if line.endswith("\n") else line + "\n")
					log_file.flush()
					reported = self._progress_message(line.strip())
					if reported is None:
						continue
					kind, text = reported
					now = time.monotonic()
					if kind == "step" or now - last_shown >= 4.0:
						self.log(f"{label} : {text}")
						last_shown = now
			process.wait()
		finally:
			with self._process_lock:
				if process in self._processes:
					self._processes.remove(process)
		self._raise_if_cancelled()
		return process

	def _progress_message(self, text: str) -> tuple[str, str] | None:
		"""Pick the lines worth showing in the journal, or None to skip."""
		if not text:
			return None
		if text.startswith(STEP_PREFIX):
			return "step", text[len(STEP_PREFIX):].strip()
		if "%|" in text or "it/s" in text or "s/it" in text:
			compact = " ".join(text.split())
			# Barres tqdm : on garde le pourcentage et le compteur, pas les
			# caracteres de remplissage qui n'ont pas de sens dans le journal.
			bar = re.match(r"(.*?)(\d{1,3})%\|[^|]*\|\s*(.*)", compact)
			if bar:
				prefix = bar.group(1).strip()
				detail = bar.group(3).strip()
				compact = f"{prefix} {bar.group(2)}% {detail}".strip()
			return "rate", compact[:90]
		return None

	def _heartbeat(
		self,
		process: subprocess.Popen,
		label: str,
		started: float,
	) -> None:
		"""Show a sign of life while a silent step takes a long time."""
		while process.poll() is None:
			if self.cancel_event.wait(60.0):
				return
			if process.poll() is None:
				minutes = (time.monotonic() - started) / 60.0
				self.log(f"{label} : toujours en cours ({minutes:.0f} min).")

	def _raise_if_cancelled(self) -> None:
		if self.cancel_event.is_set():
			raise ExecutionCancelled()

	def _report_error(self, title: str, message: str) -> None:
		for line in message.splitlines():
			if line.strip():
				self.log(line.strip(), "fail")
		self.root.after(
			0,
			lambda: messagebox.showerror(title, message, parent=self.root),
		)
		self.log_status("L'execution a echoue. Consultez le journal.", "fail")

	def _validate_or_cancel(self, input_path: Path) -> list:
		"""Validate SMILES and raise ExecutionCancelled if the user stops."""
		self._raise_if_cancelled()
		issues = validate_smiles_file(input_path)
		self._raise_if_cancelled()
		if not issues:
			return issues
		report_path = result_file(
			input_path.stem,
			"smiles_invalides",
			run_stamp(),
			"csv",
		)
		write_issue_report(issues, report_path)
		if not self._confirm_invalid_smiles(issues, report_path):
			raise ExecutionCancelled()
		return issues

	def start_job(self, module: str) -> None:
		if self.input_path is None or not self.input_path.exists():
			messagebox.showwarning("Base manquante", "Selectionnez d'abord une base dans le dossier Bdd.")
			return
		self._set_buttons(False)
		self.clear_journal()
		self._journal_separator(f"{MODULE_LABELS.get(module, module)} : {self.input_path.name}")
		self._write_status("Verification des codes SMILES...")
		threading.Thread(
			target=self._run_job,
			args=(module, self.input_path),
			daemon=True,
		).start()

	def install_admet(self) -> None:
		if not ADMET_SETUP_SCRIPT.is_file():
			messagebox.showerror(
				"Installation introuvable",
				f"Script de configuration introuvable : {ADMET_SETUP_SCRIPT}",
			)
			return
		os.startfile(str(ADMET_SETUP_SCRIPT))

	def install_bundled_agextend(self) -> None:
		if not SETUP_SCRIPT.is_file():
			messagebox.showerror(
				"Installation introuvable",
				f"Script de configuration introuvable : {SETUP_SCRIPT}",
			)
			return
		os.startfile(str(SETUP_SCRIPT))

	def activate_agextend_license(self) -> None:
		if not AGEXTEND_PYTHON.is_file():
			messagebox.showinfo(
				"Installation requise",
				"Lancez d'abord INSTALLATION_PROJET_YES.bat ou le bouton "
				"Installer AgeXtend pour ce PC.",
			)
			return

		try:
			base_command = self._agextend_base_command()
			if self._agextend_license_is_active(base_command):
				messagebox.showinfo(
					"Licence AgeXtend",
					"AgeXtend est deja active sur ce PC.",
				)
				return

			key = simpledialog.askstring(
				"Activer AgeXtend",
				"Entrez la cle AgeXtend attribuee a ce PC.\n"
				"La cle ne sera ni affichee ni ajoutee aux journaux.",
				show="*",
				parent=self.root,
			)
			if key is None:
				return
			self._activate_agextend_key(base_command, key)
			key = ""
			messagebox.showinfo(
				"Licence AgeXtend",
				"AgeXtend est active sur ce PC. La licence est conservee "
				"uniquement dans la copie locale du package.",
			)
		except Exception as error:
			messagebox.showerror(
				"Activation AgeXtend impossible",
				str(error),
			)

	def _agextend_base_command(self) -> list[str]:
		return [
			str(AGEXTEND_PYTHON),
			str(SOURCE_DIR / "agextend_bridge.py"),
			"--agextend-root",
			str(AGEXTEND_ROOT),
		]

	def _agextend_license_is_active(self, base_command: list[str]) -> bool:
		status = subprocess.run(
			base_command + ["--license-status"],
			check=False,
			capture_output=True,
			text=True,
			cwd=str(AGEXTEND_ROOT),
		)
		if status.returncode != 0:
			raise RuntimeError(
				(status.stdout + status.stderr)[-2000:]
				or "Impossible de verifier la licence AgeXtend."
			)
		return "AGEXTEND_LICENSE_STATUS=ACTIVE" in status.stdout

	def _activate_agextend_key(self, base_command: list[str], key: str) -> None:
		activation = subprocess.run(
			base_command + ["--activate"],
			input=key + "\n",
			check=False,
			capture_output=True,
			text=True,
			cwd=str(AGEXTEND_ROOT),
		)
		if activation.returncode != 0:
			raise RuntimeError(
				(activation.stdout + activation.stderr)[-2000:]
				or "AgeXtend a refuse l'activation."
			)
		if "AGEXTEND_LICENSE_STATUS=ACTIVE" not in activation.stdout:
			raise RuntimeError(
				activation.stdout[-2000:]
				or "AgeXtend n'a pas confirme l'activation de la licence."
			)

	def _ensure_agextend_license_active(self) -> bool:
		if not AGEXTEND_PYTHON.is_file():
			raise RuntimeError(
				"Python AgeXtend est introuvable. Installez d'abord AgeXtend "
				"avec INSTALLATION_PROJET_YES.bat."
			)
		base_command = self._agextend_base_command()
		if self._agextend_license_is_active(base_command):
			return True

		decision = {"key": None}
		ready = threading.Event()
		self.root.after(
			0,
			lambda: self._ask_agextend_license_key(decision, ready),
		)
		ready.wait()
		key = decision["key"]
		if key is None:
			return False
		self._activate_agextend_key(base_command, key)
		key = ""
		self.log_status("Licence AgeXtend activee. Demarrage du calcul...")
		return True

	def _ask_agextend_license_key(
		self,
		decision: dict,
		ready: threading.Event,
	) -> None:
		decision["key"] = simpledialog.askstring(
			"Activer AgeXtend",
			"Avant la premiere prediction, entrez la cle AgeXtend "
			"attribuee a ce PC.\n"
			"La cle ne sera ni affichee ni ajoutee aux journaux.",
			show="*",
			parent=self.root,
		)
		ready.set()

	def _run_job(
		self,
		module: str,
		input_path: Path,
	) -> None:
		try:
			if module in ("both", "agextend"):
				if not self._ensure_agextend_license_active():
					self.root.after(
						0,
						self._write_status,
						"Execution annulee : activation AgeXtend non effectuee.",
					)
					return
			if module == "both":
				self.log("Etape 1/3 : controle des SMILES.")
			issues = self._validate_or_cancel(input_path)
			if issues:
				run_status = (
					f"Execution de {module} en cours; "
					f"{len(issues)} SMILES invalide(s) signale(s)."
				)
			else:
				run_status = "Verification terminee : aucun SMILES invalide detecte."

			self.log_status(run_status)
			completion_message = "Execution terminee."
			if module == "both":
				from geroprotection_fusion import build_fusion, threshold_legend

				self.log("Etape 2/3 : ADMET-AI et AgeXtend en parallele.")
				stamp = run_stamp()
				jobs = {}
				with ThreadPoolExecutor(max_workers=2) as executor:
					jobs[
						executor.submit(self._run_admet, input_path, stamp)
					] = "ADMET-AI"
					jobs[
						executor.submit(
							self._run_agextend,
							input_path,
							"geroprotection",
							stamp,
						)
					] = "AgeXtend"
					completed = {}
					errors = []
					for future in as_completed(jobs):
						try:
							completed[jobs[future]] = future.result()
						except ExecutionCancelled:
							self.log(f"{jobs[future]} : interrompu.", "warn")
						except Exception as error:
							errors.append(f"{jobs[future]} : {error}")
				if errors:
					raise RuntimeError(
						"Un ou plusieurs modules ont echoue :\n"
						+ "\n".join(errors)
					)
				if len(completed) < 2:
					raise ExecutionCancelled()
				summary = completed["AgeXtend"]
				admet_output_path = Path(completed["ADMET-AI"])
				geroprotection_csv = Path(summary["files"]["geroprotection"])
				self.log_status("Etape 3/3 : fusion des deux resultats, seuils et classement...")
				fusion_csv = result_file(input_path.stem, "fusion", stamp, "csv")
				fusion_workbook = result_file(input_path.stem, "fusion", stamp, "xlsx")
				self._raise_if_cancelled()
				fusion = build_fusion(
					geroprotection_csv,
					admet_output_path,
					fusion_csv,
					fusion_workbook,
					ADMET_METADATA_PATH,
				)
				journal_file(input_path.stem, "predictions", stamp, "json").write_text(
					json.dumps(
						{
							"csv": str(input_path),
							"smiles_invalides_signales": len(issues),
							"agextend": summary,
							"admet_csv": str(admet_output_path),
							"fusion": fusion,
							"seuils_geroprotection": threshold_legend(),
						},
						indent=2,
						ensure_ascii=False,
					),
					encoding="utf-8",
				)
				for label, count in sorted(fusion["classes"].items()):
					self.log(f"Classement : {label} -> {count} molecule(s)", "done")
				completion_message = (
					"ADMET-AI et AgeXtend termines et fusionnes : "
					f"{summary['predicted']} predictions AgeXtend, "
					f"{fusion['matched']} molecule(s) avec les deux predictions, "
					f"{fusion['ranked']} classee(s). "
					f"CSV fusionne : {Path(fusion['csv']).name} | "
					f"Excel colore : {Path(fusion['workbook']).name}"
				)
				if fusion["agextend_only"]:
					completion_message += (
						f" {fusion['agextend_only']} molecule(s) sans prediction ADMET-AI."
					)
				if fusion["admet_only"]:
					completion_message += (
						f" {fusion['admet_only']} molecule(s) sans prediction AgeXtend."
					)
			elif module == "admet":
				output_path = self._run_admet(input_path)
				completion_message = (
					f"ADMET-AI termine. CSV compatible scripts : {output_path}"
					f" | Excel avec couleurs : {output_path.with_suffix('.xlsx')}"
				)
			elif module == "agextend":
				summary = self._run_agextend(input_path, "geroprotection")
				completion_message = (
					f"AgeXtend termine : {summary['predicted']} predictions, "
					f"{summary['invalid']} SMILES invalides."
				)
			if issues and module in ("admet", "both"):
				completion_message += f" {len(issues)} SMILES invalide(s) signale(s)."
			self.log_status(completion_message)
			self.root.after(
				0,
				lambda message=completion_message: messagebox.showinfo(
					"Predictions terminees",
					message,
					parent=self.root,
				),
			)
		except ExecutionCancelled:
			self.root.after(
				0,
				self._write_status,
				self._cancellation_message("Execution"),
			)
		except Exception as error:
			self._report_error("Erreur d'execution", str(error))
		finally:
			self.root.after(0, self._set_buttons, True)
			self.root.after(0, self.refresh_results)

	def _confirm_invalid_smiles(self, issues: list[SmilesIssue], report_path: Path) -> bool:
		decision = {"continue": False}
		ready = threading.Event()
		self.root.after(
			0,
			lambda: self._show_smiles_validation_dialog(
				issues,
				report_path,
				decision,
				ready,
			),
		)
		ready.wait()
		return decision["continue"]

	def _show_smiles_validation_dialog(
		self,
		issues: list[SmilesIssue],
		report_path: Path,
		decision: dict,
		ready: threading.Event,
	) -> None:
		dialog = Toplevel(self.root)
		dialog.title("Verification des codes SMILES")
		dialog.geometry("1040x560")
		dialog.minsize(760, 420)
		dialog.transient(self.root)
		dialog.configure(bg="#F3F6FA")
		dialog.columnconfigure(0, weight=1)
		dialog.rowconfigure(1, weight=1)

		header = ttk.Frame(dialog, style="Panel.TFrame", padding=(18, 14))
		header.grid(row=0, column=0, sticky="ew", padx=14, pady=(14, 8))
		ttk.Label(
			header,
			text=f"{len(issues)} code(s) SMILES a verifier",
			style="PanelTitle.TLabel",
		).pack(anchor="w")
		ttk.Label(
			header,
			text="Les lignes ci-dessous sont les numeros reels du fichier, en-tete compris. "
			"Vous pouvez annuler ou continuer avec les molecules valides.",
			style="Muted.TLabel",
			wraplength=940,
		).pack(anchor="w", pady=(4, 0))

		table_frame = ttk.Frame(dialog, style="Panel.TFrame", padding=10)
		table_frame.grid(row=1, column=0, sticky="nsew", padx=14, pady=4)
		table_frame.rowconfigure(0, weight=1)
		table_frame.columnconfigure(0, weight=1)
		columns = ("line", "molecule", "smiles", "reason")
		table = ttk.Treeview(table_frame, columns=columns, show="headings")
		for key, label, width in (
			("line", "Ligne CSV", 80),
			("molecule", "Molecule / identifiant", 180),
			("smiles", "SMILES", 360),
			("reason", "Erreur detectee", 300),
		):
			table.heading(key, text=label)
			table.column(key, width=width, minwidth=60, anchor="w", stretch=key in ("smiles", "reason"))
		for issue in issues:
			table.insert(
				"",
				END,
				values=(issue.line, issue.molecule, issue.smiles, issue.reason),
			)
		table.grid(row=0, column=0, sticky="nsew")
		vertical = ttk.Scrollbar(table_frame, orient="vertical", command=table.yview)
		vertical.grid(row=0, column=1, sticky="ns")
		horizontal = ttk.Scrollbar(table_frame, orient="horizontal", command=table.xview)
		horizontal.grid(row=1, column=0, sticky="ew")
		table.configure(yscrollcommand=vertical.set, xscrollcommand=horizontal.set)

		footer = ttk.Frame(dialog, style="App.TFrame", padding=(14, 8, 14, 14))
		footer.grid(row=2, column=0, sticky="ew")
		footer.columnconfigure(0, weight=1)
		ttk.Label(
			footer,
			text=f"Rapport detaille : {report_path}",
			style="Muted.TLabel",
			wraplength=700,
		).grid(row=0, column=0, sticky="w")

		def close_dialog(continue_job: bool) -> None:
			decision["continue"] = continue_job
			ready.set()
			dialog.destroy()

		ttk.Button(
			footer,
			text="Annuler",
			style="Secondary.TButton",
			command=lambda: close_dialog(False),
		).grid(row=0, column=1, padx=(8, 0))
		ttk.Button(
			footer,
			text="Continuer quand meme",
			style="Success.TButton",
			command=lambda: close_dialog(True),
		).grid(row=0, column=2, padx=(8, 0))
		dialog.protocol("WM_DELETE_WINDOW", lambda: close_dialog(False))
		dialog.bind("<Escape>", lambda _event: close_dialog(False))
		dialog.grab_set()
		dialog.wait_window()

	def _run_admet(self, input_path: Path, stamp: str | None = None) -> Path:
		"""Run ADMET-AI, then write its coloured workbook with a raw-data sheet."""
		if not ADMET_PYTHON.is_file() or not ADMET_PREDICT_COMMAND.is_file():
			raise RuntimeError(
				"ADMET-AI n'est pas installe pour ce projet. Lancez "
				f"{ADMET_SETUP_SCRIPT} ou utilisez le bouton d'installation."
			)
		if input_path.suffix.lower() not in (".csv", ".tsv"):
			raise ValueError("ADMET-AI attend un fichier CSV ou TSV avec une colonne SMILES.")

		base = input_path.stem
		stamp = stamp or run_stamp()
		output_path = result_file(base, "admet", stamp, "csv")
		workbook_path = result_file(base, "admet", stamp, "xlsx")
		log_path = journal_file(base, "admet", stamp, "log")
		RESULT_DIR.mkdir(parents=True, exist_ok=True)
		LOG_DIR.mkdir(parents=True, exist_ok=True)
		self.log("ADMET-AI : demarrage des predictions...")
		started = time.monotonic()
		temporary_input = None
		try:
			with tempfile.NamedTemporaryFile(
				mode="wb",
				prefix=f"{base}_admet_input_",
				suffix=".csv",
				dir=str(LOG_DIR),
				delete=False,
			) as temporary_file:
				temporary_input = Path(temporary_file.name)
			write_normalized_admet_input(input_path, temporary_input)
			process = self._stream_process(
				[
					str(ADMET_PREDICT_COMMAND),
					"--data_path",
					str(temporary_input),
					"--save_path",
					str(output_path),
					"--smiles_column",
					"smiles",
				],
				log_path,
				"ADMET-AI",
				cwd=str(ADMET_ROOT),
			)
		finally:
			if temporary_input is not None:
				temporary_input.unlink(missing_ok=True)
		if process.returncode != 0:
			log_text = log_path.read_text(encoding="utf-8", errors="replace")
			details = "\n".join(log_text.splitlines()[-25:])
			raise RuntimeError(
				f"ADMET-AI a echoue (code {process.returncode}). "
				f"Journal : {log_path}\n{details}"
			)
		if not output_path.is_file():
			raise RuntimeError(
				f"ADMET-AI n'a pas produit le fichier attendu. Journal : {log_path}"
			)
		self.log(
			f"ADMET-AI : predictions terminees en {time.monotonic() - started:.0f} s. "
			"Mise en forme du classeur...",
			"done",
		)
		self._raise_if_cancelled()
		from admet_excel import create_colored_workbook

		notices = create_colored_workbook(
			output_path,
			workbook_path,
			ADMET_METADATA_PATH,
			include_percentiles=False,
		)
		if notices:
			with log_path.open("a", encoding="utf-8") as log_file:
				log_file.write(
					"\nAvertissements de classement Excel :\n"
					+ "\n".join(f"- {notice}" for notice in notices)
					+ "\n"
				)
			for notice in notices:
				self.log(f"ADMET-AI : {notice}", "warn")
		self.log(
			f"ADMET-AI : classeur ecrit, {workbook_path.name} "
			"(feuilles couleurs + brutes).",
			"done",
		)
		return output_path

	def _run_agextend(
		self,
		input_path: Path,
		mode: str,
		stamp: str | None = None,
	) -> dict:
		"""Run AgeXtend in its own work folder, then publish its CSV and XLSX."""
		if not AGEXTEND_PYTHON.is_file():
			raise RuntimeError(
				"Python AgeXtend est introuvable. Verifiez l'environnement "
				f"AgeXtend : {AGEXTEND_PYTHON}"
			)

		base = input_path.stem
		stamp = stamp or run_stamp()
		# Le pont ecrit ses noms fixes dans un dossier de travail; l'interface
		# publie ensuite les CSV a plat dans Result sous des noms explicites.
		output_dir = LOG_DIR / f"{base}_{mode}_{stamp}"
		output_dir.mkdir(parents=True, exist_ok=True)
		RESULT_DIR.mkdir(parents=True, exist_ok=True)
		bridge = SOURCE_DIR / "agextend_bridge.py"
		log_path = output_dir / "execution.log"
		command = [
			str(AGEXTEND_PYTHON),
			str(bridge),
			"--input",
			str(input_path),
			"--agextend-root",
			str(AGEXTEND_ROOT),
			"--output-dir",
			str(output_dir),
			"--mode",
			mode,
		]
		label = (
			"AgeXtend resultats complets" if mode == "full" else "AgeXtend geroprotection"
		)
		self.log(f"{label} : demarrage (signatures puis predictions)...")
		started = time.monotonic()
		process = self._stream_process(
			command,
			log_path,
			label,
			cwd=str(AGEXTEND_ROOT),
		)
		if process.returncode != 0:
			log_text = log_path.read_text(encoding="utf-8", errors="replace")
			details = "\n".join(log_text.splitlines()[-25:])
			raise RuntimeError(
				f"AgeXtend a echoue (code {process.returncode}). "
				f"Journal : {log_path}\n{details}"
			)
		summary_path = output_dir / "run_summary.json"
		if not summary_path.is_file():
			raise RuntimeError(
				f"AgeXtend n'a pas produit le bilan attendu. Journal : {log_path}"
			)
		self._raise_if_cancelled()
		summary = json.loads(summary_path.read_text(encoding="utf-8"))
		summary["work_dir"] = str(output_dir)
		summary["files"] = self._publish_agextend_results(output_dir, base, stamp)
		self.log(
			f"{label} : termine en {time.monotonic() - started:.0f} s "
			f"({summary['predicted']} prediction(s), "
			f"{summary['class_1']} classee(s) anti-aging, "
			f"{summary.get('hallmarks', 0)} avec les 9 hallmarks, "
			f"{summary['invalid']} SMILES invalide(s)).",
			"done",
		)
		return summary

	def _publish_agextend_results(
		self,
		work_dir: Path,
		base: str,
		stamp: str,
	) -> dict:
		"""Move AgeXtend's CSVs into Result and add the coloured workbook."""
		from geroprotection_fusion import build_geroprotection_workbook

		published = {}
		for source in sorted(work_dir.glob("*.csv")):
			destination = result_file(base, source.stem, stamp, "csv")
			shutil.move(str(source), str(destination))
			published[source.stem] = str(destination)
			self.log(f"AgeXtend : {destination.name} ecrit.", "done")

		main_csv = published.get("geroprotection")
		if main_csv is not None:
			workbook_path = result_file(base, "geroprotection", stamp, "xlsx")
			build_geroprotection_workbook(Path(main_csv), workbook_path)
			published["geroprotection_workbook"] = str(workbook_path)
			self.log(
				f"AgeXtend : classeur colore {workbook_path.name} ecrit.",
				"done",
			)
		self._flatten_work_dir(work_dir)
		return published

	def _flatten_work_dir(self, work_dir: Path) -> None:
		"""Move a module's technical files beside the other logs, then drop the folder."""
		for source in sorted(work_dir.glob("*")):
			if source.is_dir():
				continue
			destination = LOG_DIR / f"{work_dir.name}{source.suffix}"
			if source.name != "execution.log":
				destination = LOG_DIR / f"{work_dir.name}_{source.name}"
			source.replace(destination)
		try:
			work_dir.rmdir()
		except OSError:
			self.log(
				f"Dossier de travail non vide, conserve : {work_dir}",
				"warn",
			)

	def _set_buttons(self, enabled: bool) -> None:
		state = "normal" if enabled else "disabled"
		if not enabled:
			# Nouvelle execution : on repart d'une demande d'arret vierge.
			self.cancel_event.clear()
		self.stop_button.configure(state="disabled" if enabled else "normal")
		for button in (
			self.admet_button,
			self.convert_button,
			self.pipeline_button,
			self.install_admet_button,
			self.agextend_button,
			self.both_button,
			self.install_agextend_button,
			self.activate_agextend_button,
		):
			button.configure(state=state)
		if enabled:
			self.progress.stop()
			self.progress.pack_forget()
		elif not self.progress_visible:
			self.progress_visible = True
			self.progress.pack(side=RIGHT, padx=(12, 0))
			self.progress.start(12)
		if enabled:
			self.progress_visible = False

	def open_results_folder(self) -> None:
		os.startfile(RESULT_DIR)

	def open_log_folder(self) -> None:
		os.startfile(LOG_DIR)

	def _open_from_list(self, listbox: Listbox) -> None:
		selection = listbox.curselection()
		if not selection:
			return
		target = RESULT_DIR / listbox.get(selection[0])
		if target.is_file():
			os.startfile(target)
		else:
			self._write_status(f"Fichier introuvable : {target.name}", "warn")
			self.refresh_results()


if __name__ == "__main__":
	application = Tk()
	ProjectInterface(application)
	application.mainloop()
 
