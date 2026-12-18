# Consulter le catalogue

Cette page permet de rechercher et de consulter tous les livres disponibles dans la bibliothèque.

---

## Étape 1 — Rechercher un livre

Saisir un titre, un auteur ou un numéro ISBN dans la barre de recherche.
Les résultats s'affichent immédiatement pendant la saisie.

Pour cibler un champ ou combiner plusieurs critères, ouvrez **Aide CQL** à côté
du champ de recherche.

![Barre de recherche du catalogue avec des résultats](../images/catalog-01-search.png)

> **Conseil :** Laisser la barre de recherche vide permet d'afficher tous les livres du catalogue.

## Étape 2 — Lire la disponibilité

Chaque livre indique le nombre d'exemplaires disponibles et le nombre total.
Un badge vert signifie qu'au moins un exemplaire est disponible. Un badge rouge signifie que tous les exemplaires sont empruntés.

![Résultats de recherche avec badges de disponibilité](../images/catalog-02-results.png)

## Étape 3 — Consulter la fiche détail

Cliquer sur un titre pour ouvrir la fiche complète du livre.
La fiche présente tous les exemplaires, leur statut et l'historique des emprunts récents.

![Fiche détail d'un livre avec les exemplaires](../images/catalog-03-detail.png)

> **Conseil :** Dans la fiche détail, il est possible d'ajouter un nouvel exemplaire en cliquant sur « Ajouter un exemplaire ».

---

## Actions du menu Admin

Le menu **Admin** en haut à droite donne accès aux actions d'administration :

| Action | Description |
|--------|-------------|
| **Ajouter un livre** | Permet d'accéder directement à la page de catalogage pour créer une nouvelle notice. |
| **Importer catalogue** | Importe une liste de livres depuis un fichier CSV préparé avec Excel ou exporté depuis BiblioPuce. |
| **Exporter catalogue** | Exporte tout le catalogue en CSV pour sauvegarde ou migration vers un autre logiciel. |
| **Édition groupée** | Modifie en lot un ou plusieurs champs des notices sélectionnées. |
| **Étiquettes** | Génère et imprime des étiquettes de codes-barres à coller sur les livres avant catalogage. |

### Édition groupée — champs disponibles

Cocher les notices à modifier, puis cliquer sur **Édition groupée**. Les champs suivants peuvent être mis à jour :

| Champ | Description |
|-------|-------------|
| **Type de support** | Format physique (ex : Livre, BD, Revue). Valeurs configurées dans les paramètres. |
| **Public cible** | Enfant / Jeune / Adulte. |
| **Langue** | Langue du livre (ex : Français, Anglais). Valeurs configurées dans les paramètres. |

> **Conseil :** Laisser un champ vide pour ne pas le modifier — seuls les champs remplis sont mis à jour.

### Format du fichier CSV d'import

Le fichier d'import est un tableau à préparer avec **Excel** ou **LibreOffice Calc**, ou à exporter directement depuis **BiblioPuce**.

**Avec BiblioPuce :** exporter la bibliothèque normalement, puis sélectionner le format « BiblioPuce » dans la fenêtre d'import de BCD. Aucune autre manipulation n'est nécessaire.

**Avec Biblioboost :** exporter la liste des documents en CSV, puis sélectionner
le format « Biblioboost » dans la fenêtre d'import. Les CSV UTF-8 (avec ou sans
BOM) ou Windows-1252, séparés par des virgules ou points-virgules, sont acceptés.
Le titre, le numéro d'inventaire et la colonne `ISBN/ISSN` sont requis ; l'ISBN
peut être vide. Les numéros d'inventaire conservent leurs zéros initiaux.
Les auteurs, illustrateurs, éditeur, collection, année, cote et niveau sont
repris. Genre et matière deviennent des mots-clés ; résumé, informations
diverses et fonds sont conservés dans la description. La date « Entré le »
devient la date d'acquisition. Le numéro d'un périodique est conservé et ajouté
au titre pour distinguer les fascicules. L'identifiant d'école n'est pas importé.
Les lignes sans titre ou inventaire et les dates d'entrée invalides sont
signalées avant tout import.

**Avec BCDI :** sélectionner le format « BCDI » et fournir un export XML
**MémoNotices** (ancien format avant 2009 ou format depuis 2009), ou un CSV
avec les noms de champs BCDI (`TITRE_N`, `ISBN_D`, `AUTEURS_N`, etc.) ou
les en-têtes usuels (`Titre`, `ISBN`, `Auteur`, `Editeur`, `Inventaire`, `Cote`).
Les CSV peuvent être séparés par des virgules, points-virgules ou tabulations,
en UTF-8 ou Windows-1252. L'encodage XML est lu depuis sa déclaration.
Le choix d'un fichier XML sélectionne automatiquement BCDI.

- Les listes d'auteurs et mots-clés séparées par `/` ou `|` sont conservées.
- Chaque code `CODE_EXEMPLAIRE_X` (ou `Inventaire` en CSV) crée un exemplaire.
  Sans ce code, la notice est importée mais une erreur signale l'exemplaire
  manquant : ni l'ISBN ni le code-barres du document ne remplacent l'inventaire.
- Pour les notices de partie, seule la notice générale imbriquée est importée :
  les articles ne deviennent pas des livres et leurs métadonnées ne sont pas
  ajoutées à celles du document.
- Les fascicules avec le même ISSN sont distingués par leur titre.
- Les prêts, états d'exemplaire, emplacements et fichiers liés ne sont pas
  migrés. Les formats MémoAuteurs, MémoEditeurs, MémoCollections et Emprunteurs
  ne sont pas des exports de catalogue et sont refusés.

[Référence des formats XML BCDI](https://ressources.solutionsdocumentaires.fr/manuels/bcdi/special/html/ChampsXML.htm).

**Pour préparer le fichier manuellement avec Excel :**

1. Ouvrir un nouveau classeur Excel.
2. En **ligne 1**, tape exactement ces en-têtes (attention au point `.` dans chaque nom) :

| Colonne à saisir | Ce que ça contient | Obligatoire |
|------------------|--------------------|-------------|
| `dc.title` | Titre du livre | Oui |
| `dc.identifier` | Numéro ISBN (13 chiffres au dos du livre) | Recommandé |
| `dc.creator` | Auteur(s). Si plusieurs, séparés par un `\|` | Non |
| `dc.publisher` | Éditeur (ex : Gallimard) | Non |
| `dc.date` | Année de publication (ex : 2023) | Non |
| `dc.language` | Langue (écrire `fr` pour français, `en` pour anglais) | Non |
| `dc.subject` | Mots-clés, séparés par un `\|` | Non |
| `dc.description` | Résumé du livre | Non |
| `dc.type` | Type de document (ex : Livre, BD, Revue) | Non |
| `dc.format` | Format physique (ex : broché, relié) | Non |

3. Remplir les lignes suivantes avec un livre par ligne.
4. Cliquer sur **Fichier → Enregistrer sous**, puis choisir **CSV UTF-8 (délimité par des virgules)**.

> **Conseil :** Seul le titre (`dc.title`) est obligatoire. Plus les colonnes sont remplies, meilleures sont les recherches dans le catalogue.

> **Conseil :** Pour utiliser l'édition groupée, cocher d'abord les cases à gauche des notices. L'impression d'étiquettes ne nécessite aucune sélection préalable.

### Harmoniser les données du catalogue

Le catalogue peut aussi servir à **corriger et uniformiser les valeurs** d'un ensemble de notices en quelques clics — pour les types de support ou langues.

**Exemple : unifier les variantes de niveau de lecture**

Pour uniformiser des notices contenant `cp`, `C.P.`, `Cp` et les convertir en `CP` :

1. Dans le champ **Niveau de lecture** des filtres avancés, saisir `cp`
2. Régler la taille de page sur **500** (en bas de la liste) pour voir tous les résultats d'un coup
3. Cocher la case en haut pour **tout sélectionner**
4. Menu Admin → **Édition groupée** → renseigner `Niveau de lecture = CP`
5. Confirmer — toutes les notices sélectionnées sont corrigées en une fois

> **Conseil :** Vérifier toujours les résultats de la recherche avant de tout sélectionner. Affiner les filtres si nécessaire pour ne retenir que les notices concernées.

**Autres cas d'usage courants :**
- Uniformiser le public cible : filtrer Type de support = `Revue` → définir Public cible = `Jeune`
- Corriger la langue d'un lot d'importation : filtrer Langue = vide → définir `Français`

> **Limite connue :** L'édition groupée remplace la valeur entière d'un champ. Elle ne permet pas de remplacer une sous-chaîne (ex : transformer `"roman policier"` en `"Policier"` en conservant le reste). Dans ce cas, procéder en deux étapes : filtrer sur la valeur exacte, puis éditer.

---

## Consulter le catalogue depuis BCD Kids

Les élèves peuvent **rechercher des livres eux-mêmes** depuis le **client BCD Kids**
(interface simplifiée conçue pour les enfants de 6 à 11 ans).

Fonctions disponibles dans BCD Kids :
- Recherche par titre, auteur ou ISBN
- Affichage de la disponibilité (disponible / emprunté)
- Possibilité de déposer une réservation sur un livre emprunté

Le catalogue consulté dans BCD Kids est le même que dans l'interface enseignant —
aucune synchronisation ou configuration supplémentaire n'est nécessaire.

---

## Imprimer des étiquettes de codes-barres

BCD utilise un workflow **étiquette-d'abord** : les codes-barres sont imprimés avant le catalogage des livres, puis l'étiquette est scannée lors du catalogage pour l'attribuer à l'exemplaire.

### Workflow recommandé

1. **Admin → Étiquettes** — accéder à la page d'impression.
2. Choisir le **nombre d'étiquettes** à imprimer (le système génère automatiquement des identifiants disponibles non encore utilisés).
3. Choisir le **format de planche** adapté aux planches autocollantes (le format 21 étiquettes par A4 est recommandé par défaut).
4. **Imprimer** les planches sur du papier autocollant A4.
5. **Coller** les étiquettes sur les livres à cataloguer.
6. Lors du **catalogage**, scanner l'étiquette collée sur le livre — c'est le code-barres d'inventaire de l'exemplaire.

> **Conseil :** Recouvrir les étiquettes imprimées d'un film plastique adhésif : les codes-barres deviennent illisibles quand l'encre s'abîme. Les étiquettes plastifiées pré-imprimées vendues en rouleau résistent mieux dans le temps.

### Formats de planches disponibles

| Format | Étiquettes par A4 | Dimensions étiquette | Usage conseillé |
|--------|-------------------|----------------------|------------------|
| 8 | 8 | 99,1 × 67,7 mm | Grandes étiquettes, boîtes DVD |
| 12 | 12 | 63,5 × 72,0 mm | Grandes étiquettes |
| 14 | 14 | 99,1 × 38,1 mm | Format large (DVD, jeux) |
| 16 | 16 | 99,1 × 33,9 mm | Format large |
| 18 | 18 | 63,5 × 46,6 mm | Format intermédiaire |
| **21** | **21** | **63,5 × 38,1 mm** | **Format recommandé pour les livres** |
| 24 | 24 | 63,5 × 33,9 mm | Format alternatif |
| 27 | 27 | 63,5 × 29,6 mm | Format alternatif |
| 48 | 48 | 45,7 × 21,2 mm | Petites étiquettes |

### Options avancées

- **Commencer à partir de** : fixe le premier identifiant de la série (utile pour continuer une numérotation existante).
- **Contiguous** : génère des identifiants consécutifs (désactiver pour utiliser les identifiants libres dans les trous de la numérotation).
- **Nom de la BCD** : affiché sur chaque étiquette (configuré dans les paramètres).
- **Paramètres avancés** : permet d'ajuster finement les marges et l'espacement si les codes-barres ne s'alignent pas exactement sur les planches.

---

## Problèmes fréquents

| Problème | Solution |
|----------|----------|
| Aucun résultat trouvé | Vérifier l'orthographe ou essayer avec seulement une partie du titre ou de l'auteur. |
| Le livre est disponible mais introuvable sur l'étagère | Consulter l'historique des prêts dans la fiche détail pour voir qui l'a emprunté en dernier. |
| L'ISBN ne donne aucun résultat | Certains livres anciens n'ont pas d'ISBN. Rechercher par titre ou auteur à la place. |
