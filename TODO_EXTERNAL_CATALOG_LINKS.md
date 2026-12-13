# TODO — Liens vers les notices BnF et Sudoc

## Besoin

Afficher des liens vers les notices externes afin que l’utilisateur puisse vérifier les correspondances et consulter les résultats de plusieurs catalogues. Le périmètre initial est celui des liens BnF et Sudoc ; pas de stockage des notices MARC brutes ni de mise en place d’un graphe RDF/SPARQL.

## Valeurs et liens vérifiés en SRU

### Notices autour de Harry Potter

| Source | Identifiant | Lien de notice | Résultat associé |
|---|---|---|---|
| BnF | ARK `ark:/12148/cb409607602` | `http://catalogue.bnf.fr/ark:/12148/cb409607602` | Titre `Harry Potter`, mention d’auteur J. K. Rowling. |
| Sudoc | PPN `298645548` | `https://www.sudoc.fr/298645548` | Édition en māori de *Harry Potter and the Chamber of Secrets*, ISBN `978-1-7767-1141-3`. |

Ces deux résultats ne décrivent pas nécessairement la même édition : les liens servent justement à permettre la vérification. Ne pas fusionner sur le seul titre ou auteur.

### Périodiques recherchés par ISSN

Les ISSN proviennent du catalogue d’exemple du dépôt. Les requêtes SRU BnF et Sudoc ont chacune renvoyé une notice pour chaque ISSN.

| Périodique | ISSN | Lien BnF | Lien Sudoc | Correspondance vérifiée |
|---|---|---|---|---|
| *J’aime lire* | `0399-4600` | `http://catalogue.bnf.fr/ark:/12148/cb34382070r` | `https://www.sudoc.fr/03960120X` | La notice Sudoc contient le numéro BnF `FRBNF343820700000001`, identique au numéro de contrôle de la notice BnF. |
| *Astrapi* | `0220-1186` | `http://catalogue.bnf.fr/ark:/12148/cb34357244b` | `https://www.sudoc.fr/039320219` | La notice Sudoc contient le numéro BnF `FRBNF343572440000004`, identique au numéro de contrôle de la notice BnF. |

La recherche par ISSN mène à la notice du périodique. Elle ne désigne pas un numéro isolé du magazine.

### *Les classiques de J’aime lire* — vérification Z39.50

Les recherches Z39.50 BnF et Sudoc par ISSN `3040-6951` renvoient les notices correspondantes.

| Source | Identifiant | Lien de notice | Résultat associé |
|---|---|---|---|
| BnF | `FRBNF47556262000000X` ; ARK `ark:/12148/cb47556262w` | `http://catalogue.bnf.fr/ark:/12148/cb47556262w` | Résultat normalisé avec ISSN `3040-6951` ; périodique jeunesse en français, Bayard, 2023. |
| Sudoc | PPN `280495730` | `https://www.sudoc.fr/280495730` | Notice du périodique ; ISSN `3040-6951`. |

Le rapprochement direct est le numéro BnF `FRBNF47556262000000X`, présent dans la notice Sudoc comme identifiant externe. Sudoc contient aussi `issn30406951`. Son mapping normalisé ne restitue ni le PPN ni ces identifiants externes ; il faut extraire le PPN pour construire le lien de notice. Aucun IdRef n’a été repéré pour cette notice de périodique. Les `761 $3` et `787 $3` BnF sont des identifiants de notices liées, pas des identifiants d’autorité.

## État actuel

- Le mapping BnF extrait déjà l’ARK et le renvoie sous `ark` : `src/bcd_api/services/external/catalog/providers/bnf/ark.py`.
- Le client Sudoc SRU sait chercher par ISSN et renvoie les données normalisées, mais ne renvoie pas le PPN dans son mapping : `src/bcd_api/services/external/catalog/providers/sudoc/sru.py`.
- Le champ `BibliographicRecord.external_links` stocke désormais les URL de notices externes, une URL par ligne. Il est fusionné avec les liens déjà enregistrés quand une notice externe est validée.
- BnF SRU répond aux recherches `bib.issn`, mais le profil applicatif BnF ne propose pas encore de méthode dédiée à l’ISSN. Le flux courant des périodiques passe par Sudoc.

## Implémentation ajoutée

- Les candidats BnF affichent un lien construit à partir de leur ARK ; les candidats Sudoc affichent un lien construit à partir du PPN extrait des notices PICA+ SRU ou UNIMARC Z39.50.
- Le champ texte de comparaison présente les liens actuels et le lien du candidat dans les valeurs actuelle et proposée. La valeur proposée n’est pas fusionnée automatiquement ; l’utilisateur peut la modifier pour réunir plusieurs liens avant validation. Le serveur vérifie que la valeur actuelle n’a pas changé depuis l’aperçu puis enregistre la valeur éditée.
- `external_links` reste une liste texte d’URL, une par ligne, sans JSON ni provenance séparée. La fiche de notice affiche chaque lien sous forme de badge avec le fournisseur ou, pour les sources inconnues, le nom d’hôte.
- Une nouvelle notice créée à partir d’un résultat externe conserve également le lien de la source.
- La fusion de notices locales regroupe aussi les URL distinctes. La fiche permet de copier l’identifiant ARK ou PPN depuis l’URL enregistrée pour le réutiliser dans des recherches ultérieures.
- La migration `f1a2b3c4d5e6` ajoute la colonne `external_links`.

## Travail restant / limites connues

- La recherche BnF dédiée par ISSN n’est pas activée dans le profil applicatif ; les ISSN sont actuellement couverts par Sudoc.
- Les identifiants d’autorité GNS, les URL Wikidata et les liens commerciaux ne sont pas encore ajoutés automatiquement. Le champ de liens accepte déjà plusieurs URL et la fiche les affiche sans exiger un format propre à BnF ou Sudoc.
- Les notices doivent toujours être rapprochées par identifiants bibliographiques (ISBN pour les éditions, ISSN pour les périodiques), puis vérifiées au besoin par titre/auteur. Ne pas fusionner des éditions différentes sur le seul titre.

## Critères de fin

- Les résultats BnF et Sudoc affichent chacun un lien direct vers leur notice source.
- Les résultats issus d’un ISSN ouvrent la notice du périodique correspondante.
- Plusieurs sources peuvent enrichir une même notice locale sans perdre leurs liens respectifs.
- Les liens ne provoquent pas la fusion automatique de notices portant sur des éditions différentes.
