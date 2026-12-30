# Parcours club vélo

Application locale pour importer des parcours OpenRunner au format GPX, détecter les doublons, générer des tracés cyclables et exporter des fichiers GPX.

## Développement local gratuit

Prérequis sur ta machine :

- Git
- Docker Desktop pour Postgres
- Le CLI Mistral, avec la documentation d’installation : https://docs.mistral.ai/studio/mistral-cli#install

Puis :

```bash
git clone https://github.com/Underbaker/openruinner.git
cd openruinner/parcours-club
bun run install-all
mistral dev --no-open
```

Ouvre l’URL locale affichée par `mistral dev` dans ton navigateur.

## Recherche de ville

La recherche du lieu de départ utilise Photon/OpenStreetMap, sans clé API. Elle nécessite une connexion Internet.

## Routage

Par défaut, les tracés sont calculés avec le service Valhalla public et le profil `bicycle`, pour suivre les routes praticables à vélo. Une connexion Internet est nécessaire, sans clé API.

Pour utiliser ton propre serveur Valhalla local, renseigne dans `.env` :

```bash
VALHALLA_BASE_URL=http://localhost:8002
```

La valeur `VALHALLA_BASE_URL=demo` active uniquement un mode de test hors ligne qui ne suit pas les routes.

La case **« Éviter les routes nationales / principales »** demande à Valhalla de privilégier les pistes cyclables et les routes secondaires. Valhalla ne peut pas garantir l’exclusion absolue d’une route comme la N10 si aucun itinéraire alternatif n’existe.

Les segments des tracés Valhalla sont colorés selon leur type : piste cyclable, route nationale, départementale, principale, locale ou autre. La distance en piste cyclable est affichée dans les annonces. Les imports GPX sans métadonnée Valhalla conservent leur couleur d’origine.

Les parcours enregistrés peuvent être téléchargés ou supprimés depuis la liste ; la suppression demande une confirmation.

Après une mise à jour avec une nouvelle migration, applique-la avec :

```bash
bash tools/uv.sh run --all-packages python -m cli migrations
```

Ne committe jamais les valeurs secrètes de `.env`.

## Tests

```bash
bun run check
bash tools/uv.sh run --all-packages pytest apps/api/tests/test_parcours_services.py apps/api/tests/test_parcours_routes.py packages/py/db/tests/test_migration_set.py -q
```

## OpenRunner

La version actuelle utilise l’import et l’export GPX manuels. Une synchronisation automatique avec le compte OpenRunner sera possible uniquement si OpenRunner fournit une API officielle autorisée ; le plan payant Mistral seul ne suffit pas à créer cet accès.

## Mise en ligne

Le déploiement Mistral Apps managé nécessite pay-as-you-go ou Enterprise, ainsi que l’installation de la Mistral GitHub App sur le dépôt. Il n’est pas effectué pendant la phase de développement gratuit.
