# modules/ — sources tierces

Ce dossier accueille les sources des trois outils. Elles **ne sont pas
incluses dans cette archive** (222 Mo) : vous les avez déjà dans l'ancien zip,
et la pipeline sait fonctionner sans elles dès que les paquets pip sont
installés.

Arborescence attendue :

```
modules/
├── agextend/          sources AgeXtend (ex-Module/AgeXtend-main)
├── admet_ai/          sources ADMET-AI (ex-Module/admet_ai-main)
├── openbabel/         sources Open Babel (ex-Module/openbabel-...)  — référence seulement
└── reference/         fichiers de référence internes à ADMET-AI
                       (drugbank_approved_percentiles*.csv)
```

Pour les remettre en place depuis l'ancien projet :

```bash
python run.py migrer /chemin/vers/ancien/projet_yes
```

## À quoi servent réellement ces sources

| Dossier | Utilisé par la pipeline ? |
|---|---|
| `agextend/` | **repli seulement.** Le worker essaie d'abord le paquet pip `AgeXtend` ; l'activation de la licence lit `AgeXtend/license.lic` via `importlib.resources` et ne fonctionne **que** depuis le paquet installé. Les sources permettent de lire le code, pas de licencier. |
| `admet_ai/` | **non.** Le paquet pip `admet-ai` embarque les poids des modèles ; `resources/models/` est vide dans les sources du zip, donc une installation depuis ces sources ne peut pas prédire. |
| `openbabel/` | **non.** Les sources C++ 2.4.0 demanderaient cmake, un compilateur et une longue compilation. La pipeline utilise le binaire `obabel` du système ou de conda. Si vous compilez quand même, placez le binaire dans `modules/openbabel/bin/obabel` : il sera trouvé automatiquement. |
| `reference/` | **non** (ADMET-AI porte ses propres fichiers de référence). Conservé pour comparaison : ce sont les deux CSV qui se trouvaient à tort dans `Bdd/` — ce ne sont pas des bases d'entrée mais les tables de percentiles DrugBank internes à ADMET-AI. |
