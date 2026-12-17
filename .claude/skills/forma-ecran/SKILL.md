---
name: forma-ecran
description: Créer ou modifier un écran de Forma Prospect (gabarit Django + app.css) dans le style de l'outil, puis le vérifier rendu. À utiliser pour tout travail d'interface dans ce dépôt.
---

# Écran Forma Prospect

1. Lire `docs/DESIGN.md` (jetons, composants, règles) et l'écran voisin le plus proche ; partir de ses classes.
2. Écrire d'abord ce que l'écran doit permettre en une phrase, et quelle est son action principale.
3. Logique dans `services/`, vue courte, gabarit sans calcul. Réutiliser les fonctions existantes (`_ctx`, `_retour_sur`, filtres `euros`, `keur`, `initiales`).
4. Écrire les tests (`python manage.py test prospection suivi agenda`) : chargement de l'écran, action principale, état vide.
5. Lancer le serveur de dev et faire des captures (Playwright) : ordinateur 1 360 px, téléphone 375 px, thème sombre. Regarder les captures et corriger avant de livrer :
   - hiérarchie : le titre et l'action principale se voient en premier ;
   - rien de coupé ni de chevauché, nombres sur une ligne ;
   - états vides et erreurs utiles ;
   - textes en français, vouvoiement, sans jargon.
6. Pour une revue approfondie, utiliser les compétences `ui-design-review:ui-review` puis `ui-design-review:ui-polish`.
