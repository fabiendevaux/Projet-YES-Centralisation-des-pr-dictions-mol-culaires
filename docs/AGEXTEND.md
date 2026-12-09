# Notes sur AgeXtend

Complement au `GUIDE_FONCTIONNEMENT.md`, pour les points propres au moteur
AgeXtend.

## Licence

L'activation est liee a l'ordinateur. Au premier calcul de geroprotection,
l'interface demande la cle attribuee a ce poste et la conserve localement dans
`Module\AgeXtendRuntime\AgeXtend\license.lic`. Elle n'est plus demandee ensuite. Le
bouton **Activer ma licence AgeXtend** permet aussi de verifier l'activation.

Ne transmettez jamais ce fichier et ne repartagez pas un dossier active.

## Pourquoi un environnement Python separe

AgeXtend depend de TensorFlow 2.12 et de Signaturizer, qui exigent Python 3.8.
ADMET-AI depend de PyTorch et de Chemprop, qui exigent Python 3.12. Les deux
piles ne peuvent pas cohabiter dans la meme installation : elles reclament des
versions incompatibles de Python et de NumPy. Le projet garde donc deux
environnements :

- `Module\AgeXtendRuntime\.venv` : Python 3.8.10, TensorFlow 2.12.0, pandas 1.4.3,
  Signaturizer 1.1.11, scikit-learn 1.2.1, NumPy 1.23.5, RDKit 2022.3.1.
- `Module\admet_ai-main\.venv` : Python 3.12.9, ADMET-AI 2.0.1, Chemprop 2.3.1,
  PyTorch 2.15.0 CPU.

`Interface\agextend_bridge.py` lance AgeXtend comme processus distinct depuis
`Module\AgeXtendRuntime`, et ADMET-AI est lance par `admet_predict.exe` depuis son
propre environnement. L'interface, elle, tourne dans l'environnement AgeXtend.

AgeXtend n'est pas installe comme paquet pip : son code source est embarque tel
quel dans `Module\AgeXtendRuntime\AgeXtend`, avec ses modeles `.pkl`. Il ne porte donc
aucun numero de version.

## Les modeles Signaturizer

Signaturizer transforme chaque SMILES en 25 signatures (A1 a E5). Ces 25
modeles pesent environ 537 Mo et sont lus depuis le cache TensorFlow Hub. Le
projet en conserve une copie dans `Module\AgeXtendRuntime\signaturizer_models`.

Le cache effectivement utilise est celui de TensorFlow Hub, place par defaut
dans le dossier temporaire de Windows. Un nettoyage de disque peut donc le
vider, ce qui provoque une tentative de retelechargement au calcul suivant.

## Limites a connaitre pour lire les resultats

- **SMILES canoniques recommandes.** AgeXtend attend des SMILES canoniques
  generes par Open Babel. Le pont verifie la validite chimique avec RDKit mais
  ne canonicalise pas : utilisez le bouton d'import pour obtenir des SMILES
  canoniques.
- **Molecules non encodables.** Quand Signaturizer n'arrive pas a encoder une
  molecule, il renvoie des valeurs manquantes, et AgeXtend les remplace par la
  moyenne du lot. La molecule ressort donc avec une probabilite d'apparence
  normale, calculee sur des caracteristiques moyennes et non sur les siennes.
  Rien ne la distingue dans le CSV. Le journal du calcul contient dans ce cas
  le message `Some molecules could not be recognized`.
- **Pas de domaine d'applicabilite.** Aucun filtre ne verifie que la molecule
  ressemble aux composes sur lesquels le modele a ete entraine. Des molecules
  tres simples, comme des solvants courants, obtiennent des probabilites
  elevees qu'il ne faut pas interpreter comme un resultat utile.
- **Lots de 100.** Un lot entier echoue si le nombre de predictions ne
  correspond pas au nombre de molecules soumises.
- Les sorties sont des predictions informatiques, pas des validations
  experimentales.
