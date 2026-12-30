# Forma Prospect : langage visuel

Source de vérité pour tout nouvel écran (extrait de `prospection/static/prospection/app.css` et des écrans existants). Les écrans s'écrivent en gabarits Django + ce fichier CSS unique, sans framework ni bibliothèque.

## 1. Thème

**Sobre, dense, chaleureux : un outil de travail, en verre.** Fond neutre chaud éclairé de trois halos très doux (`--fond-ambiance`), surfaces en verre dépoli (transparence, flou, reflet en haut, ombre légère), une seule couleur d'accent (le rouge FORMA'ST), des chiffres en Space Grotesk. Formes reprises de shadcn/ui (champs, onglets en pilule, boutons) et de Tremor (badges teintés, cartes de chiffres, graphiques), sans installer ces bibliothèques. L'écran sert une tâche : le verre habille, il ne décore pas. Clair et sombre à parité.

**Verre** : jetons `--verre`, `--verre-2` (dégradé de la surface), `--verre-fort` (contrôles, tableaux, fenêtres : plus opaque pour le texte), `--verre-bord`, `--verre-reflet`, `--verre-ombre` ; ombres `--ombre-xs` (contrôles) et `--ombre-sm` (élément actif) ; anneau de focus `--anneau` (3 px d'accent à 22 %). Rayons : `--r-carte` 16 px (cartes, tableaux), `--r-ctl` 9 px (boutons, champs), 18 px pour les widgets, 20 px pour les fenêtres, pilule pour les filtres. Le flou (`backdrop-filter`) reste réservé aux grandes surfaces (cartes, menu, colonnes, fenêtres), jamais aux petits éléments répétés.

## 2. Couleurs (jetons CSS, ne jamais écrire de valeur en dur)

| Jeton | Clair | Sombre | Rôle |
|---|---|---|---|
| `--bg` | #f6f5f2 | #151618 | Fond de page |
| `--surface` | #ffffff | #1d1e21 | Cartes, tableaux, champs |
| `--surface-2` | #faf9f7 | #242529 | En-têtes de tableau, survol, zones secondaires |
| `--fg` | #1f2328 | #ebeae6 | Texte |
| `--muted` | #626a73 | #a2a6ab | Texte secondaire, libellés |
| `--line` | #e1ded8 | #33353a | Bordures, séparateurs |
| `--accent` / `--accent-soft` / `--accent-fg` | #b3261e / #f8e7e5 / #fff | #e5685d / #3a2220 / #1a0b09 | Action principale, sélection, alerte forte |
| `--ok`, `--warn`, `--bad`, `--info` (+ `-soft`) | vert, ambre, rouge, bleu | versions éclaircies | États ; toujours doublés d'un texte |

Le sombre est défini deux fois (préférence système et `data-theme="dark"`) : tout nouveau jeton doit l'être aussi.

**Séries des graphiques** : `--s1` à `--s5` (bleu, orange, vert, ambre, rose), dans cet ordre fixe, attribuées à l'entité (une activité garde sa couleur, même filtrée), jamais au rang. Cette année = `--accent`, l'an dernier = `--gris-serie`, budget = trait pointillé `--fg`. Le sombre a ses propres teintes, vérifiées sur `--surface-2`. Plusieurs séries : légende et tableau « Voir les chiffres » obligatoires (le contraste des teintes claires sur blanc est faible).

## 3. Typographie

- **Space Grotesk** (`--font-display`) : titres, chiffres clés, montants, numéros. **Inter** (`--font-body`) : tout le reste. `font-variant-numeric: tabular-nums` partout.
- Échelle utilisée : 11 · 12 · 13 · 14 (corps) · 16 (h2) · 22 (h1) · 24 (chiffre clé). Ne pas créer d'autre taille.
- Libellés en casse de phrase, jamais en capitales. Pas de mot isolé en couleur ou en italique dans un titre.

## 4. Composants (classes existantes à réutiliser)

| Composant | Classe | Usage |
|---|---|---|
| En-tête d'écran | `.top` > `.t` (`.sub` + `h1`) + actions à droite | Chaque écran |
| Carte | `.card` (+ `h2`) | Regrouper une tâche |
| Chiffres clés | `.kpis` > `.kpi` (`.v` + `.l`) | 2 à 4 chiffres, pas plus |
| Bouton | `.btn` (principal, un seul par zone) · `.btn.sec` · `.btn.ghost` · `.sm` | Libellé = ce qui se passe (« Noter comme fait ») |
| Filtre segmenté | `.seg-f` avec `aria-current` | Période, vue, personne |
| Pastille | `.chip` `.ok` `.warn` `.bad` `.info` | État court |
| Tableau | `.tw` > `table`, `td.n` pour les nombres | Listes à comparer |
| Liste d'activité | `ul.fil` (`.quand` + `{% initiales %}` + `.txt`) | Fils, historiques |
| Champ | `label.f` > `input` | Libellé au-dessus, toujours |
| Étapes | `.etapes-aff` / `.paliers-f` | Progression connue (étapes d'affaire, relances) |
| Initiales | `{% initiales user %}` (`.qui[data-n]`) | Qui a fait quoi |
| Lettre repère | `.lettre` | Initiale d'une méthode (BEBEDC, SONCAS, CAP) |
| Phrases à dire | `dl.dire` (`dt` court + `dd`) | Objections, techniques : « Accueillir / Demander », « Comment / Exemple » |
| Classement | `ol.classement` (libellé + `b` nombre) | Petits palmarès (objections de la semaine) |
| Marque | `.brand` > `.marque` (symbole « F ») + `.brand-t` | Menu et page de connexion |
| Widget | `section.widget` > `header.w-tete` + `.w-corps` ; options `.w-seg` (choix) et `.w-bascule` (oui/non) | Tableau de bord des chiffres uniquement |
| Chiffre clé | `.w-kpi` : libellé, valeur + pastille d'écart `.badge-e`, sous-texte, courbe `.w-tendance` (`graphiques.tendance`) | Inspiré des cartes KPI de Tremor |
| Jauge à repère | `.jauge` > `i` (avancement) + `b.repere` (rythme attendu) | Objectif face à un rythme |
| Frise | `ol.frise` > `li.frise-m.e-ok / e-proche / e-sous / e-encours`, info-bulle `.gr-bulle`, légende obligatoire | Un état par période (mois face au budget) |
| Liste à barres | `ol.barlist` (barre de fond `.barlist-b`, nom, montant, part) | Classements (meilleurs clients) |
| Menu latéral | `prospection/menu.py` (groupes, pages, icônes, badges) affiché par `{% menu_lateral %}` ; groupes `.ng` repliables (`.ng-t[aria-expanded]`), page active `aria-current="page"` + liseré d'accent | Toute nouvelle page s'ajoute dans `menu.py`, jamais dans le gabarit |
| Accroche de pilotage | `.pl-hero` : phrase `.pl-titre` (faits du tableau), suite, une action principale, preuves `.pl-preuve` | En tête d'un tableau de bord |
| Entonnoir | `ol.pl-marches` : quatre marches, nombre, libellé, taux depuis la marche précédente | Appel → RDV → devis → signature |
| Graphiques de pilotage | `pilotage._graphes` : 12 semaines (`pilotage.semaines`), petits multiples `.pl-multi` quand deux mesures n'ont pas la même échelle (appels et RDV), jamais deux axes ; `serie_temporelle(..., unite="nb")` pour des comptages ; barres d'entonnoir `.pl-barre` ; pile à échoir / en retard `.pl-pile` ; courbe `.pl-spark` ; anneau de reconquête `.pl-anneau`. Les widgets de Chiffres (`w/mensuel`, `w/objectif`, `w/pipeline`) sont réutilisés tels quels. |
| Visuels partagés | `prospection/templates/prospection/viz/` : `_segments.html` (barre à 100 %, `graphiques.segments`), `_barlist.html` (liste à barres, `graphiques.barlist`), `_anneau.html` ; colonnes simples `graphiques.colonnes` rendues par `suivi/_graphe.html`. Teintes `.t-s1`…`.t-s5` (identité, liée à l'entité, jamais au rang), `.t-ok/.t-warn/.t-bad` (état, toujours avec un libellé), `.t-gris`. Données dans `prospection/services/visuels.py` et `suivi/services/visuels.py`. Un graphique vide ne s'affiche pas : la page garde son message d'état vide. Séquences : contacts en cours et taux de réponse ; campagne : entonnoir de l'établissement trouvé au client ; liste des campagnes : barre d'avancement par ligne. |
| Graphique | `{% include "suivi/_graphe.html" with g=… %}`, données par `services/graphiques.py` (`serie_temporelle`, `anneau`, `barres_horizontales`) | Barres, courbes, aires : un seul axe, info-bulle au survol, tableau des valeurs |

## 5. Mise en page

- Navigation latérale 248 px (`--nav-l`), réductible en icônes (68 px, choix gardé dans le navigateur) ; groupes Au quotidien, Vendre, Mesurer ouverts par défaut, Prospecter, Données, Réglages repliés, le groupe de la page en cours toujours ouvert ; contenu `.wrap` 1 240 px max ; espacement de base 4 px (gaps 4 · 6 · 8 · 12 · 16).
- Grilles : `.g2` (1,6 / 1), `.g2e` (moitiés), `.g3`. Rayons : voir « Verre » (16 px cartes, 9 px contrôles).
- Ombres : aucune sur les cartes. Seuls les éléments flottants (menu, barre collante) en ont une.

## 6. À faire / à éviter

**À faire**
- Une action principale par écran, visible sans défiler.
- Un état vide qui dit quoi faire, avec le lien pour le faire.
- Des montants en euros formatés (`|euros`, `|keur`), des dates `d/m` ou `d/m/Y`.
- Le même mot pour la même action d'un bout à l'autre (bouton, message de confirmation, fil d'activité).
- Le mouvement seulement en réponse à un geste (ouvrir, déplacer), et coupé par `prefers-reduced-motion`.

**À éviter**
- Dégradés ou ombres en dehors des jetons du verre ; cartes identiques à la chaîne ; émojis en guise d'icônes.
- Texte posé directement sur un fond très transparent : utiliser `--verre-fort` dès qu'il y a du texte dense (tableaux, champs, fenêtres).
- Une couche de thème qui écrase un liseré d'accent : les variantes (`.card.suivi`, `.card.nudge`, `.card.creneau`) sont redéclarées après le thème.
- Deux axes verticaux sur un même graphique : faire deux graphiques.
- Une couleur seule pour porter un sens (toujours un mot ou un chiffre avec).
- Des numéros (1, 2, 3) sur ce qui n'est pas une vraie suite ordonnée.
- Des formulaires de réglage affichés en permanence à côté de la tâche du jour : les replier (`<details>`).
- Des chiffres inventés ou de démonstration dans un écran réel.

## 7. Responsive

- ≤ 980 px : grilles sur une colonne. ≤ 760 px : menu en tiroir (bouton menu en haut à gauche, voile, Échap pour fermer), recherche sur toute la largeur, actions secondaires sous le texte.
- Cibles tactiles d'au moins 40 px sur les écrans utilisés au téléphone (Ma journée, Signaler, Agenda).
- Nombres jamais coupés (`td.n { white-space: nowrap }`), tableaux larges défilant dans `.tw`.

## 8. Consignes pour l'agent

- Réutiliser une classe existante avant d'en créer une. Avant d'en créer une, chercher son nom dans `app.css` et les gabarits : une classe générique (`.qui`, `.histo`) déjà prise ailleurs déforme l'autre écran. Préférer un nom propre au composant (`.gr-barre`, `.appelant`) ; toute nouvelle classe va dans `app.css`, groupée par module, avec ses variantes sombres si elle utilise une couleur.
- Jamais de couleur, taille ou rayon en dur hors de cette échelle.
- Textes : français, vouvoiement, phrases courtes, pas de jargon technique.
- Vérifier chaque écran rendu (capture) en clair, en sombre et à 375 px avant de livrer ; l'état vide aussi.
- Interface utilisable au clavier : focus visible, `aria-label` sur les boutons sans texte, `aria-current` sur l'élément actif.
