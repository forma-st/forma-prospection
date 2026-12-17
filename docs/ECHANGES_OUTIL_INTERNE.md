# Échanges entre Forma Prospect et l'outil interne

Contrat d'interface à implémenter **côté outil interne** (devis, factures, hébergé sur Clever Cloud). Forma Prospect reste un outil séparé : aucun code partagé, seulement les appels décrits ici. Ce document peut être donné tel quel à la session Claude Code qui développe l'outil interne.

## Principes

1. **Chaque outil reste maître de ses données.**
   - Outil interne : clients facturés, devis, factures, paiements.
   - Forma Prospect : prospects, contacts, affaires, actions commerciales.
2. **Forma Prospect appelle, l'outil interne répond.** Forma Prospect tourne sur un poste du bureau (accès distant par Tailscale) : il n'est pas joignable depuis Clever Cloud. Il n'y a donc ni webhook ni appel dans l'autre sens : Forma Prospect lit les changements toutes les heures et envoie les pré-devis.
3. **Pas de suppression à distance.** Forma Prospect ne modifie ni ne supprime rien dans l'outil interne, sauf la création de pré-devis.
4. **Clé de rapprochement des clients : le SIREN.** À défaut, le nom normalisé (minuscules, sans accents ni ponctuation).

## Authentification

- En-tête `Authorization: Bearer <jeton>`, un jeton par application, révocable.
- Côté Forma Prospect : `OUTIL_INTERNE_URL` et `OUTIL_INTERNE_JETON` dans `.env`, jamais dans le code.
- HTTPS obligatoire. Réponses en JSON, dates ISO 8601, montants en euros HT, en chaînes décimales (`"1250.00"`).

## 1. Créer un pré-devis (Forma Prospect → outil interne)

Quand une affaire est gagnée, ou sur le bouton « Préparer le devis » de la fiche affaire.

`POST /api/v1/pre-devis`

```json
{
  "reference_externe": "FP-AFF-42",
  "client": {
    "siren": "123456789",
    "nom": "EHPAD Les Tilleuls",
    "adresse": "12 rue des Lilas",
    "code_postal": "10000",
    "ville": "Troyes"
  },
  "contact": {"nom": "Mme Martin", "fonction": "Directrice", "email": "…", "telephone": "…"},
  "intitule": "Recyclage MAC SST, 8 personnes",
  "montant_estime_ht": "1250.00",
  "suivi_par": "matthieu",
  "apporte_par": "fabrice",
  "note": "Souhaite une session en mars, de préférence le mardi."
}
```

- **Idempotent** sur `reference_externe` : un second envoi renvoie le même pré-devis (200) au lieu d'en créer un autre.
- Réponse 201 : `{"id": "…", "numero": "PD-2027-0012", "url": "https://…/devis/…"}`. Forma Prospect affiche le lien sur la fiche affaire.
- Le pré-devis reste un brouillon : l'équipe le complète et l'émet dans l'outil interne.

## 2. Lire les devis (outil interne → Forma Prospect)

`GET /api/v1/devis?modifie_depuis=2027-01-15T08:00:00Z`

```json
{
  "resultats": [{
    "id": "…", "numero": "D-2027-0031", "reference_externe": "FP-AFF-42",
    "client_siren": "123456789", "client_nom": "EHPAD Les Tilleuls",
    "date": "2027-01-16", "montant_ht": "1180.00",
    "statut": "envoye",
    "modifie_le": "2027-01-16T10:12:00Z"
  }],
  "suivant": null
}
```

- `statut` : `brouillon`, `envoye`, `accepte`, `refuse`, `expire`.
- Effet dans Forma Prospect : l'affaire liée (par `reference_externe`, sinon par le numéro de devis noté sur l'affaire) passe en « Devis envoyé » ou « Gagnée ». Un refus est **signalé**, jamais appliqué seul : la perte demande un motif.
- Pagination par `suivant` (URL de la page suivante, ou `null`).

## 3. Lire les factures et les paiements

`GET /api/v1/factures?modifie_depuis=…`

```json
{
  "resultats": [{
    "id": "…", "numero": "F-2027-0108", "devis_numero": "D-2027-0031",
    "client_siren": "123456789", "client_nom": "EHPAD Les Tilleuls",
    "client_public": true,
    "date": "2027-03-20", "echeance": "2027-04-19",
    "montant_ht": "1180.00", "montant_ttc": "1416.00",
    "reste_du_ttc": "1416.00",
    "statut": "emise",
    "modifie_le": "2027-03-20T17:40:00Z"
  }],
  "suivant": null
}
```

- `statut` : `emise`, `payee`, `partiellement_payee`, `annulee` (les avoirs ont un montant négatif).
- `client_public` permet d'appliquer le délai global de paiement (30 jours, 50 jours pour les établissements publics de santé) et les intérêts moratoires.
- Effet dans Forma Prospect : chiffre d'affaires facturé et encaissé, comparaisons M-1 et N-1, écart au budget, impayés et relances (J+7, J+15, J+30, J+90).

## 4. Vérifier la connexion

`GET /api/v1/etat` → `{"ok": true, "version": "…"}`. Affiché dans Paramètres de Forma Prospect.

## En attendant l'API

Le lot 2 démarre avec l'**export CSV des factures de Pennylane**, importé dans Forma Prospect. Quand l'API existera, la même logique lira l'API à la place de l'export : seule la source change.

## Ordre conseillé côté outil interne

1. Jeton d'accès et `GET /api/v1/etat`.
2. `GET /api/v1/factures` (débloque le pilotage et les impayés).
3. `GET /api/v1/devis`.
4. `POST /api/v1/pre-devis`.
