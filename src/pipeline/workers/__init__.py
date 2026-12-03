"""Workers : scripts autonomes executes DANS l'environnement de chaque module.

Contrainte importante : ces fichiers ne doivent importer que la bibliotheque
standard et les dependances du module concerne. Ils ne doivent jamais importer
le paquet `pipeline`, car ils tournent sous un autre interpreteur (AgeXtend =
Python 3.8). La syntaxe doit donc rester compatible Python 3.8.
"""
