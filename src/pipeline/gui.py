"""Interface graphique (tkinter) : chaque etape lancable independamment.

Corrections par rapport a la version precedente :
  - plus de os.startfile (Windows uniquement) : ouverture multiplateforme ;
  - les etapes Open Babel et fusion existent enfin dans l'interface ;
  - le journal s'affiche dans la fenetre au lieu de disparaitre ;
  - les erreurs d'environnement sont affichees avec leur solution ;
  - bouton Diagnostic et case "mode simulation" pour travailler sans licence ;
  - les travaux tournent dans un thread et ne gelent plus la fenetre.
"""

from __future__ import annotations

import platform
import queue
import shutil
import socket
import subprocess
import sys
import threading
import time
import traceback
from pathlib import Path
from typing import Dict, List, Optional

from .config import Config, load_config
from .doctor import format_report, run_doctor
from .envs import resolve_env
from .errors import PipelineError
from .logging_setup import get_logger
from .pipeline import new_run_id, process_file
from .steps import ingest

log = get_logger(__name__)

# Active la licence puis relit son statut : Predictor.license(cle) se contente
# d'afficher un message et ne renvoie rien, alors que Predictor.license() sans
# argument renvoie 'GO' ou 'STOP'. Seul ce second appel permet de conclure.
_CODE_LICENCE = (
    "import sys\n"
    "from AgeXtend import Predictor\n"
    "Predictor.license(sys.argv[1])\n"
    "print('RESULTAT:' + str(Predictor.license()))\n"
)

STEP_LABELS = [
    ("openbabel", "1. Open Babel -> .smi canonique"),
    ("csv", "2. Normalisation -> .csv"),
    ("agextend", "3. AgeXtend (geroprotecteurs)"),
    ("admet", "4. ADMET-AI (toutes predictions)"),
    ("merge", "5. Fusion -> results/"),
]

# --------------------------------------------------------------------- style --
# Palette unique : toute couleur de l'interface sort de ce dictionnaire, pour
# qu'un changement de theme se fasse en un seul endroit.
PALETTE = {
    "fond": "#f4f5f7",          # fond general de la fenetre
    "surface": "#ffffff",       # interieur des cadres
    "bordure": "#d8dbe0",
    "texte": "#1d1f24",
    "texte_faible": "#6b7280",  # sous-titres, en-tetes de groupe
    "primaire": "#2e7d32",      # bouton Executer
    "primaire_survol": "#388e3c",
    "primaire_presse": "#1b5e20",
    "primaire_inactif": "#a8bfa9",
    "secondaire": "#e8eaed",    # boutons ordinaires
    "secondaire_survol": "#dadde2",
    "secondaire_presse": "#c9ccd2",
    "selection": "#d7e8d8",     # ligne selectionnee dans une liste
    "entete": "#eef0f3",        # fond des lignes d'en-tete de groupe
    "journal": "#fbfbfc",
    "erreur": "#c62828",
    "succes": "#2e7d32",
    "attention": "#ef6c00",
}


def _polices() -> Dict[str, str]:
    """Familles de polices disponibles selon la plateforme.

    tkinter ne substitue pas silencieusement une famille absente : il retombe
    sur une police systeme generique, souvent beaucoup moins lisible. On choisit
    donc explicitement par plateforme.
    """
    system = platform.system()
    if system == "Windows":
        return {"ui": "Segoe UI", "mono": "Consolas"}
    if system == "Darwin":
        return {"ui": "Helvetica Neue", "mono": "Menlo"}
    return {"ui": "DejaVu Sans", "mono": "DejaVu Sans Mono"}


def _tag_journal(ligne: str) -> str:
    """Nom du tag de couleur a appliquer a une ligne du journal.

    Choix volontairement lexical : le journal recoit du texte deja formate,
    venant aussi bien de la pipeline que du rapport de diagnostic, et il n'y a
    pas de canal structure pour transporter une severite.
    """
    nu = ligne.strip()
    if not nu:
        return ""
    if nu.startswith("["):                     # lignes du rapport doctor
        if "ECHEC" in nu[:14]:
            return "erreur"
        if "ATTENTION" in nu[:14]:
            return "attention"
        if "OK" in nu[:14]:
            return "succes"
        return "titre"                         # etapes "[3/5] AgeXtend : ..."
    if nu.startswith(("ERREUR", "ECHEC", "! ", "Cle refusee")):
        return "erreur"
    if nu.startswith(("OK ->", "OK -", "Licence AgeXtend activee", "Tout est pret")):
        return "succes"
    if nu.startswith("MODE SIMULATION"):
        return "attention"
    if nu.startswith("---"):
        return "titre"
    if ligne.startswith("  "):                 # details indentes
        return "detail"
    return ""


def open_in_file_manager(path: Path) -> None:
    """Ouvre un fichier ou dossier avec l'application systeme, sur les 3 OS."""
    system = platform.system()
    try:
        if system == "Windows":
            import os

            os.startfile(str(path))  # type: ignore[attr-defined]
        elif system == "Darwin":
            subprocess.Popen(["open", str(path)])
        else:
            subprocess.Popen(["xdg-open", str(path)])
    except (OSError, AttributeError) as error:
        log.warning("Ouverture impossible (%s) : %s", path, error)


def launch(config: Optional[Config] = None) -> None:
    """Point d'entree de l'interface."""
    try:
        import tkinter as tk
        from tkinter import filedialog, messagebox, ttk
    except ModuleNotFoundError as error:
        print(
            "L'interface graphique necessite tkinter, absent de cet interpreteur "
            f"({error}).\n"
            "  Debian/Ubuntu : sudo apt install python3-tk\n"
            "  macOS (brew)  : brew install python-tk\n"
            "  Windows       : reinstallez Python en cochant 'tcl/tk'\n"
            "La ligne de commande reste disponible : python run.py all",
            file=sys.stderr,
        )
        return

    config = config or load_config()
    config.ensure_dirs()
    app = _App(tk, ttk, filedialog, messagebox, config)
    app.run()


class _App:
    """Fenetre principale. Les widgets tkinter sont injectes pour que ce
    module reste importable meme sans tkinter installe."""

    def __init__(self, tk, ttk, filedialog, messagebox, config: Config) -> None:
        self.tk = tk
        self.ttk = ttk
        self.filedialog = filedialog
        self.messagebox = messagebox
        self.config = config
        self.messages: "queue.Queue[str]" = queue.Queue()
        self.busy = False
        self.debut: Optional[float] = None
        self.polices = _polices()

        self.root = tk.Tk()
        self.root.title(f"projet_yes - pipeline geroprotecteurs ({self.config.root.name})")
        self.root.geometry("1040x700")
        self.root.minsize(880, 600)

        self.selected: List[Path] = []
        self.step_vars = {key: tk.BooleanVar(value=True) for key, _ in STEP_LABELS}
        self.mock_var = tk.BooleanVar(value=self.config.mock)
        self.force_var = tk.BooleanVar(value=False)
        self.status = tk.StringVar(value="Pret.")

        self._build()
        self.refresh_inputs()
        self.refresh_results()
        self._pump()

    # ------------------------------------------------------------- style --
    def _style(self) -> None:
        """Applique la palette a tous les widgets ttk.

        Le theme par defaut sous Windows ('vista') fait dessiner les boutons par
        le systeme : toute couleur qu'on leur donne est ignoree, sans erreur ni
        avertissement. 'clam' est dessine par Tk lui-meme, donc entierement
        configurable. C'est la raison du changement de theme, pas une preference
        esthetique.
        """
        ttk = self.ttk
        p, f = PALETTE, self.polices
        style = ttk.Style(self.root)
        try:
            style.theme_use("clam")
        except Exception:                       # Tk compile sans clam : on garde
            log.warning("Theme 'clam' indisponible : style par defaut conserve.")
            return

        self.root.configure(background=p["fond"])

        # --- conteneurs et textes ---
        style.configure(".", background=p["fond"], foreground=p["texte"],
                        font=(f["ui"], 9))
        style.configure("TFrame", background=p["fond"])
        # Un conteneur place DANS un cadre titre doit prendre la couleur de
        # surface, sinon ses marges dessinent un rectangle plus sombre.
        style.configure("Carte.TFrame", background=p["surface"])
        style.configure("TSeparator", background=p["bordure"])
        style.configure("TLabel", background=p["fond"], foreground=p["texte"])
        style.configure("Titre.TLabel", font=(f["ui"], 18, "bold"))
        style.configure("SousTitre.TLabel", foreground=p["texte_faible"],
                        font=(f["ui"], 9))
        style.configure("Statut.TLabel", background=p["entete"],
                        foreground=p["texte_faible"], font=(f["ui"], 9))

        # --- cadres titres ---
        style.configure("TLabelframe", background=p["surface"],
                        bordercolor=p["bordure"], relief="solid", borderwidth=1)
        style.configure("TLabelframe.Label", background=p["surface"],
                        foreground=p["texte_faible"], font=(f["ui"], 9, "bold"))

        # --- cases a cocher ---
        # indicatorcolor ne vaut que pour l'etat 'selected' : sans le map, la
        # case cochee reste blanche et on ne distingue plus coche de decoche.
        style.configure("TCheckbutton", background=p["surface"],
                        foreground=p["texte"], focuscolor=p["surface"],
                        indicatorbackground=p["surface"],
                        indicatorforeground=p["primaire"], padding=(0, 3))
        style.map("TCheckbutton",
                  background=[("active", p["surface"])],
                  indicatorbackground=[("selected", p["primaire"]),
                                       ("active", p["entete"])],
                  indicatorforeground=[("selected", p["surface"])])

        # --- boutons secondaires (le defaut) ---
        style.configure("TButton", background=p["secondaire"],
                        foreground=p["texte"], bordercolor=p["bordure"],
                        focuscolor=p["secondaire"], relief="flat",
                        borderwidth=1, padding=(12, 6), font=(f["ui"], 9))
        style.map("TButton",
                  background=[("disabled", p["entete"]),
                              ("pressed", p["secondaire_presse"]),
                              ("active", p["secondaire_survol"])],
                  foreground=[("disabled", p["texte_faible"])],
                  relief=[("pressed", "flat"), ("active", "flat")])

        # --- bouton primaire : une seule action domine l'interface ---
        style.configure("Primaire.TButton", background=p["primaire"],
                        foreground="#ffffff", bordercolor=p["primaire"],
                        focuscolor=p["primaire"], relief="flat",
                        borderwidth=1, padding=(16, 7), font=(f["ui"], 10, "bold"))
        style.map("Primaire.TButton",
                  background=[("disabled", p["primaire_inactif"]),
                              ("pressed", p["primaire_presse"]),
                              ("active", p["primaire_survol"])],
                  bordercolor=[("disabled", p["primaire_inactif"])],
                  foreground=[("disabled", "#f0f0f0")])

        # --- ascenseurs ---
        style.configure("TScrollbar", background=p["secondaire"],
                        troughcolor=p["journal"], bordercolor=p["bordure"],
                        arrowcolor=p["texte_faible"], relief="flat")
        style.map("TScrollbar",
                  background=[("active", p["secondaire_survol"])])

    def _style_liste(self, widget) -> None:
        """Couleurs d'une Listbox (widget tk classique, hors portee de ttk)."""
        p, f = PALETTE, self.polices
        widget.configure(
            background=p["surface"], foreground=p["texte"],
            selectbackground=p["selection"], selectforeground=p["texte"],
            font=(f["ui"], 9), relief="flat", borderwidth=0,
            highlightthickness=1, highlightbackground=p["bordure"],
            highlightcolor=p["bordure"], activestyle="none",
        )

    # ---------------------------------------------------------------- UI --
    def _build(self) -> None:
        tk, ttk = self.tk, self.ttk
        p, f = PALETTE, self.polices
        self._style()

        header = ttk.Frame(self.root, padding=(16, 12, 16, 10))
        header.pack(fill=tk.X)
        ttk.Label(header, text="projet_yes", style="Titre.TLabel").pack(anchor="w")
        ttk.Label(
            header,
            text="Open Babel -> SMILES canonique -> CSV -> AgeXtend + ADMET-AI -> CSV fusionne",
            style="SousTitre.TLabel",
        ).pack(anchor="w")

        body = ttk.Frame(self.root, padding=(16, 0))
        body.pack(fill=tk.BOTH, expand=True)

        # colonne gauche : bases
        left = ttk.Labelframe(body, text="Bases disponibles", padding=8)
        left.pack(side=tk.LEFT, fill=tk.Y)
        self.input_list = tk.Listbox(left, width=42, height=16, selectmode=tk.EXTENDED,
                                     exportselection=False)
        self._style_liste(self.input_list)
        self.input_list.pack(fill=tk.Y, expand=True)
        self.input_list.bind("<<ListboxSelect>>", self._on_select)
        for text, command in (
            ("Actualiser", self.refresh_inputs),
            ("Importer pour Open Babel...", self.add_structures),
            ("Importer un CSV...", self.add_csv),
            ("Ouvrir bdd/input", lambda: open_in_file_manager(self.config.input_dir)),
        ):
            ttk.Button(left, text=text, command=command).pack(fill=tk.X, pady=3)

        # colonne droite
        right = ttk.Frame(body)
        right.pack(side=tk.LEFT, fill=tk.BOTH, expand=True, padx=(12, 0))

        steps = ttk.Labelframe(right, text="Etapes a executer", padding=10)
        steps.pack(fill=tk.X)
        for key, label in STEP_LABELS:
            ttk.Checkbutton(steps, text=label, variable=self.step_vars[key]).pack(anchor="w")
        ttk.Separator(steps, orient="horizontal").pack(fill=tk.X, pady=8)
        options = ttk.Frame(steps, style="Carte.TFrame")
        options.pack(fill=tk.X)
        for texte, variable in (
            ("Mode simulation (sans licence ni modeles)", self.mock_var),
            ("Forcer le recalcul", self.force_var),
        ):
            ttk.Checkbutton(options, text=texte, variable=variable).pack(anchor="w")

        actions = ttk.Frame(right)
        actions.pack(fill=tk.X, pady=10)
        self.run_button = ttk.Button(actions, text="Executer les etapes cochees",
                                     style="Primaire.TButton", command=self.start_run)
        self.run_button.pack(side=tk.LEFT)
        for text, command in (
            ("Ajouter une licence AgeXtend", self.add_license),
            ("Formats Open Babel", self.show_formats),
            ("Ouvrir results/",
             lambda: open_in_file_manager(self.config.result_dir)),
            ("Diagnostic", self.start_doctor),
        ):
            ttk.Button(actions, text=text, command=command).pack(side=tk.LEFT, padx=(6, 0))

        middle = ttk.Frame(right)
        middle.pack(fill=tk.BOTH, expand=True)

        results = ttk.Labelframe(middle, text="Resultats fusionnes (results/)", padding=8)
        results.pack(side=tk.LEFT, fill=tk.BOTH, expand=True)
        self.result_list = tk.Listbox(results, height=7, exportselection=False)
        self._style_liste(self.result_list)
        self.result_list.pack(fill=tk.BOTH, expand=True)
        self.result_list.bind("<Double-Button-1>", self.open_selected_result)
        ttk.Button(results, text="Actualiser",
                   command=self.refresh_results).pack(fill=tk.X, pady=(6, 0))

        journal = ttk.Labelframe(right, text="Journal", padding=8)
        journal.pack(fill=tk.BOTH, expand=True, pady=(10, 0))
        self.console = tk.Text(
            journal, height=12, wrap="word",
            background=p["journal"], foreground=p["texte"],
            insertbackground=p["texte"], selectbackground=p["selection"],
            selectforeground=p["texte"], font=(f["mono"], 9),
            relief="flat", borderwidth=0, highlightthickness=1,
            highlightbackground=p["bordure"], highlightcolor=p["bordure"],
            padx=8, pady=6, spacing1=1,
        )
        self.console.pack(side=tk.LEFT, fill=tk.BOTH, expand=True)
        # Severite par couleur : le journal melange progression, avertissements
        # et echecs, et une erreur noyee dans 200 lignes de tqdm passe inapercue.
        self.console.tag_configure("erreur", foreground=p["erreur"])
        self.console.tag_configure("attention", foreground=p["attention"])
        self.console.tag_configure("succes", foreground=p["succes"])
        self.console.tag_configure("titre", foreground=p["texte"],
                                   font=(f["mono"], 9, "bold"))
        self.console.tag_configure("detail", foreground=p["texte_faible"])
        scroll = ttk.Scrollbar(journal, orient="vertical", command=self.console.yview)
        scroll.pack(side=tk.RIGHT, fill=tk.Y)
        self.console.configure(yscrollcommand=scroll.set, state="disabled")

        ttk.Label(self.root, textvariable=self.status, style="Statut.TLabel",
                  anchor="w", padding=(12, 6)).pack(fill=tk.X, side=tk.BOTTOM)

    # ------------------------------------------------------------ helpers --
    def say(self, message: str) -> None:
        self.messages.put(message)

    def _pump(self) -> None:
        """Vide la file de messages dans le journal (thread principal only)."""
        try:
            while True:
                message = self.messages.get_nowait()
                self.console.configure(state="normal")
                # Ligne par ligne, et non d'un bloc : un message peut en
                # contenir plusieurs (rapport doctor), de severites differentes.
                for ligne in message.rstrip().splitlines() or [""]:
                    self.console.insert("end", ligne + "\n", _tag_journal(ligne))
                self.console.see("end")
                self.console.configure(state="disabled")
        except queue.Empty:
            pass
        # Compteur de temps : un predicteur peut rester silencieux plusieurs
        # minutes, et une barre d'etat figee ressemble a un plantage.
        if self.busy and self.debut is not None:
            ecoule = int(time.monotonic() - self.debut)
            self.status.set(
                f"Execution en cours... {ecoule // 60:02d}:{ecoule % 60:02d}"
            )
        self.root.after(120, self._pump)

    def _set_busy(self, busy: bool) -> None:
        self.busy = busy
        self.debut = time.monotonic() if busy else None
        self.run_button.configure(state="disabled" if busy else "normal")

    # -------------------------------------------------------------- lists --
    def refresh_inputs(self) -> None:
        """Liste des bases, groupee par etape de la chaine.

        Les trois dossiers de bdd/ sont trois etats successifs d'une meme
        molecule, pas trois rangements arbitraires : la source brute, le .smi
        canonique produit par Open Babel, puis le CSV normalise. Les melanger
        casserait la reprise (resume), qui compare la date d'une source a
        celle de son derive, et ferait relire par la chaine ce qu'elle vient
        d'ecrire.

        Les en-tetes occupent une ligne de la liste : self.entries recoit None
        en face, pour que les indices restent alignes sur la selection.
        """
        self.input_list.delete(0, "end")
        self.entries: List[Optional[Path]] = []

        groupes = (
            ("1. AVANT OPEN BABEL", list(ingest.list_inputs(self.config)),
             self.config.input_dir),
            ("2. SORTIE OPEN BABEL (.smi canoniques)",
             sorted(self.config.smi_dir.glob("*.smi")), self.config.smi_dir),
            ("3. CSV NORMALISES (prets pour les predicteurs)",
             sorted(self.config.csv_dir.glob("*.csv")), self.config.csv_dir),
        )

        total = 0
        for titre, fichiers, racine in groupes:
            if self.entries:                       # separateur entre groupes
                self.entries.append(None)
                self.input_list.insert("end", "")
            self.entries.append(None)
            self.input_list.insert("end", f"  {titre}  ({len(fichiers)})")
            self.input_list.itemconfigure(
                "end", foreground=PALETTE["texte_faible"],
                background=PALETTE["entete"],
                selectbackground=PALETTE["entete"],
                selectforeground=PALETTE["texte_faible"],
            )
            for path in sorted(fichiers, key=lambda p: (p.suffix.lower(), p.name.lower())):
                self.entries.append(path)
                type_ = path.suffix.lower().lstrip(".") or "?"
                try:
                    nom = str(path.relative_to(racine))
                except ValueError:
                    nom = path.name
                self.input_list.insert("end", f"   [{type_}] {nom}")
                total += 1

        if not total:
            self.status.set(f"Aucune base : deposez un fichier dans {self.config.input_dir}")
        else:
            self.status.set(f"{total} base(s) disponible(s).")

    def refresh_results(self) -> None:
        self.result_list.delete(0, "end")
        self.result_paths: List[Path] = sorted(
            (p for p in self.config.result_dir.glob("*.csv") if p.is_file()),
            key=lambda item: item.stat().st_mtime, reverse=True,
        )
        for path in self.result_paths:
            self.result_list.insert("end", path.name)

    def _on_select(self, _event=None) -> None:
        # Les en-tetes et separateurs valent None : cliquer dessus ne
        # selectionne aucun fichier.
        self.selected = [
            path for index in self.input_list.curselection()
            if (path := self.entries[index]) is not None
        ]
        if self.selected:
            self.status.set(f"{len(self.selected)} base(s) selectionnee(s).")

    def add_structures(self) -> None:
        """Fichiers de structures -> bdd/input/, donc par l'etape Open Babel.

        Tout ce qui entre ici sera converti en SMILES canonique Open Babel,
        la seule forme qu'AgeXtend accepte. Y compris un .smi : rien ne dit
        qu'un .smi venu d'ailleurs (RDKit, export de base) suit la meme
        convention d'ecriture, et la fusion finale joint sur la chaine SMILES.
        """
        self._import_files(
            titre="Importer des structures (passeront par Open Babel)",
            filetypes=[("Fichiers lus par Open Babel",
                        "*.sdf *.mol *.mol2 *.pdb *.xyz *.smi *.cml *.cif *.inchi"),
                       ("Tous les fichiers", "*.*")],
            destination=self.config.input_dir,
        )

    def add_csv(self) -> None:
        """Tableaux de SMILES -> bdd/csv/, en sautant Open Babel.

        Ces fichiers n'ont pas de structure 3D a convertir. L'etape 2 les
        recanonise elle-meme avant de les livrer aux predicteurs.
        """
        self._import_files(
            titre="Importer un tableau de SMILES (CSV / TSV / XLSX)",
            filetypes=[("Tableaux", "*.csv *.tsv *.xlsx"),
                       ("Tous les fichiers", "*.*")],
            destination=self.config.csv_dir,
        )

    def _import_files(self, titre: str, filetypes: list, destination: Path) -> None:
        chosen = self.filedialog.askopenfilenames(title=titre, filetypes=filetypes)
        if not chosen:
            return
        destination.mkdir(parents=True, exist_ok=True)
        for name in chosen:
            source = Path(name)
            cible = destination / source.name
            if cible.exists() and not self.messagebox.askyesno(
                "Fichier deja present",
                f"{source.name} existe deja dans {destination.name}/.\n"
                "Le remplacer ?",
            ):
                self.say(f"Ignore (deja present) : {source.name}")
                continue
            try:
                shutil.copy2(source, cible)
                self.say(f"Importe dans {destination.name}/ : {cible.name}")
            except OSError as error:
                self.messagebox.showerror("Import impossible", str(error))
        self.refresh_inputs()

    def open_selected_result(self, _event=None) -> None:
        selection = self.result_list.curselection()
        if selection:
            open_in_file_manager(self.result_paths[selection[0]])

    # --------------------------------------------------------------- jobs --
    def show_formats(self) -> None:
        def work() -> None:
            try:
                formats = sorted(ingest.readable_formats(self.config))
                self.say(f"{len(formats)} formats lus par Open Babel :")
                for index in range(0, len(formats), 12):
                    self.say("  " + "  ".join(formats[index:index + 12]))
            except PipelineError as error:
                self.say(f"ERREUR : {error}")

        threading.Thread(target=work, daemon=True).start()

    def start_doctor(self) -> None:
        def work() -> None:
            self.say(format_report(run_doctor(self.config), self.config))

        self.say("Diagnostic en cours...")
        threading.Thread(target=work, daemon=True).start()

    # ------------------------------------------------------------ licence --
    def add_license(self) -> None:
        """Demande la cle AgeXtend, la valide, puis l'enregistre.

        La cle est derivee du NOM DE LA MACHINE : il n'en existe qu'une seule
        par poste, valable pour tous ses utilisateurs. Elle est validee avant
        d'etre ecrite, pour echouer ici plutot qu'au milieu de l'etape 3.
        """
        from tkinter import simpledialog

        machine = socket.gethostname()
        cle = simpledialog.askstring(
            "Licence AgeXtend",
            "La cle AgeXtend est liee au NOM DE LA MACHINE, pas a "
            "l'utilisateur :\n"
            f"une seule cle est valable sur ce poste ({machine}), la meme "
            "pour tout le monde.\n\n"
            "Demande de cle : https://forms.gle/y1sCpSGEAML8XWGGA\n\n"
            "Cle pour ce poste :",
            parent=self.root,
        )
        if cle is None or not cle.strip():
            return
        cle = cle.strip()

        def work() -> None:
            try:
                env = resolve_env(self.config, "agextend")
            except PipelineError as error:
                self.say(f"ERREUR : {error}")
                return
            self.say(f"Validation de la cle sur le poste {machine}...")
            try:
                # subprocess direct plutot que envs.run_command : celui-ci
                # journalise la commande complete, donc la cle, en clair.
                done = subprocess.run(
                    [str(env.python), "-c", _CODE_LICENCE, cle],
                    capture_output=True, text=True, encoding="utf-8",
                    errors="replace", timeout=600,
                )
            except (OSError, subprocess.SubprocessError) as error:
                self.say(f"ERREUR : validation impossible ({error})")
                return

            sortie = (done.stdout or "") + (done.stderr or "")
            if "RESULTAT:GO" not in sortie:
                self.say("Cle refusee : elle n'est pas valable pour ce poste.")
                self.say(f"  Verifiez qu'elle a bien ete demandee pour {machine}.")
                for ligne in sortie.strip().splitlines()[-5:]:
                    self.say(f"  {ligne}")
                return

            try:
                chemin = self._write_secret(cle)
            except OSError as error:
                self.say(f"Cle valide, mais enregistrement impossible : {error}")
                return
            self.say(f"Licence AgeXtend activee. Cle enregistree dans {chemin}.")
            self.say("L'etape 3 (AgeXtend) est desormais utilisable.")

        threading.Thread(target=work, daemon=True).start()

    def _write_secret(self, cle: str) -> Path:
        """Ecrit la cle dans config/secrets.toml sans perdre le reste."""
        chemin = self.config.root / "config" / "secrets.toml"
        donnees: dict = {}
        if chemin.is_file():
            try:
                import tomllib

                donnees = tomllib.loads(chemin.read_text(encoding="utf-8"))
            except Exception:
                # Fichier illisible : on le conserve plutot que de l'ecraser.
                secours = chemin.with_suffix(".toml.bak")
                chemin.replace(secours)
                self.say(f"secrets.toml illisible, conserve sous {secours.name}.")
        donnees.setdefault("agextend", {})["license_key"] = cle

        lignes: List[str] = []
        for section, valeurs in donnees.items():
            if not isinstance(valeurs, dict):
                continue
            lignes.append(f"[{section}]")
            for nom, valeur in valeurs.items():
                if isinstance(valeur, bool):
                    lignes.append(f"{nom} = {str(valeur).lower()}")
                elif isinstance(valeur, (int, float)):
                    lignes.append(f"{nom} = {valeur}")
                else:
                    echappe = str(valeur).replace("\\", "\\\\").replace('"', '\\"')
                    lignes.append(f'{nom} = "{echappe}"')
            lignes.append("")

        chemin.parent.mkdir(parents=True, exist_ok=True)
        chemin.write_text("\n".join(lignes), encoding="utf-8")
        return chemin

    def start_run(self) -> None:
        if self.busy:
            return
        steps = [key for key, _ in STEP_LABELS if self.step_vars[key].get()]
        if not steps:
            self.messagebox.showwarning("Aucune etape", "Cochez au moins une etape.")
            return
        sources = list(self.selected)
        if not sources:
            # self.entries contient des None pour les en-tetes de groupe.
            sources = [path for path in self.entries if path is not None]
            if not sources:
                self.messagebox.showwarning(
                    "Aucune base",
                    f"Deposez un fichier dans {self.config.input_dir} puis Actualiser.",
                )
                return
            self.say(f"Aucune selection : traitement des {len(sources)} base(s).")

        mock = bool(self.mock_var.get())
        force = bool(self.force_var.get())
        self._set_busy(True)
        self.status.set("Execution en cours...")
        threading.Thread(target=self._work, args=(sources, steps, mock, force),
                         daemon=True).start()

    def _work(self, sources: List[Path], steps: List[str], mock: bool, force: bool) -> None:
        run_id = new_run_id()
        succeeded = 0
        if mock:
            self.say("MODE SIMULATION : les predictions ne sont pas reelles.")
        for source in sources:
            self.say(f"--- {source.name} ---")
            try:
                outcome = process_file(self.config, source, run_id, steps=steps,
                                       force=force, mock=mock, reporter=self.say)
                for error in outcome.errors:
                    self.say(f"  ! {error}")
                if outcome.merged:
                    self.say(f"  OK -> {outcome.merged.name}")
                    succeeded += 1
                elif not outcome.errors:
                    self.say("  Etapes terminees (pas de fusion demandee).")
                    succeeded += 1
            except PipelineError as error:
                self.say(f"  ECHEC : {error}")
            except Exception:
                self.say("  ECHEC inattendu :\n" + traceback.format_exc())

        self.root.after(0, self._finish, succeeded, len(sources))

    def _finish(self, succeeded: int, total: int) -> None:
        self._set_busy(False)
        self.refresh_results()
        self.status.set(f"Termine : {succeeded}/{total} base(s) traitee(s).")

    def run(self) -> None:
        self.root.mainloop()
