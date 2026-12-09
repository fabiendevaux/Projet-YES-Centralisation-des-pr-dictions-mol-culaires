# Guide de fonctionnement de Projet YES

Ce guide decrit le detail de l'interface : chaque bouton, chaque format
d'entree, chaque fichier de sortie. Pour une presentation d'ensemble et le
contenu du dossier, voir le `README.md` a la racine. Pour l'installation, voir
`INSTALLATION.md` dans ce meme dossier.

## 1. Vue d'ensemble

Projet YES est une interface Windows locale qui lance deux outils de
prediction distincts :

- **ADMET-AI** estime des proprietes d'absorption, distribution, metabolisme,
  excretion et toxicite a partir de SMILES.
- **AgeXtend** estime le potentiel de geroprotection.

Un troisieme outil, **Open Babel**, prepare les entrees : il convertit un
fichier de structure (MOL, SDF, MOL2, PDB, CIF, XYZ, InChI...) en SMILES
canoniques.

L'interface ne remplace pas ces outils et ne recalcule pas leurs algorithmes :
elle verifie les entrees, lance le programme approprie, range les fichiers de
sortie et affiche leur emplacement. Les resultats sont des predictions
informatiques, pas des mesures experimentales ni un avis medical.

## 2. Fichiers et environnements

### Organisation du dossier

- `README.md` et les deux `.bat` sont les seuls fichiers de la racine.
- `Interface` : **le dossier source**. Tout le code du projet s'y trouve, y
  compris `Interface.py`, la fenetre principale : selection des bases,
  lancement des calculs, journal d'execution et consultation des resultats.
- `Module` : **les deux moteurs**, et rien d'autre. `AgeXtendRuntime` et
  `admet_ai-main` y sont cote a cote, chacun avec son environnement Python.
  C'est du code tiers : nous l'integrons, nous ne l'ecrivons pas.
- `docs` : ce guide, `INSTALLATION.md`, `AGEXTEND.md` et `archives`.
- `Bdd` : fichiers d'entree proposes dans la liste de l'interface.
- `Bdd\Conversions` : CSV de SMILES canoniques produits par Open Babel et
  journal de conversion. Le `.smi` intermediaire est supprime apres l'ecriture
  du CSV, pour que la liste des bases ne contienne que des CSV. Ces CSV sont
  reutilisables sans reconvertir.
- `Result` : toutes les sorties, a plat dans un seul dossier, et uniquement au
  format `.csv` et `.xlsx`. Aucun sous-dossier.
- `Journaux` : fichiers techniques (journaux `.log`, bilans `.json`, et
  `installation.log` ecrit par l'installateur). Ils sont separes des resultats
  pour que `Result` reste lisible.
- `offline_wheels` : les deux fichiers de versions figees
  (`offline_requirements_agextend_py38.txt` et
  `offline_requirements_admet_py312.txt`), et, dans une copie complete, les
  paquets Python des deux moteurs. Ces paquets pesent 828 Mo et ne sont pas
  suivis par Git : s'ils sont absents, l'installateur telecharge les memes
  versions depuis Internet.
- `installateurs` : les installateurs Python et Open Babel a deposer avant
  transmission.

### Le code du projet

- `Interface\smiles_validation.py` : detection des colonnes SMILES et validation
  chimique avec RDKit.
- `Interface\structure_conversion.py` : recherche d'Open Babel, conversion d'un
  fichier de structure en SMILES canoniques puis en CSV, et liste des formats
  que l'Open Babel installe sait lire.
- `Interface\agextend_bridge.py` : adaptation des entrees et des sorties
  AgeXtend a l'interface.
- `Interface\admet_excel.py` : organisation des colonnes ADMET-AI et creation du
  classeur colore.
- `Interface\geroprotection_fusion.py` : fusion AgeXtend + ADMET-AI, bandeau de
  familles, seuils de couleur, classement par potentiel de geroprotection.
- `Interface\distribution_builder.py` : preparation d'un dossier de partage.
  Ce module n'est actuellement appele par aucun bouton de l'interface.

### Les moteurs

- `Module\AgeXtendRuntime\AgeXtend` : package AgeXtend et modeles pre-entraines.
- `Module\AgeXtendRuntime\vendor\signaturizer` : version Signaturizer embarquee.
- `Module\AgeXtendRuntime\signaturizer_models` : copie locale des 25 modeles
  Signaturizer utilises pour transformer les SMILES en signatures.
- `Module\admet_ai-main\admet_ai` : code ADMET-AI, metadonnees d'endpoints,
  donnees et fichiers de modeles.

Les deux environnements sont volontairement isoles :

- AgeXtend : Python 3.8 x64, dans `Module\AgeXtendRuntime\.venv`.
- ADMET-AI : Python 3.12 x64, dans `Module\admet_ai-main\.venv`.

Cette separation evite de melanger TensorFlow et Signaturizer avec PyTorch,
Chemprop et RDKit : ces piles n'acceptent pas les memes versions de Python ni
les memes versions de NumPy. L'installateur cree ces environnements dans le
dossier du projet. Il ne copie pas les `.venv` de l'expediteur, qui
contiennent des chemins absolus propres a son ordinateur.

Open Babel reste un programme externe : il n'est pas installe dans ces
environnements. L'interface cherche `obabel.exe`, dans l'ordre, dans la
variable d'environnement `OBABEL_EXE`, dans le `PATH`, dans le sous-dossier
`OpenBabel` du projet cree par l'installateur, puis dans
`C:\Program Files\OpenBabel-*`. La version detectee est affichee sous la liste
des bases ; `non detecte` signale qu'il faut le reinstaller.

Versions de reference actuellement validees : AgeXtend sous Python 3.8.10,
TensorFlow 2.12.0, pandas 1.4.3 et Signaturizer 1.1.11 ; ADMET-AI 2.0.1 sous
Python 3.12.9, Chemprop 2.3.1 et PyTorch 2.15.0 CPU. AgeXtend ne porte pas de
numero de version : son code source est embarque tel quel dans
`Module\AgeXtendRuntime`.

## 3. Boutons de l'interface

### Bases de donnees (panneau de gauche)

- **Actualiser** : relit le contenu de `Bdd`.
- **Ajouter une base...** : copie un fichier choisi depuis l'ordinateur dans
  `Bdd`, puis actualise la liste.
- **Importer un fichier non .csv** : convertit un fichier de structure en
  SMILES canoniques, ecrit le CSV dans `Bdd\Conversions`, puis le selectionne
  comme base courante. Aucune prediction n'est lancee. La boite de dialogue
  propose **tous les formats que l'Open Babel installe sait lire** : le filtre
  principal est construit en interrogeant `obabel -L formats read`, soit environ
  148 extensions.
- Selectionner un nom dans la liste definit la base utilisee par le prochain
  calcul.

### ADMET-AI

- **Lancer ADMET-AI** : lance `admet_predict.exe` dans l'environnement
  Python 3.12 et enregistre le CSV, le journal et le classeur `.xlsx`.
- **Installer ADMET-AI pour ce PC** : relance `INSTALLATION_PROJET_YES.bat` si
  l'environnement n'est pas encore installe. Ce bouton n'apparait que dans ce
  cas.

Le classeur est toujours produit, sans case a cocher. Il contient deux
feuilles :

- `ADMET-AI` : les colonnes connues, rangees et colorees selon les seuils, sans
  les colonnes de percentiles.
- `Resultats bruts` : le CSV tel qu'ADMET-AI l'a produit, toutes colonnes
  comprises y compris les percentiles, dans l'ordre d'origine et sans couleur.

Les deux feuilles contiennent les memes valeurs : la premiere sert a la
lecture, la seconde a la reprise des donnees.

Le classeur ADMET-AI regroupe les colonnes connues dans l'ordre SMILES et
identifiants, A (Absorption), D (Distribution), M (Metabolism), E (Excretion),
T (Toxicity), proprietes physicochimiques, alertes structurelles, puis colonnes
additionnelles. Les colonnes non classees sont conservees et signalees. Les
criteres connus suivent l'ordre defini dans `Interface\admet_excel.py`.

Les cellules ADMET reconnues comme des probabilites normalisees sont colorees
vert sous 0,5 et rouge a partir de 0,5 ; les valeurs restent visibles et
numeriques. Le critere LD50_Zhu suit son propre seuil, sans zone neutre :
vert a partir de +2,3, rouge en dessous. Les
identifiants, SMILES, textes et valeurs d'autres echelles ne sont pas colores
arbitrairement.

### AgeXtend

- **Lancer la geroprotection** : produit le statut et la probabilite
  anti-aging, **plus les neuf hallmarks du vieillissement**.
- **Activer ma licence AgeXtend** : demande la cle personnelle au premier
  usage ou permet de verifier l'activation. La cle n'est jamais incluse dans le
  dossier transmis.
- **Installer AgeXtend pour ce PC** : relance l'installateur si l'environnement
  manque.

Les boutons **Lancer ADMET-AI** et **Lancer la geroprotection** sont ancres en
bas de leur carte pour rester alignes malgre des descriptions de hauteurs
differentes.

AgeXtend est lance comme un processus Python distinct par
`Interface\agextend_bridge.py`. Le pont charge le package situe dans
`Module\AgeXtendRuntime`, verifie que sa licence est active, puis appelle le
predictor. Le helper `predict_smiles.py` prepare les 25 modeles Signaturizer
dans le cache d'execution.

Le tableau principal recoit un CSV et un classeur `.xlsx` colore selon les
seuils de geroprotection, classe du plus prometteur au moins prometteur, avec
sa feuille `Resultats bruts`. Le CSV n'est ni trie ni modifie : il reste le
releve fidele de ce qu'AgeXtend a produit, et le classeur en est la vue de
lecture.

#### Les neuf hallmarks du vieillissement

Au-dela du score de geroprotection, AgeXtend predit l'action de la molecule sur
les neuf hallmarks du vieillissement. Chacun donne deux colonnes :
`Hallmark_<code>_Statut` (0 ou 1) et `Hallmark_<code>_Prob` (la probabilite
associee).

| Code | Hallmark |
| --- | --- |
| AIC | Communication intercellulaire alteree |
| CS | Senescence cellulaire |
| DNS | Dereglement de la detection des nutriments |
| EA | Alterations epigenetiques |
| GI | Instabilite genomique |
| LP | Perte de proteostasie |
| MD | Dysfonction mitochondriale |
| SCE | Epuisement des cellules souches |
| TA | Attrition des telomeres |

Ces dix-huit colonnes forment leur propre bandeau dans les classeurs, a la
suite des colonnes de geroprotection.

**Une limite a connaitre.** AgeXtend ne calcule les hallmarks que pour les
molecules que son modele anti-aging classe positives (`Anti_Aging_Status` a 1).
Pour les molecules classees negatives, ces colonnes restent vides : ce n'est
pas une erreur de l'interface, c'est le fonctionnement du modele. Le bilan
`run_summary.json` indique, sous la cle `hallmarks`, le nombre de molecules
pour lesquelles ils ont ete obtenus.

### Commandes communes

- **Lancer les predictions ADMET-AI et geroprotection** : lance les deux
  calculs sur la meme base, en parallele, **puis fusionne leurs resultats**.
  La sortie est donc la meme que celle de la chaine complete, sans l'etape de
  conversion. Le journal annonce les trois etapes (modules, puis fusion).
- **Lancer les predictions avec un fichier non .csv** : demande un fichier de
  structure, puis enchaine conversion, verification, les deux modules et la
  fusion, en quatre etapes annoncees dans le journal.
- **Ouvrir le dossier Result** : ouvre le dossier de sorties dans
  l'explorateur.
- Double-cliquer sur un fichier de resultat : l'ouvre avec l'application
  Windows associee.

### Resultats disponibles

La zone des resultats est divisee en deux listes, une par format :

- **Donnees .csv** : les valeurs brutes, pour les scripts et les reprises de
  donnees.
- **Classeurs .xlsx** : les couleurs et le classement, pour la lecture.

Chaque liste est triee du plus recent au plus ancien. Un double-clic ouvre le
fichier. Les fichiers temporaires d'Excel (`~$...`) ne sont pas affiches. Le
bouton **Actualiser** de cette zone relit `Result`.

### Journal d'execution

Le journal montre l'avancement en cours, chaque ligne horodatee : conversion
Open Babel, numero d'etape, demarrage et fin de chaque module avec sa duree,
fusion, classement obtenu, avertissements et erreurs.

Pendant un calcul long, le journal affiche aussi les **etapes intermediaires**
remontees par les modules : lecture du fichier, nombre de SMILES valides et
invalides, chargement des modeles, numero du lot en cours, generation des
signatures, predictions, ecriture du CSV. Les barres de progression des
moteurs sont reaffichees au plus une fois toutes les quatre secondes, et une
ligne de vie apparait toutes les soixante secondes pendant les phases
silencieuses. La totalite de la sortie des modules reste dans les fichiers de
`Journaux`.

Trois boutons se trouvent dans son titre :

- **Arreter l'execution** : interrompt le calcul **immediatement**. Les
  commandes externes en cours (ADMET-AI, AgeXtend, Open Babel) sont tuees avec
  leur arborescence de processus, et les etapes internes s'arretent au premier
  controle. Seule une ecriture de classeur deja commencee se termine, ce qui
  prend une a deux secondes. Le bouton n'est actif que pendant un calcul.
- **Ouvrir les journaux** : ouvre le dossier `Journaux`.
- **Vider** : efface les lignes affichees. Le journal est aussi vide au
  demarrage de chaque calcul. Il n'est pas enregistre sur le disque.

## 4. Fichiers d'entree

Les formats proposes par l'interface pour les bases sont CSV, TSV, TXT, SMI,
XLSX et XLS. Utilisez une ligne par molecule. Les fichiers de structure
(MOL, SDF, MOL2, PDB...) passent d'abord par la conversion Open Babel, qui
produit un CSV utilisable ensuite comme n'importe quelle autre base.

### CSV et TSV

- Une ligne d'en-tete est requise.
- Une colonne doit s'appeler `smiles`, `canonical_smiles` ou `smile` (sans
  distinction de casse).
- Les autres colonnes, par exemple un nom ou un identifiant, peuvent etre
  conservees dans le fichier d'entree. Les SMILES ne doivent pas etre remplaces
  par des noms de molecules.
- ADMET-AI accepte CSV et TSV. Le separateur est detecte ; une copie temporaire
  conserve les donnees et remplace seulement le nom de la colonne SMILES par
  `smiles`, nom attendu par la commande ADMET-AI. Les valeurs de SMILES ne sont
  jamais modifiees : c'est ce qui permet a la fusion de retrouver chaque
  molecule.

### TXT et SMI

Un SMILES par ligne. Les lignes vides et les lignes commencant par `#` sont
ignorees.

### Excel

AgeXtend accepte XLSX et XLS avec une colonne SMILES reconnue. ADMET-AI dans
cette interface attend CSV ou TSV ; exportez donc d'abord la feuille en CSV ou
TSV pour ce module.

### Validation des molecules

Avant le calcul, les SMILES des fichiers CSV, TSV, TXT et SMI sont controles
avec RDKit. Les lignes invalides sont presentees avec leur numero, leur
identifiant eventuel et la raison detectee. L'utilisateur peut annuler ou
continuer. Un rapport `<base>_smiles_invalides_<horodatage>.csv` est ecrit dans
`Result`. La validation prealable des classeurs Excel n'est pas activee.

Si vous choisissez de continuer malgre des SMILES invalides, AgeXtend les
signale dans sa colonne `Erreur`, et ADMET-AI conserve la ligne en laissant ses
valeurs vides.

Le SMILES doit decrire une structure chimique interpretable. AgeXtend
recommande des SMILES canoniques. Pour une base deja au format CSV, TSV, TXT ou
SMI, l'interface verifie la validite mais ne canonicalise pas les valeurs : les
SMILES sont transmis tels quels. La canonicalisation est faite par Open Babel,
soit par le bouton d'import, soit a l'etape 2 de la chaine complete.

## 5. Comment les calculs sont executes

### ADMET-AI

1. L'interface verifie que l'entree est un CSV ou TSV avec une colonne SMILES.
2. Elle cree un CSV temporaire dans `Journaux` et lance `admet_predict.exe`
   avec les options d'entree, de sortie et de colonne.
3. ADMET-AI lit la structure moleculaire et applique ses modeles Chemprop
   pre-entraines aux endpoints ADMET.
4. Le CSV de predictions est conserve, et `admet_excel.py` construit le
   classeur organise et colore a partir des metadonnees locales des endpoints.
5. Le fichier temporaire est supprime ; le journal de calcul reste disponible.

Les poids ADMET-AI sont ceux du paquet installe, dans
`Module\admet_ai-main\.venv\Lib\site-packages\admet_ai\resources\models` :
ils arrivent avec le paquet et ne sont pas suivis par Git. Les definitions et
unites d'endpoints, elles, sont lues dans les sources, a
`Module\admet_ai-main\admet_ai\resources\data\admet.csv`. Le classeur ne
recalcule pas les predictions et ne change pas les valeurs du CSV.

Une entree d'une seule molecule est traitee correctement : le CSV de sortie
contient bien sa ligne.

### AgeXtend

1. Le pont lit les SMILES depuis la colonne reconnue ou depuis les lignes d'un
   fichier TXT/SMI.
2. RDKit ecarte du calcul les SMILES invalides et conserve une erreur pour ces
   lignes dans la sortie principale.
3. Signaturizer transforme les molecules valides en signatures a l'aide des
   modeles pre-entraines A1 a E5.
4. Le modele anti-aging produit le statut et la probabilite de geroprotection,
   puis les neuf modeles de hallmark s'appliquent aux molecules classees
   positives.
5. Le pont enregistre le CSV, le bilan JSON et le journal.

Les molecules sont traitees par lots (100 par defaut). Chaque lot recharge les
25 modeles de signature : c'est ce chargement, et non le nombre de molecules,
qui determine la duree du calcul.

### Chaine complete : conversion, predictions et fusion

1. **Choix du fichier.** La boite de dialogue propose tous les formats lus par
   l'Open Babel installe.
2. **Conversion en SMILES canoniques.** `obabel` est lance avec le format de
   sortie `can` et ecrit un `.smi` temporaire. La sortie du programme est
   conservee dans `<nom>_openbabel.log`.
3. **Passage en CSV.** Le `.smi` devient `Bdd\Conversions\<nom>_canonique.csv`
   avec les colonnes `smiles` et `molecule`. Le nom vient du titre present dans
   le fichier source ; a defaut, l'interface numerote les molecules. Les SMILES
   canoniques en double sont retires, car la fusion associe les deux fichiers
   de resultats par leur SMILES, qui doit rester unique. Le CSV devient la base
   selectionnee et les SMILES sont verifies avec RDKit. Le `.smi` est ensuite
   supprime.
4. **AgeXtend et ADMET-AI en parallele.** Les deux modules lisent le meme
   fichier et ne dependent pas l'un de l'autre. Chacun ecrit d'abord ses
   propres sorties. La duree de l'etape est celle du plus lent des deux,
   AgeXtend en pratique.
5. **Fusion, couleurs et classement.** Les deux fichiers de resultats sont
   associes par leur SMILES, puis tries de la probabilite de geroprotection la
   plus forte a la plus faible.

Le classement utilise la probabilite anti-aging d'AgeXtend et ces seuils :

| Classe | Probabilite |
| --- | --- |
| 1 - Geroprotection tres probable | a partir de 0,90 |
| 2 - Geroprotection probable | de 0,75 a 0,90 exclu |
| 3 - Geroprotection possible | de 0,50 a 0,75 exclu |
| 4 - Geroprotection peu probable | de 0,25 a 0,50 exclu |
| 5 - Geroprotection improbable | en dessous de 0,25 |
| 6 - Non evaluee | aucune probabilite exploitable |

Les seuils sont definis dans `GEROPROTECTION_THRESHOLDS`, au debut de
`Interface\geroprotection_fusion.py`, et peuvent y etre ajustes.

La fusion produit deux fichiers dans `Result` :

- `<base>_fusion_<horodatage>.csv` : toutes les valeurs, avec les colonnes
  `Rang_Geroprotection`, `Classe_Geroprotection` et `Statut_ADMET` ajoutees en
  tete.
- `<base>_fusion_<horodatage>.xlsx` : la version coloree, avec une feuille
  `Fusion geroprotection` et une feuille `Resultats bruts` sans couleur. Un CSV
  ne peut pas porter de couleurs : le classement y est donc lisible par ses
  colonnes de rang et de classe, et les couleurs se trouvent dans le classeur.

Un `<base>_predictions_<horodatage>.json` est ecrit dans `Journaux` avec les
chemins, les compteurs, le bilan AgeXtend et les seuils utilises.

### Lecture du classeur fusionne

La premiere ligne du classeur est un **bandeau de familles** : les colonnes
sont regroupees et chaque groupe porte sa couleur et son titre fusionne.

| Bandeau | Colonnes regroupees |
| --- | --- |
| Information | rang, classe de geroprotection, SMILES, identifiants |
| Geroprotection | statut et probabilite anti-aging d'AgeXtend |
| Hallmarks du vieillissement | les neuf hallmarks, statut et probabilite |
| Absorption | endpoints d'absorption d'ADMET-AI |
| Distribution | endpoints de distribution |
| Metabolism | endpoints de metabolisme |
| Excretion | endpoints d'excretion |
| Toxicite | endpoints de toxicite |
| Physicochimie | proprietes physicochimiques d'ADMET-AI |
| Alertes structurales | alertes PAINS, BRENK et NIH |

Les en-tetes de colonnes sont sur la deuxieme ligne, le filtre automatique
porte sur cette ligne, et les volets sont figes en `A3` : les deux lignes de
titre restent visibles au defilement, sans trait de separation parasite au
milieu du tableau.

Dans le classeur, les colonnes de rang, de classe et de probabilite prennent la
couleur de la classe, du vert au rouge. Les colonnes ADMET-AI gardent les
couleurs et les seuils decrits plus haut, sans recalcul. Les molecules qui
n'ont qu'un seul des deux resultats sont conservees, signalees dans
`Statut_ADMET` et comptees dans le message final.

### Organisation des resultats

Tous les resultats sont reunis a plat dans `Result`, sans sous-dossier, et
uniquement en `.csv` et `.xlsx` :

    <base>_<etape>_<horodatage>.<csv|xlsx>

- `<base>_admet_<horodatage>.csv` et `.xlsx` : ADMET-AI.
- `<base>_geroprotection_<horodatage>.csv` et `.xlsx` : AgeXtend.
- `<base>_fusion_<horodatage>.csv` et `.xlsx` : resultats fusionnes.
- `<base>_smiles_invalides_<horodatage>.csv` : rapport de validation.

Les fichiers d'une meme execution partagent le meme horodatage : un tri par nom
les regroupe. Une nouvelle execution ajoute ses fichiers sans rien remplacer.

Les fichiers techniques vont dans `Journaux` : `<base>_<etape>_<horodatage>.log`
pour les journaux de calcul, `.json` pour les bilans. C'est la qu'il faut
chercher quand un calcul echoue.

## 6. Duree des calculs

Durees mesurees sur un PC de bureau, deux moteurs en parallele :

| Molecules | Duree de la chaine complete |
| --- | --- |
| 5 | environ 26 s |
| 100 | environ 48 s |

Le nombre de molecules compte peu : le temps part surtout dans le chargement
des modeles. ADMET-AI demande une vingtaine de secondes de demarrage puis
environ 0,04 s par molecule. AgeXtend demande de 40 a 90 s de chargement de ses
25 modeles de signature par lot de 100 molecules, le calcul par molecule etant
negligeable devant ce chargement. Au-dela de quelques centaines de molecules,
la duree augmente donc par paliers de 100.

## 7. Licence et donnees locales

Le dossier transmis ne contient aucune licence AgeXtend activee, aucune base de
l'expediteur et aucun resultat preexistant. Chaque destinataire saisit sa
propre cle dans l'interface. L'activation ecrit les informations de licence
dans `Module\AgeXtendRuntime\AgeXtend\license.lic`, propre a cet ordinateur. Ne
repartagez jamais une copie activee.

Les calculs et les fichiers de sortie restent sur l'ordinateur. La cle doit
etre utilisee conformement aux conditions de licence AgeXtend.
