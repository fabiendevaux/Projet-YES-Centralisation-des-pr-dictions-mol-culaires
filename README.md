# Projet YES

Interface Windows qui centralise les predictions moleculaires de deux moteurs
et fusionne leurs resultats dans un seul tableau classe :

- **ADMET-AI** : absorption, distribution, metabolisme, excretion, toxicite.
- **AgeXtend** : potentiel de geroprotection (statut et probabilite anti-aging).
- **Open Babel** : convertit un fichier de structure (.mol, .sdf, .pdb, .cif...)
  en SMILES canoniques, pour pouvoir partir d'autre chose qu'un CSV.

Les resultats sont des predictions informatiques. Ce ne sont ni des mesures
experimentales ni un avis medical.

---

## Demarrage en deux etapes

```
git clone <url-du-depot>
```

1. **Installer** : double-cliquez sur `INSTALLATION_PROJET_YES.bat`.
   Tout s'installe pour l'utilisateur courant, sans droit administrateur :
   Python 3.12, Python 3.8, Open Babel et les dependances des deux moteurs.
   Ce qui manque est telecharge depuis les sites officiels, il faut donc une
   connexion Internet. Comptez une vingtaine de minutes et environ 10 Go
   d'espace libre.
2. **Lancer** : double-cliquez sur `LANCER_PROJET_YES.bat`.

L'installateur peut etre relance sans risque : il detecte ce qui est deja en
place et ne refait que ce qui manque.

A la premiere prediction AgeXtend, l'interface demande votre cle de licence.
Elle est propre a chaque ordinateur et n'est jamais incluse dans le dossier
transmis.

Detail de l'installation et resolution des problemes :
[docs/INSTALLATION.md](docs/INSTALLATION.md).

---

## Contenu du dossier

A la racine, seuls ce README et les deux `.bat`. Tout le reste est range dans
des dossiers.

| Element | Role |
| --- | --- |
| `INSTALLATION_PROJET_YES.bat` | Installe tout. A executer une seule fois. |
| `LANCER_PROJET_YES.bat` | Ouvre l'interface. A executer a chaque usage. |
| `docs/` | Documentation : fonctionnement, installation, notes AgeXtend. |
| `Interface/` | **Le dossier source** : tout le code du projet, fenetre comprise. |
| `Module/` | **Les deux moteurs**, et rien d'autre : `AgeXtendRuntime/` et `admet_ai-main/`. |
| `offline_wheels/` | Les paquets Python des deux moteurs, pour une installation sans Internet. |
| `installateurs/` | Les installateurs Python et Open Babel a deposer avant transmission (voir le fichier `LISEZ-MOI.txt` du dossier). |
| `Bdd/` | Vos fichiers d'entree. `Bdd/Conversions/` recoit les CSV produits par Open Babel. |
| `Result/` | Toutes les sorties, a plat, en `.csv` et `.xlsx` uniquement. |
| `Journaux/` | Journaux techniques `.log` et bilans `.json`. C'est ici qu'on cherche quand un calcul echoue. |

### Le dossier source : `Interface`

| Fichier | Role |
| --- | --- |
| `Interface.py` | La fenetre principale et toute la logique d'enchainement. C'est le point d'entree. |
| `smiles_validation.py` | Reconnait la colonne SMILES, detecte le separateur, verifie chaque molecule avec RDKit. |
| `structure_conversion.py` | Trouve `obabel.exe`, convertit un fichier de structure en SMILES canoniques puis en CSV. |
| `agextend_bridge.py` | Lance AgeXtend dans son environnement Python 3.8 et met ses sorties au format attendu. |
| `admet_excel.py` | Range les colonnes ADMET-AI par famille et construit le classeur colore. |
| `geroprotection_fusion.py` | Associe les deux resultats, applique les seuils, classe les molecules, ecrit le CSV et le classeur fusionnes. |
| `distribution_builder.py` | Prepare un dossier de partage. Actuellement appele par aucun bouton. |

### Les moteurs : `Module`

| Dossier | Role |
| --- | --- |
| `AgeXtendRuntime/` | Le moteur AgeXtend : son package, ses modeles, ses 25 modeles Signaturizer, son Signaturizer embarque et son environnement Python 3.8. |
| `admet_ai-main/` | Les sources, les poids et les metadonnees d'ADMET-AI, avec son environnement Python 3.12. |

Les deux moteurs sont du code tiers, separe du notre : `Interface` contient ce
que nous ecrivons, `Module` ce que nous integrons.

---

## Comment ca marche, en bref

L'interface ne recalcule rien elle-meme : elle verifie les entrees, lance le
bon programme, range les sorties et les affiche.

```
fichier de structure            fichier CSV / TSV / TXT / SMI
      |                                      |
      v                                      |
 Open Babel  --->  CSV de SMILES canoniques  |
                             |               |
                             +-------+-------+
                                     |
                       verification RDKit des SMILES
                                     |
                    +----------------+----------------+
                    |                                 |
               AgeXtend                          ADMET-AI
          (Python 3.8, TensorFlow)         (Python 3.12, PyTorch)
                    |                                 |
                    +----------------+----------------+
                                     |
                        fusion sur la colonne SMILES
                     seuils, couleurs, classement final
                                     |
                      Result\<base>_fusion_<horodatage>.xlsx
```

Les deux moteurs tournent **en parallele** : ils lisent le meme fichier et ne
dependent pas l'un de l'autre. Ils vivent dans deux environnements Python
separes, car TensorFlow pour AgeXtend et PyTorch pour ADMET-AI ne peuvent pas
cohabiter dans la meme installation.

Ordre de grandeur mesure : une centaine de molecules prennent une cinquantaine
de secondes du debut a la fin. Le temps depend bien plus du chargement des
modeles que du nombre de molecules.

Le detail complet (chaque bouton, chaque format d'entree, chaque colonne de
sortie, les seuils de classement) est dans
[docs/GUIDE_FONCTIONNEMENT.md](docs/GUIDE_FONCTIONNEMENT.md).

---

## Avant de transmettre le dossier

- Deposez les trois installateurs dans `installateurs/` (voir son `LISEZ-MOI.txt`).
- Videz `Bdd/`, `Result/` et `Journaux/` de vos donnees personnelles.
- Ne transmettez jamais une copie dont la licence AgeXtend est deja activee :
  le fichier `Module/AgeXtendRuntime/AgeXtend/license.lic` est propre a votre
  ordinateur et ne doit pas circuler.
