# Forma Prospect : langage visuel

Source de vérité pour tout nouvel écran (extrait de `prospection/static/prospection/app.css` et des écrans existants). Les écrans s'écrivent en gabarits Django + ce fichier CSS unique, sans framework ni bibliothèque.

## 1. Thème

**Sobre, dense, chaleureux : un outil de travail.** Fond neutre chaud, une seule couleur d'accent (le rouge FORMA'ST), des chiffres en Space Grotesk. L'écran sert une tâche ; la décoration n'apporte rien. Clair et sombre à parité.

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
| Widget | `section.widget` > `header.w-tete` + `.w-corps` ; options `.w-seg` (choix) et `.w-bascule` (oui/non) | Tableau de bord des chiffres uniquement |
| Chiffre clé | `.w-kpi` : libellé, valeur + pastille d'écart `.badge-e`, sous-texte, courbe `.w-tendance` (`graphiques.tendance`) | Inspiré des cartes KPI de Tremor |
| Jauge à repère | `.jauge` > `i` (avancement) + `b.repere` (rythme attendu) | Objectif face à un rythme |
| Frise | `ol.frise` > `li.frise-m.e-ok / e-proche / e-sous / e-encours`, info-bulle `.gr-bulle`, légende obligatoire | Un état par période (mois face au budget) |
| Liste à barres | `ol.barlist` (barre de fond `.barlist-b`, nom, montant, part) | Classements (meilleurs clients) |
| Graphique | `{% include "suivi/_graphe.html" with g=… %}`, données par `services/graphiques.py` (`serie_temporelle`, `anneau`, `barres_horizontales`) | Barres, courbes, aires : un seul axe, info-bulle au survol, tableau des valeurs |

## 5. Mise en page

- Navigation latérale 232 px ; contenu `.wrap` 1 240 px max ; espacement de base 4 px (gaps 4 · 6 · 8 · 12 · 16).
- Grilles : `.g2` (1,6 / 1), `.g2e` (moitiés), `.g3`. Rayon : `--radius` (8 px) pour les cartes, 6 px pour les boutons et champs, 20 px pour les pastilles.
- Ombres : aucune sur les cartes. Seuls les éléments flottants (menu, barre collante) en ont une.

## 6. À faire / à éviter

**À faire**
- Une action principale par écran, visible sans défiler.
- Un état vide qui dit quoi faire, avec le lien pour le faire.
- Des montants en euros formatés (`|euros`, `|keur`), des dates `d/m` ou `d/m/Y`.
- Le même mot pour la même action d'un bout à l'autre (bouton, message de confirmation, fil d'activité).
- Le mouvement seulement en réponse à un geste (ouvrir, déplacer), et coupé par `prefers-reduced-motion`.

**À éviter**
- Dégradés, ombres décoratives, cartes identiques à la chaîne, émojis en guise d'icônes.
  Exception unique : les widgets du tableau de bord des chiffres (`.widget`, fond `.tdb-fond`) ont un effet verre (transparence, flou, reflet, ombre légère, coins de 18 px), à la demande de l'équipe. Ne pas l'étendre aux autres écrans.
- Deux axes verticaux sur un même graphique : faire deux graphiques.
- Une couleur seule pour porter un sens (toujours un mot ou un chiffre avec).
- Des numéros (1, 2, 3) sur ce qui n'est pas une vraie suite ordonnée.
- Des formulaires de réglage affichés en permanence à côté de la tâche du jour : les replier (`<details>`).
- Des chiffres inventés ou de démonstration dans un écran réel.

## 7. Responsive

- ≤ 980 px : grilles sur une colonne. ≤ 760 px : navigation en bandeau horizontal, actions secondaires sous le texte.
- Cibles tactiles d'au moins 40 px sur les écrans utilisés au téléphone (Ma journée, Signaler, Agenda).
- Nombres jamais coupés (`td.n { white-space: nowrap }`), tableaux larges défilant dans `.tw`.

## 8. Consignes pour l'agent

- Réutiliser une classe existante avant d'en créer une. Avant d'en créer une, chercher son nom dans `app.css` et les gabarits : une classe générique (`.qui`, `.histo`) déjà prise ailleurs déforme l'autre écran. Préférer un nom propre au composant (`.gr-barre`, `.appelant`) ; toute nouvelle classe va dans `app.css`, groupée par module, avec ses variantes sombres si elle utilise une couleur.
- Jamais de couleur, taille ou rayon en dur hors de cette échelle.
- Textes : français, vouvoiement, phrases courtes, pas de jargon technique.
- Vérifier chaque écran rendu (capture) en clair, en sombre et à 375 px avant de livrer ; l'état vide aussi.
- Interface utilisable au clavier : focus visible, `aria-label` sur les boutons sans texte, `aria-current` sur l'élément actif.
