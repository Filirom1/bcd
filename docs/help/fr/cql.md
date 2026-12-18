# Rechercher avec CQL

CQL permet de préciser une recherche avec un champ, une relation et une valeur.
Vous pouvez aussi saisir un titre, un auteur, un ISBN ou un code-barres sans
écrire de requête CQL.

## Écrire une recherche

La forme générale est `champ relation valeur`. Les suggestions qui apparaissent
pendant la saisie indiquent les champs et relations disponibles sur la page.
Mettez entre guillemets les valeurs qui contiennent des espaces.

```cql
dc.title all "Harry Potter"
dc.creator = "Ponti"
dc.date >= 2010
```

Les noms comme `dc.title` sont les noms de champ à utiliser dans la requête.
L'autocomplétion peut aussi proposer des alias traduits.

## Relations courantes

| Relation | Utilisation |
|---|---|
| `=` ou `all` | Tous les mots de la valeur doivent correspondre. Pour le texte, la casse et les accents sont ignorés. |
| `any` | Au moins un mot de la valeur doit correspondre. |
| `==` ou `exact` | La valeur entière doit correspondre ; la casse et les accents sont respectés. |
| `<>` | Exclut la valeur correspondante. |
| `>`, `>=`, `<`, `<=` | Compare des nombres ou des dates. |
| `within` | Recherche dans un intervalle inclusif à deux bornes, écrites dans une seule valeur entre guillemets. |

Exemples :

```cql
dc.title = "petit prince"
dc.creator == "Ponti, Claude"
dc.date within "2010 2020"
```

## Combiner des critères

Utilisez `AND`, `OR` et `NOT` entre des critères CQL. Les parenthèses rendent
l'ordre de lecture explicite :

```cql
dc.type = "Bande dessinée" AND dc.date >= 2010
(dc.type = "Bande dessinée" OR dc.type = "Roman") AND dc.date >= 2010
```

`ET`, `OU` et `SAUF` ne sont pas des opérateurs CQL. Pour une recherche libre,
ils restent des mots recherchés : écrivez les opérateurs en anglais.

Une recherche sans champ reste possible, par exemple `potter`. Pour cibler
explicitement la recherche libre, écrivez `cql.serverChoice all "potter"`.

## Codes-barres

Pour rechercher plusieurs exemplaires, utilisez `bcd.barcode any` avec des
codes séparés par des espaces :

```cql
bcd.barcode any ".123 .456"
```

Les codes doivent utiliser un préfixe configuré dans BCD. Vous pouvez aussi
coller une liste de codes préfixés, un par ligne, dans le mode **Multiligne**.

## Les champs dépendent de la page

Le Catalogue et l'Inventaire recherchent dans les notices et les exemplaires.
Les rapports **Usages du fonds** interrogent un instantané analytique et
proposent aussi des indicateurs comme `stats.loanCount` ou `stats.rotation`.
Les relations et champs acceptés peuvent donc varier selon la page.

Choisissez une suggestion dans l'autocomplétion pour voir les champs utilisables.
Dans **Usages du fonds**, `OR` est limité aux valeurs d'un même champ et le tri
se règle avec les contrôles du rapport. Dans le Catalogue et l'Inventaire,
les parenthèses permettent de combiner des critères de plusieurs champs.
