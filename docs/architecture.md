# Notes d'architecture

## Pourquoi un orchestrateur sans dépendances

`src/pipeline/` n'importe que la bibliothèque standard : pas de pandas, pas de
rdkit. Conséquence pratique : `python run.py doctor` fonctionne sur une machine
où rien n'est installé, et peut donc expliquer ce qui manque. Un orchestrateur
qui importerait pandas échouerait avant d'avoir pu diagnostiquer quoi que ce
soit — c'est ce qui rendait la version précédente difficile à démarrer.

La lecture/écriture CSV passe par `tabular.py` (module `csv`), avec écriture
atomique (`.tmp` puis `os.replace`) : un run interrompu ne laisse jamais de
fichier tronqué dans `results/`.

## Pourquoi des « workers » séparés

Les prédicteurs ne sont jamais importés dans le processus de l'orchestrateur.
Chacun a un script autonome dans `src/pipeline/workers/`, lancé par
`subprocess` avec l'interpréteur de son environnement :

```
orchestrateur (py3.11+, stdlib)
   ├── envs/agextend/bin/python -I workers/agextend_worker.py  (py3.8)
   └── envs/admet/bin/python    -I workers/admet_worker.py     (py3.11+)
```

Contraintes qui en découlent :

- `agextend_worker.py` doit rester **compatible Python 3.8** : pas de
  `X | None`, pas de `match`, pas de f-strings imbriquées complexes ;
- les workers n'importent **jamais** le paquet `pipeline` ;
- l'échange se fait par fichiers (CSV en entrée, CSV + rapport JSON en sortie)
  et non par `pickle`, pour rester lisible et versionnable ;
- `-I` isole l'interpréteur, et `run_command` retire `PYTHONPATH`/`PYTHONHOME`
  de l'environnement : sans cela, un `PYTHONPATH` hérité fait importer les
  paquets du mauvais environnement, panne classique et difficile à diagnostiquer.

## Jointure sur le SMILES canonique

La seule clé commune fiable entre AgeXtend et ADMET-AI est le SMILES, et il
doit être **identique** de part et d'autre. D'où la canonisation Open Babel en
amont, y compris pour les CSV ajoutés à la main. Lors de la canonisation d'un
CSV, l'indice de ligne est passé comme titre de molécule à `obabel`, puis relu
dans la sortie : chaque SMILES canonique retrouve sa ligne d'origine même
quand Open Babel en rejette certains.

## Reprise sur incident

Chaque étape compare la date de sa sortie à celle de son entrée. Avec
`[run] resume = true` (défaut), relancer `all` après un échec d'ADMET-AI ne
refait ni Open Babel ni AgeXtend. `--force` recalcule tout.

Si un seul des deux modules réussit, la fusion a lieu quand même avec ce qui
est disponible ; le `*.manifest.json` indique quelles sources ont été réellement
utilisées.

## Filtrage géroprotecteur

`[agextend] keep = "geroprotective"` ne conserve que la prédiction anti-âge
globale et les 9 hallmarks du vieillissement (AIC, CS, DNS, EA, GI, LP, MD,
SCE, TA). Le filtre est lexical (`steps/merge.py`), avec une liste d'exclusion
pour les blocs toxicité, CYP, BindingDB et Lipinski. Si aucune colonne ne
correspond — par exemple si une version d'AgeXtend renomme ses sorties —
toutes les colonnes sont conservées et un avertissement est journalisé, plutôt
que de produire un CSV silencieusement vide.

Pour tout obtenir : `keep = "all"`.
