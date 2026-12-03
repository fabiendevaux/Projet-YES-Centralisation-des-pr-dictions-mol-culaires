#!/usr/bin/env bash
# Cree les environnements Python du projet (Linux / macOS).
#
#   ./scripts/setup_envs.sh            # tout
#   ./scripts/setup_envs.sh agextend   # un seul
#   ./scripts/setup_envs.sh --conda    # via conda au lieu de venv
#
# Le script n'ecrase jamais un environnement existant : supprimez le dossier
# envs/<nom> pour le reconstruire.

set -uo pipefail

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
cd "$ROOT"

USE_CONDA=0
TARGETS=()
for arg in "$@"; do
  case "$arg" in
    --conda) USE_CONDA=1 ;;
    agextend|admet|core) TARGETS+=("$arg") ;;
    -h|--help) sed -n '2,12p' "$0"; exit 0 ;;
    *) echo "Argument inconnu : $arg"; exit 1 ;;
  esac
done
[ ${#TARGETS[@]} -eq 0 ] && TARGETS=(agextend admet)

say()  { printf '\n=== %s\n' "$*"; }
warn() { printf '  ATTENTION : %s\n' "$*" >&2; }

find_python() {  # find_python 3.8
  local want="$1"
  for candidate in "python$want" "python3" "python"; do
    if command -v "$candidate" >/dev/null 2>&1; then
      if "$candidate" -c "import sys;raise SystemExit(0 if sys.version_info[:2]==tuple(int(x) for x in '$want'.split('.')) else 1)" 2>/dev/null; then
        command -v "$candidate"; return 0
      fi
    fi
  done
  return 1
}

setup_venv() {  # setup_venv nom version
  local name="$1" version="$2" root="envs/$1"
  say "Environnement '$name' (Python $version)"
  if [ -x "$root/bin/python" ]; then
    echo "  deja present : $root"
  else
    local py
    if ! py="$(find_python "$version")"; then
      warn "Python $version introuvable."
      warn "Installez-le (pyenv install $version.x, apt install python$version-venv,"
      warn "brew install python@$version) ou utilisez : ./scripts/setup_envs.sh --conda"
      return 1
    fi
    echo "  interpreteur : $py"
    "$py" -m venv "$root" || { warn "Creation du venv impossible."; return 1; }
  fi
  "$root/bin/python" -m pip install --upgrade pip setuptools wheel >/dev/null || \
    warn "Mise a jour de pip impossible (reseau ?)."
  if ! "$root/bin/python" -m pip install -r "envs/requirements-$name.txt"; then
    warn "Installation des dependances de '$name' incomplete."
    return 1
  fi
  if [ "$name" = "agextend" ]; then
    echo "  installation du paquet AgeXtend (TestPyPI)"
    "$root/bin/python" -m pip install -i https://test.pypi.org/simple/ AgeXtend || \
      warn "AgeXtend non installe. La licence exige le paquet pip : reessayez, ou
    repliez-vous sur modules/agextend/src/codes (sans licence => --mock)."
  fi
  echo "  OK : $root"
}

setup_conda() {  # setup_conda nom
  local name="$1" file="envs/environment-$1.yml"
  say "Environnement conda pour '$name'"
  local tool=""
  for candidate in mamba conda micromamba; do
    command -v "$candidate" >/dev/null 2>&1 && { tool="$candidate"; break; }
  done
  [ -z "$tool" ] && { warn "ni conda ni mamba dans le PATH."; return 1; }
  "$tool" env create -f "$file" || warn "Creation conda incomplete pour '$name'."
  echo "  Pensez a passer [environments.$name].kind = \"conda\" dans config/config.toml"
}

check_openbabel() {
  say "Open Babel"
  if command -v obabel >/dev/null 2>&1; then
    echo "  OK : $(command -v obabel) ($(obabel -V 2>&1 | head -1))"
  else
    warn "obabel absent. Installez-le :"
    warn "  conda install -c conda-forge openbabel | apt install openbabel | brew install open-babel"
  fi
}

failures=0
for target in "${TARGETS[@]}"; do
  if [ "$USE_CONDA" -eq 1 ]; then
    setup_conda "$target" || failures=$((failures+1))
  else
    case "$target" in
      agextend) setup_venv agextend 3.8  || failures=$((failures+1)) ;;
      admet)    setup_venv admet    3.11 || failures=$((failures+1)) ;;
      core)     echo "L'environnement core est l'interpreteur courant (Python 3.11+ requis)." ;;
    esac
  fi
done
check_openbabel

say "Verification finale"
python3 run.py doctor || true

if [ "$failures" -gt 0 ]; then
  printf '\n%s environnement(s) incomplet(s). La pipeline reste testable :\n' "$failures"
  printf '  python3 run.py all --mock\n'
  exit 1
fi
printf '\nTout est installe. Essayez : python3 run.py all\n'
