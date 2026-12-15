# Freebox enregistrement TV

Programmer des **enregistrements récurrents** sur Free TV (OQEE) : « tous les mardis soir, *Le meilleur pâtissier*, jusqu'au 3 février », avec le calcul du quota d'heures. Tout se passe dans une page web **locale**, sur ton ordinateur.

> ⚠️ **Projet communautaire indépendant, non officiel.** Il n'est **ni affilié, ni approuvé, ni sponsorisé par Free, Iliad, Freebox ou OQEE**. Voir [Avertissement](#avertissement).

## Aperçu

*Captures réalisées en mode démo : les programmes sont inventés, rien ne vient d'un vrai compte.*

![Recherche d'un programme, avec la sélection et la simulation du quota](docs/recherche.jpg)

Tu cherches un programme, tu coches les diffusions voulues, et la barre du bas t'indique ce que ça consomme avant d'enregistrer. La petite frise de chaque ligne montre où le programme tombe dans la journée.

![Aperçu d'une règle récurrente](docs/apercu-regle.jpg)

Une règle (ici : tous les mardis soir) liste chaque date avec son état : à programmer, déjà programmé… Les marges apparaissent en plus clair sur la frise.

![Dates hors guide, enregistrées à l'heure](docs/repli-a-l-heure.jpg)

Quand le guide ne couvre pas encore une date, la règle enregistre la chaîne à l'heure, et le résumé confirme que ça rentre dans le quota.

![Liste des règles et formulaire](docs/regles.jpg)

![Liste des enregistrements, par jour](docs/enregistrements.jpg)

## Ce que ça fait

- **Chercher un programme** dans le guide (environ 15 jours), sur une chaîne ou sur toutes, et l'enregistrer en cochant, avec marges avant/après.
- **Règles récurrentes** : jours de la semaine, plage horaire, titre (optionnel), date de fin. Un bouton *Synchroniser* programme ce que le guide permet de couvrir.
- **Au-delà du guide**, la règle enregistre la chaîne **à l'heure** (sans titre de programme). Une prochaine synchronisation ne crée pas de doublon.
- **Quota** : une barre montre ce qui est enregistré, ce qui est à venir et ce que la simulation ajoute, avant d'envoyer quoi que ce soit.
- Les chaînes **sans guide** (par exemple certaines versions 4K) fonctionnent à l'heure.

## Installer et lancer

Il faut **être connecté au réseau de ta Freebox** : Free te reconnaît à ton adresse IP, il n'y a aucun mot de passe à saisir.

### Sans rien installer
Télécharge l'application pour ton système dans les [Releases](../../releases), puis double-clique dessus. Ton navigateur s'ouvre sur l'interface.

Les applications ne sont pas signées, donc ton système affiche un avertissement la première fois :
- **Windows** : « Windows a protégé votre ordinateur » → *Informations complémentaires* → *Exécuter quand même*.
- **Mac** (processeur Apple Silicon M1 ou plus récent) : dézippe, puis clic droit sur l'application → *Ouvrir* → *Ouvrir*. Sur un Mac Intel, utilise la version Python ci-dessous.

### Avec Python (3.9 ou plus)
```
python -m rec_recurrent
```
ou double-clic sur `Lancer.command` (Mac) / `Lancer.bat` (Windows). Aucune dépendance sous Mac et Linux ; sous Windows, `pip install tzdata` si le fuseau horaire manque.

## Utilisation

1. **Chercher un programme**, saisis un titre, coche les diffusions voulues et clique *Enregistrer la sélection*. Le bouton *Rendre récurrent…* préremplit une règle.
2. **Règles récurrentes**, vérifie l'aperçu (chaque date, avec son état), puis *Créer la règle et programmer*.
3. Relance **Synchroniser** de temps en temps : le guide avance chaque jour, et les dates qui étaient « à l'heure » peuvent passer en programme réel.

### Essayer sans compte
```
python -m rec_recurrent serve --demo
```
Le mode démo utilise des programmes inventés, sans connexion à Free, et n'écrit rien chez toi.

### Synchroniser automatiquement
```
python -m rec_recurrent sync            # programme ce qui manque
python -m rec_recurrent sync --dry-run  # affiche seulement
```
À mettre dans le planificateur de ton système (tâche planifiée Windows, `launchd`/`cron` sous Mac et Linux), sur une machine connectée au réseau de la Freebox.

## Limites à connaître

- Le guide de Free couvre environ **15 jours** ; au-delà, pas d'identifiant de programme, d'où le repli à l'heure.
- Un enregistrement dure de **1 minute à 4 heures**, marges de 0 à 60 minutes (limites de Free). Une plage plus longue est découpée automatiquement.
- Le quota d'heures et son tarif dépendent de ton offre. L'outil ne relève la limite que jusqu'à la part **incluse** dans l'abonnement, et seulement si tu cliques sur le bouton.
- Les enregistrements « à l'heure » ne portent pas de titre et ne suivent pas un changement d'horaire.

## Vie privée et sécurité

- L'outil ne parle qu'à `api.oqee.net` (Free) et à ta propre machine. Aucune donnée n'est envoyée ailleurs, aucune statistique.
- Le serveur n'écoute que sur `127.0.0.1` et refuse les requêtes dont l'origine n'est pas la page locale.
- Tes règles sont dans `~/.rec-recurrent/rules.json` (changeable via la variable `RECREC_HOME`). Aucun jeton n'est conservé : la connexion est refaite à chaque lancement.

## Comment ça marche (pour les curieux)

| Besoin | Appel |
|---|---|
| Connexion par IP | `POST /api/v5/user/login` `{"type":"ip"}` |
| Guide, toutes chaînes (heure pleine) | `GET /api/v1/epg/all/<timestamp>` |
| Guide d'une chaîne (tranches de 6 h) | `GET /api/v1/epg/by_channel/<chaîne>/<timestamp>` |
| Enregistrer un programme | `POST /api/v4/user/npvr/records` `{diffusion_id, margin_before, margin_after}` |
| Enregistrer à l'heure | idem avec `{channel_id, start, end}` |
| Quota | `GET` / `PUT /api/v1/user/npvr/quota` (un seul palier à la fois) |

Le code est en Python standard (aucune dépendance), l'interface en HTML/JavaScript simple. Les tests couvrent la logique de planification : `python -m unittest discover -s tests`.

## Contribuer

Les retours sont bienvenus : chaînes sans guide, changements d'API, traductions. Merci de ne jamais joindre de jeton, d'identifiant de profil ni de capture montrant ton compte.

## Avertissement

- **Aucune affiliation.** Ce projet est indépendant. Il n'est ni affilié à Free, à Iliad, à Freebox ou à OQEE, ni approuvé ou sponsorisé par eux. Ces noms, ainsi que les noms de chaînes affichés dans les captures (TF1, M6, France 2…), appartiennent à leurs propriétaires et ne sont cités que pour indiquer à quel service l'outil se connecte et pour illustrer son usage.
- **API non officielle.** L'outil appelle la même API que l'appli web Free TV utilise elle-même. Elle n'est ni documentée ni garantie par Free, qui peut la modifier ou la bloquer à tout moment, sans préavis.
- **Aucun contenu de Free.** Le dépôt ne contient ni code, ni logo, ni image de Free : seulement des appels HTTP écrits pour ce projet.
- **Ton compte, tes responsabilités.** L'outil agit sur ton propre abonnement. Vérifie les conditions d'utilisation de ton offre et contrôle tes enregistrements dans l'appli Free TV. Les auteurs ne sont pas responsables d'un enregistrement manqué, d'un quota consommé ou d'un éventuel surcoût.
- **Aucune garantie.** Le logiciel est fourni « tel quel », comme le précise la licence MIT.

## Licence

MIT, voir [LICENSE](LICENSE).
