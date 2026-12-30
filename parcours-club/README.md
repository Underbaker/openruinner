# Parcours club vélo

Application locale pour importer des parcours OpenRunner au format GPX, détecter les doublons, générer des tracés cyclables et exporter des fichiers GPX.

L’import accepte plusieurs fichiers GPX à la fois, ou un dossier entier de fichiers `.gpx` en une seule sélection. Les doublons sont détectés aussi entre les fichiers d’un même lot, et un fichier invalide ne bloque pas les autres.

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

Les boucles sont générées en formes polygonales aléatoires de 4 à 6 côtés, avec des segments routés sur les routes cyclables. L'app essaie plusieurs formes et évite autant que possible de repasser sur les mêmes routes.

Le service Valhalla public est limité à environ 1 requête par seconde par utilisateur. L'app espace donc ses appels (`VALHALLA_MIN_INTERVAL`, 1,05 s par défaut) et réessaie les erreurs temporaires ; une génération peut prendre jusqu'à environ une minute.

Si Valhalla est inaccessible ou limite les requêtes, l'app utilise **BRouter** (profil `trekking`, `BROUTER_MIN_INTERVAL`) comme service de secours pour générer quand même le tracé. Les types de routes sont estimés à partir des tags BRouter ; les boucles sont choisies pour limiter les passages répétés.

Avec le service Valhalla public, une boucle est limitée à **200 km** : Valhalla refuse les trajets de plus de 150 km en une seule requête. Au-delà, il faudra découper le parcours ou utiliser ton propre serveur Valhalla.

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

## Styles de boucle et statistiques

Pour une boucle, le formulaire propose trois styles : **Aléatoire**, **Cercle** ou **Carré**. Le style aléatoire varie le nombre de côtés, la taille, la rotation et le profil de routage.

Les parcours affichent la distance, une durée estimée (15 km/h), la forme et la source. Après une génération ou un import, la carte recentre automatiquement sur le tracé concerné.

## Vent et date de départ

Le formulaire de génération propose une date/heure de départ facultative. Elle déclenche une prévision de vent Open-Meteo (gratuit, sans clé API, jusqu’à 16 jours à l’avance) pour le lieu de départ.

- Boucle : le tracé est orienté pour accepter du vent de face sur la première moitié et minimiser le vent de face sur la deuxième moitié (idéalement dans le dos).
- Ligne / aller-retour : un avertissement signale un vent de face marqué sur l’une des moitiés.

Le message « Vent » affiché après la génération résume la vitesse, la direction et le vent de face ou dans le dos de chaque moitié du parcours. `OPEN_METEO_BASE_URL` permet de changer de service de prévision.

## Tests

```bash
bun run check
bash tools/uv.sh run --all-packages pytest apps/api/tests/test_parcours_services.py apps/api/tests/test_parcours_routes.py packages/py/db/tests/test_migration_set.py -q
```

## OpenRunner

La version actuelle utilise l’import et l’export GPX manuels. Une synchronisation automatique avec le compte OpenRunner sera possible uniquement si OpenRunner fournit une API officielle autorisée ; le plan payant Mistral seul ne suffit pas à créer cet accès.

## Mise en ligne

Le déploiement Mistral Apps managé nécessite pay-as-you-go ou Enterprise, ainsi que l’installation de la Mistral GitHub App sur le dépôt. Il n’est pas effectué pendant la phase de développement gratuit.
