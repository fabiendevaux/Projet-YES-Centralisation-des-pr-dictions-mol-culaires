# Installer et transmettre Projet YES (Windows 64 bits)

Le projet s'installe de la meme facon qu'il arrive par un clone Git ou par une
copie complete du dossier. La difference ne porte que sur l'origine des
dependances.

## Les deux modes d'installation

`INSTALLATION_PROJET_YES.bat` regarde si le dossier `offline_wheels` contient
les paquets Python.

| | Mode hors ligne | Mode en ligne |
| --- | --- | --- |
| Quand | Copie complete du dossier (ZIP, cle USB) | Clone Git |
| `offline_wheels` | Contient les 149 paquets, 828 Mo | Ne contient que les listes de versions |
| Internet | Inutile | Necessaire |
| Duree | 5 a 10 minutes | 15 a 25 minutes |

Les deux modes installent **exactement les memes versions** : les fichiers
`offline_requirements_*.txt` les figent, et ils sont toujours presents.

Les paquets Python ne sont pas suivis par Git parce que trois d'entre eux
depassent la limite de 100 Mo par fichier de GitHub.

## Installation

1. Recuperez le projet, par un clone ou en decompressant l'archive a un
   emplacement local, par exemple `C:\ProjetYES`, sans deplacer ni supprimer
   les sous-dossiers.
2. Double-cliquez sur `INSTALLATION_PROJET_YES.bat`.
3. Double-cliquez ensuite sur `LANCER_PROJET_YES.bat` pour ouvrir l'interface.

L'installateur enchaine six etapes, en s'arretant a la premiere qui echoue
plutot que de continuer avec un environnement incomplet :

1. verification du contenu du dossier, et choix du mode ;
2. Python 3.12 64 bits, pour ADMET-AI ;
3. Python 3.8 64 bits, pour AgeXtend ;
4. Open Babel, installe dans le sous-dossier `OpenBabel` du projet ;
5. environnement et dependances AgeXtend ;
6. environnement et dependances ADMET-AI.

Tout s'installe **pour l'utilisateur courant** : aucun droit administrateur
n'est demande. Les versions de Python deja presentes sont detectees et
reutilisees, et l'installateur peut etre relance sans risque : les
environnements existants sont conserves.

Si Python ou Open Babel manquent et que le dossier `installateurs` est vide,
l'installateur telecharge les installateurs officiels :

- Python, depuis `python.org` ;
- Open Babel, depuis son depot de publication GitHub.

Prevoyez environ 10 Go d'espace libre.

Le journal complet est ecrit dans `Journaux\installation.log`. C'est le fichier
a transmettre en cas de probleme.

### Licence AgeXtend

L'activation est propre a chaque ordinateur. A la premiere prediction de
geroprotection, l'interface demande la cle attribuee a ce poste. Chaque
personne utilise la sienne. La cle n'est jamais dans le depot : le fichier
`license.lic` est exclu par `.gitignore`.

## Ce que le depot Git contient, et ce qu'il ne contient pas

Suivi par Git :

- le code du projet (`Interface`), la documentation (`docs`), les deux `.bat` ;
- les sources d'ADMET-AI, ses metadonnees d'endpoints et sa licence ;
- le moteur AgeXtend et ses 28 modeles ;
- les deux listes de versions figees.

Exclu, et recree ou retelecharge a l'installation :

| Element | Poids | Origine apres un clone |
| --- | --- | --- |
| Environnements `.venv` | 4 Go | Crees par l'installateur |
| Paquets Python (`offline_wheels`) | 828 Mo | PyPI |
| Modeles Signaturizer | 537 Mo | TensorFlow Hub, au premier calcul |
| Poids des modeles ADMET-AI | 13 Mo | Inclus dans le paquet `admet_ai` |
| Installateurs `.exe` | 90 Mo | python.org et depot Open Babel |
| Licence AgeXtend | - | Saisie dans l'interface |
| Bases, resultats, journaux | - | Propres a chaque utilisateur |

## Transmettre une copie complete, sans Git

Pour une installation sans Internet, par cle USB ou ZIP :

1. Partez de votre dossier de travail, qui contient `offline_wheels` au
   complet.
2. Deposez les trois installateurs dans `installateurs\` : Python 3.12 64 bits,
   Python 3.8.10 64 bits et Open Babel 3.1.1 64 bits. Le fichier
   `installateurs\LISEZ-MOI.txt` donne les noms attendus.
3. Verifiez que les 25 modeles Signaturizer sont dans
   `Module\AgeXtendRuntime\signaturizer_models`.
4. Supprimez `Module\AgeXtendRuntime\AgeXtend\license.lic` s'il existe : ce
   fichier contient votre activation.
5. Videz `Bdd\`, `Result\` et `Journaux\` de vos donnees personnelles.
6. Supprimez les deux dossiers `.venv` : ils contiennent des chemins absolus
   propres a votre ordinateur, l'installateur les recree, et leur suppression
   allege l'archive de 4 Go.

Compressez ensuite le dossier complet en ZIP.

## En cas de probleme

- **Python introuvable** : verifiez la connexion Internet, ou placez les
  installateurs 64 bits dans `installateurs\`. Pour voir les versions que
  Windows connait, ouvrez un terminal et tapez `py -0p`.
- **Telechargement des dependances interrompu** : relancez l'installateur. Il
  reprend ce qui manque.
- **Avertissement Windows a l'ouverture du `.bat`** : Windows signale les
  fichiers arrives par Internet. Verifiez l'origine, puis autorisez
  l'execution.
- **L'installation s'interrompt** : gardez la fenetre ouverte, et transmettez
  le message affiche ainsi que `Journaux\installation.log`.
- **Open Babel non detecte dans l'interface** : l'interface cherche
  `obabel.exe` dans la variable `OBABEL_EXE`, dans le `PATH`, dans le
  sous-dossier `OpenBabel` du projet, puis dans `C:\Program Files\OpenBabel-*`.
  Relancer l'installateur suffit normalement a le replacer.
- **Un calcul AgeXtend reclame un telechargement** : les 25 modeles
  Signaturizer sont lus depuis le cache TensorFlow Hub, situe par defaut dans
  le dossier temporaire de Windows. Si un nettoyage de disque l'a vide, le
  premier calcul les retelecharge (environ 537 Mo).

Pour le detail de l'interface, des formats d'entree et des resultats, voir
`GUIDE_FONCTIONNEMENT.md`.
