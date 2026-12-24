# CashFlow Guardian

Assistant intelligent de prévision et de gestion des risques de trésorerie pour les PME, basé sur l'OCR et l'IA agentique.

![Python](https://img.shields.io/badge/Python-3.11%2B-1E3A5F)
![Flask](https://img.shields.io/badge/Flask-3.0-1E3A5F)
![React](https://img.shields.io/badge/React-18-1E3A5F)
![PostgreSQL](https://img.shields.io/badge/PostgreSQL-14%2B-1E3A5F)
![LangGraph](https://img.shields.io/badge/LangGraph-agents-F28C28)
![Ollama](https://img.shields.io/badge/Ollama-LLM%20local-F28C28)

---

## Sommaire

1. [Présentation](#1-présentation)
2. [Problématique et valeur pour les PME](#2-problématique-et-valeur-pour-les-pme)
3. [Fonctionnalités](#3-fonctionnalités)
4. [Architecture](#4-architecture)
5. [Chaîne de traitement des documents](#5-chaîne-de-traitement-des-documents)
6. [Les agents IA](#6-les-agents-ia)
7. [Moteurs de calcul déterministes](#7-moteurs-de-calcul-déterministes)
8. [Sécurité et confidentialité](#8-sécurité-et-confidentialité)
9. [Stack technique](#9-stack-technique)
10. [Structure du dépôt](#10-structure-du-dépôt)
11. [Installation et lancement](#11-installation-et-lancement)
12. [Configuration](#12-configuration)
13. [Tests](#13-tests)
14. [Parcours de démonstration](#14-parcours-de-démonstration)
15. [Référence de l'API](#15-référence-de-lapi)
16. [Tâches planifiées](#16-tâches-planifiées)
17. [Dépannage](#17-dépannage)
18. [Limites connues et pistes d'évolution](#18-limites-connues-et-pistes-dévolution)

---

## 1. Présentation

CashFlow Guardian est une application web qui combine vision par ordinateur, OCR et IA agentique pour :

1. extraire automatiquement les données financières des factures, reçus, relevés bancaires et fichiers Excel ;
2. les valider par un contrôle qualité déterministe suivi d'une revue humaine ;
3. calculer la trésorerie réelle et prévisionnelle ;
4. détecter les risques de trésorerie et les expliquer ;
5. simuler des scénarios et proposer des recommandations dont l'effet est vérifié ;
6. présenter l'ensemble dans un tableau de bord interactif et un rapport PDF.

Principe directeur : **les calculs et les décisions sont déterministes, l'IA sert à comprendre, enquêter et expliquer.** Aucun modèle de langage ne fixe un niveau de risque, ne valide une facture ou ne calcule un montant.

---

## 2. Problématique et valeur pour les PME

Une PME peut être rentable sur le papier et manquer de liquidités à une date donnée. Ses informations financières sont dispersées dans des PDF, des images et des fichiers Excel, ce qui rend l'anticipation difficile.

**Question traitée** : comment automatiser l'extraction et l'analyse d'informations financières issues de documents hétérogènes afin de prévoir les risques de trésorerie et de proposer des recommandations fiables et explicables ?

| Bénéfice | Comment |
|---|---|
| Gain de temps | Extraction automatique des champs clés, plus de ressaisie |
| Fiabilité | Contrôles déterministes et validation humaine obligatoire |
| Anticipation | Prévision jour par jour sur 7, 30, 60 et 90 jours |
| Décision | Simulations et recommandations testées avant d'être proposées |
| Confidentialité | OCR et modèle de langage exécutés en local |
| Contexte local | Dinar à 3 décimales, matricule fiscal, timbre fiscal, TVA 7/13/19 % |

---

## 3. Fonctionnalités

### 3.1 Utilisateurs et entreprises
- Inscription créant l'entreprise et son administrateur, authentification JWT (access et refresh).
- Trois rôles : administrateur, responsable financier, dirigeant.
- Isolation stricte des données entre entreprises : toute requête est filtrée par l'entreprise de l'utilisateur authentifié.
- Paramètres financiers : devise, seuils d'alerte et critique, horizon de prévision, tolérance de retard.

### 3.2 Documents
- Import multiple par glisser-déposer : PDF, images (PNG, JPEG, WEBP, TIFF), Excel (.xlsx) et CSV.
- Détection du vrai type de fichier par signature binaire, blocage des macros Excel et des archives piégées.
- Doublons exacts détectés par empreinte SHA-256, sans stocker le fichier deux fois.
- Statuts : importé, en traitement, à vérifier, validé, rejeté, doublon, échec, avec historique complet des changements.

### 3.3 OCR et extraction
- PDF natifs lus directement (texte et coordonnées), OCR uniquement pour les pages scannées.
- Prétraitement OpenCV : redimensionnement, niveaux de gris, suppression du bruit, correction d'inclinaison, amélioration du contraste (CLAHE), binarisation adaptative.
- Moteur OCR interchangeable : Tesseract par défaut, PaddleOCR en option.
- Classification du type de document, distinction facture client et facture fournisseur à partir du nom ou du matricule fiscal de l'entreprise.
- Score de confiance par document.

### 3.4 Validation et contrôle qualité
- Cohérence HT + TVA + timbre fiscal = TTC, taux de TVA inhabituels, dates incohérentes, montants négatifs ou anormaux.
- Doublon métier : même numéro de facture pour le même tiers, même avec un fichier différent.
- Détection de fournisseurs aux noms proches (fautes d'OCR), continuité des soldes d'un relevé.
- Trois niveaux : erreur bloquante, avertissement à confirmer, information.
- Correction manuelle des champs, tracée (ancienne valeur, nouvelle valeur, auteur, date).
- À la validation : création des fiches tiers, des factures et des transactions dans une seule transaction de base de données.

### 3.5 Trésorerie
- Trésorerie réelle : solde de référence (saisi ou issu d'un relevé) plus mouvements postérieurs, sans double comptage.
- Flux prévisionnels : factures ouvertes à leur échéance et flux récurrents (hebdomadaires, mensuels, trimestriels, annuels).
- Trésorerie prévisionnelle : `Solde(t) = Solde(t-1) + Entrées(t) - Sorties(t)`, avec statut par rapport aux seuils.
- Règlements partiels ou totaux de factures et rapprochement bancaire assisté (suggestions à trois niveaux de confiance, application toujours manuelle).

### 3.6 Détection des risques
Onze détecteurs : solde négatif, solde sous les seuils, stress de paiement client, créances échues, clients payant en retard, concentration des créances, factures fournisseurs groupées, dettes échues, dépenses inhabituelles, baisse progressive des liquidités, écart entre prévisions et réalisations. Les alertes ont un cycle de vie (ouverte, prise en compte, résolue) et se résolvent ou se rouvrent automatiquement d'une analyse à l'autre.

### 3.7 Simulation et recommandations
- Huit types d'hypothèses : retard d'un client, facture fournisseur payée immédiatement, encaissement d'une facture, hausse des dépenses, dépense ou entrée exceptionnelle, délai fournisseur négocié, report d'une dépense récurrente.
- Résultat avant et après, verdict, conséquences en langage clair et courbe comparative.
- Recommandations générées par règles, testées par le simulateur, puis assemblées en plan combiné et re-simulé en bloc.
- Décision humaine tracée (acceptée ou rejetée). Accepter ne déclenche aucune opération financière.

### 3.8 Tableau de bord et rapports
- Trésorerie actuelle, entrées et sorties comparées à la période précédente, courbe prévisionnelle, factures en attente et échues, risques, scénarios, recommandations.
- Filtres : période, fournisseur, client, catégorie de dépense, horizon.
- Export du rapport financier en PDF (généré à la volée, rien n'est stocké).

---

## 4. Architecture

```
                         +-----------------------------+
                         |   Frontend React (Vite)     |
                         |   Dashboard, revue, simul.  |
                         +--------------+--------------+
                                        | JSON / JWT
                         +--------------v--------------+
                         |        API Flask            |
                         |  blueprints + services      |
                         +--+----------+----------+----+
                            |          |          |
        +-------------------v+  +------v------+  +v------------------------+
        |   PostgreSQL       |  | Stockage    |  | Moteurs purs (sans Flask)|
        |   (multi-tenant)   |  | des fichiers|  | extraction, validation,  |
        +--------------------+  +-------------+  | treasury, risk,          |
                                                 | simulation,              |
                                                 | recommendation           |
                                                 +------------+-------------+
                                                              |
                                          +-------------------v------------------+
                                          | Agents LangGraph + Ollama (local)    |
                                          | Tesseract / PaddleOCR + OpenCV       |
                                          +--------------------------------------+
```

Organisation en couches :

- **API** (`app/api`) : routes, droits, validation des entrées.
- **Services** (`app/services`) : logique applicative, accès base de données, transactions.
- **Moteurs purs** (`app/extraction`, `validation`, `treasury`, `risk`, `simulation`, `recommendation`, `reporting`) : aucune dépendance à Flask ni à la base, donc testables isolément.
- **Modèles** (`app/models`) : SQLAlchemy 2.0, montants en `Numeric(15,3)`.

Les montants ne sont jamais manipulés en `float` pour le calcul : `Decimal` partout, au millime près.

---

## 5. Chaîne de traitement des documents

```
Import  ->  Extraction  ->  Contrôle qualité  ->  Revue humaine  ->  Enregistrement métier
(module 2)   (module 3)       (module 4)           (module 4)         factures, transactions
```

1. **Import** : type réel du fichier vérifié par signature, stockage isolé par entreprise, détection des doublons exacts.
2. **Extraction** : le Document Intelligence Agent choisit l'outil (PDF natif, OCR, tableur), classe le document, extrait les champs par règles, et sollicite le modèle local uniquement si les règles échouent.
3. **Contrôle qualité** : rapport d'erreurs, avertissements et informations.
4. **Revue humaine** : l'utilisateur compare l'original aux données, corrige, puis valide. Un avertissement doit être confirmé explicitement.
5. **Enregistrement** : création des tiers, factures et transactions. Réouverture possible (administrateur pour un document validé), sauf si la facture a déjà des règlements.

Exemple de sortie d'extraction :

```json
{
  "document_type": "SUPPLIER_INVOICE",
  "invoice_number": "F-2026-015",
  "supplier": "ABC Informatique",
  "invoice_date": "2026-12-10",
  "due_date": "2027-01-10",
  "total_ht": 4000.0,
  "tax": 760.0,
  "stamp_duty": null,
  "total_ttc": 4760.0,
  "currency": "TND"
}
```

---

## 6. Les agents IA

Les agents interviennent uniquement là où il faut raisonner, enquêter ou coordonner. Ils sont orchestrés par LangGraph et utilisent un modèle de langage local via Ollama. Chaque agent fonctionne aussi sans modèle de langage, en mode règles.

| Agent | Rôle | Graphe | Rôle du modèle de langage | Garde-fous |
|---|---|---|---|---|
| **Document Intelligence Agent** | Superviser la compréhension d'un document | `load_content`, `classify`, `parse`, `llm_refine` (conditionnel), `finalize` | Compléter les champs manquants, classer un document inconnu | Toute valeur proposée est rejetée si elle n'apparaît pas dans le texte du document |
| **Risk Detection Agent** | Enquêter sur les risques détectés et les expliquer | `select_focus`, `investigate`, `narrate`, `verify`, `finalize` | Rédiger l'explication de chaque risque | Le niveau de gravité est calculé par des règles et jamais modifié. Tout chiffre absent des faits fait rejeter le texte |
| **Recommendation Agent (planification)** | Construire un plan d'action | `diagnose`, `propose`, `simulate`, `compose`, `finalize` | Aucun : décisions par règles et par simulation | Une proposition qui n'améliore pas le solde minimum est écartée. Le plan combiné est re-simulé en bloc |
| **Recommendation Agent (narration)** | Rédiger la justification des actions | `narrate`, `verify`, `finalize` | Rédiger la justification | Même vérification des chiffres que ci-dessus |
| **Financial Analysis Agent** | Analyser la situation financière | Outils déterministes appelés par les agents ci-dessus (`resolve_balance`, `open_invoices`, `forecast`, `position`) | Aucun | Aucun chiffre n'est inventé : tout provient de requêtes et de calculs |

Mécanisme anti-hallucination commun : le texte produit par le modèle est analysé, tous ses nombres sont comparés aux faits fournis, et le texte est remplacé par une version générée par règles à la moindre incohérence. Le champ `source` (`llm` ou `rules`) indique l'origine de chaque explication.

Décision humaine : toute recommandation naît « proposée » et doit être acceptée ou rejetée par le responsable financier.

---

## 7. Moteurs de calcul déterministes

| Moteur | Rôle | Méthode |
|---|---|---|
| `app/validation` | Contrôle qualité | Règles pures, trois niveaux de gravité |
| `app/treasury` | Prévision | `Solde(t) = Solde(t-1) + Entrées(t) - Sorties(t)`, solde de fin de journée, calendrier de récurrences |
| `app/risk` | Détection | Règles métier, médiane des retards historiques par client, médiane et MAD pour les dépenses, pente et autonomie pour la baisse des liquidités, contrôle des prévisions passées |
| `app/simulation` | Scénarios | Application d'actions aux flux prévisionnels puis recalcul avec le même moteur que la prévision |
| `app/recommendation` | Plan d'action | Candidats par règles, évaluation par simulation, composition des actions les moins coûteuses d'abord |
| `app/reporting` | Dashboard et PDF | Agrégats et rendu vectoriel avec PyMuPDF |

---

## 8. Sécurité et confidentialité

- **Données hébergées localement** : OCR (Tesseract ou PaddleOCR) et modèle de langage (Ollama) tournent sur la machine. Aucun document n'est envoyé à un service externe.
- **Isolation multi-entreprises** : `company_id` provient toujours de l'utilisateur authentifié, jamais de la requête. Un objet d'une autre entreprise renvoie 404.
- **Authentification** : JWT avec rafraîchissement, vérification de l'utilisateur en base à chaque requête (un compte désactivé perd l'accès immédiatement), limitation de débit sur l'inscription, la connexion et les opérations coûteuses.
- **Mots de passe** : hachage PBKDF2-SHA256, politique de robustesse, temps de réponse constant en cas d'email inconnu.
- **Entrées** : validation Pydantic avec refus des champs inconnus, injection de rôle impossible à l'inscription.
- **Fichiers** : type réel contrôlé, nom d'origine jamais utilisé comme chemin, écriture atomique, chemin interne jamais exposé, en-têtes `nosniff` et CSP restrictive au téléchargement.
- **Intégrité financière** : montants en `Numeric(15,3)`, validation atomique, empreintes uniques contre les imports en double, historique d'audit des changements de statut et des corrections.
- **Décision humaine** : aucune validation ni recommandation n'est appliquée sans action explicite d'un utilisateur.

---

## 9. Stack technique

| Couche | Technologies |
|---|---|
| Backend | Python 3.11+, Flask 3, SQLAlchemy 2, Flask-Migrate, Flask-JWT-Extended, Flask-Limiter, Pydantic v2 |
| Base de données | PostgreSQL (SQLite en mémoire pour les tests) |
| Vision et OCR | OpenCV, PyMuPDF, Tesseract (PaddleOCR optionnel), openpyxl |
| IA agentique | LangGraph, Ollama (modèle `qwen2.5:3b` ou `llama3.1:8b` selon la machine) |
| Frontend | React 18, Vite, React Router 6, Recharts, Lucide |
| Tests | pytest (137 tests) |

---

## 10. Structure du dépôt

Le dépôt est unique : il contient **le backend (Flask) et le frontend (React)**.

```
cashflow-guardian/                    Dépôt unique (backend + frontend)
├── README.md                         Cette documentation
├── requirements.txt
├── config.py                         Configuration (variables d'environnement)
├── run.py                            Point d'entrée Flask
├── .env                              Secrets locaux (non versionné)
├── .gitignore
├── migrations/                       Migrations Alembic
├── scripts/
│   └── make_samples.py               Générateur de documents de test
├── app/                              Backend Flask (8 modules)
│   ├── api/                          Routes HTTP
│   ├── models/                       Modèles SQLAlchemy
│   ├── schemas/                      Schémas Pydantic
│   ├── services/                     Logique applicative
│   ├── extraction/                   OCR, OpenCV, parseurs, Document Intelligence Agent
│   ├── validation/                   Règles de contrôle qualité
│   ├── treasury/                     Moteur de prévision, récurrences, rapprochement
│   ├── risk/                         Détecteurs et Risk Detection Agent
│   ├── simulation/                   Moteur de simulation
│   ├── recommendation/               Moteur et Recommendation Agent
│   ├── reporting/                    Dashboard agrégé et rendu PDF
│   └── utils/                        Sécurité, base de données, fichiers, validation
├── tests/                            137 tests pytest (modules 1 à 8)
└── cashflow-guardian-ui/             Frontend React
    ├── package.json
    ├── vite.config.js                Proxy /api vers Flask (port 5000)
    ├── index.html
    └── src/
        ├── main.jsx
        ├── App.jsx
        ├── styles.css
        ├── lib/                      Client API, formats, constantes, hooks
        ├── context/                  Auth, notifications
        ├── components/               Design system, graphiques, layout
        └── pages/                    Connexion, inscription, dashboard, documents,
                                      factures, transactions, tiers, trésorerie,
                                      risques, simulations, recommandations, paramètres
```

---

## 11. Installation et lancement

### 11.1 Prérequis

| Outil | Version | Usage |
|---|---|---|
| Python | 3.11 ou plus | Backend |
| Node.js | 18 ou plus | Frontend |
| PostgreSQL | 14 ou plus | Base de données |
| Tesseract OCR | 5.x avec le pack de langue français | OCR des scans et images |
| Ollama | Dernière version | Modèle de langage local (optionnel) |

Sous Windows, Tesseract s'installe avec le programme d'installation UB Mannheim : cocher la langue **French** et noter le chemin de `tesseract.exe`.

### 11.2 Récupération du projet

```bash
git clone https://github.com/EmnaZaoui/cashflow-guardian.git
cd cashflow-guardian
```

### 11.3 Base de données PostgreSQL

Dans `psql` ou dans l'outil de requêtes de pgAdmin :

```sql
CREATE USER cashflow WITH PASSWORD 'cashflow_pwd_2026';
CREATE DATABASE cashflow_guardian OWNER cashflow ENCODING 'UTF8';
```

Choisir un mot de passe robuste hors environnement de développement.

### 11.4 Modèle de langage local (optionnel)

```bash
ollama pull llama3.1:8b
ollama list
```

Sans Ollama (ou avec `OLLAMA_ENABLED=false`), l'application fonctionne entièrement : les agents utilisent leurs règles et le champ `source` des explications vaut `rules`.

### 11.5 Backend

Depuis la racine du dépôt :

```bash
python -m venv .venv
```

Activation de l'environnement virtuel :

- Windows : `.venv\Scripts\activate`
- Linux ou macOS : `source .venv/bin/activate`

```bash
pip install -r requirements.txt
```

Générer deux secrets distincts (un pour `SECRET_KEY`, un pour `JWT_SECRET_KEY`) :

```bash
python -c "import secrets; print(secrets.token_hex(32))"
```

Créer le fichier `.env` à la racine (voir la [section 12](#12-configuration)), puis appliquer les migrations :

```bash
flask db upgrade
```

Démarrer l'API :

```bash
flask run
```

Vérification : `http://127.0.0.1:5000/api/v1/health` doit renvoyer `{"status":"ok","database":"up"}`.

### 11.6 Frontend

Dans un second terminal, depuis la racine du dépôt :

```bash
cd cashflow-guardian-ui
npm install
npm run dev
```

Ouvrir `http://localhost:5173`. Le serveur de développement Vite redirige `/api` vers `http://127.0.0.1:5000` (voir `vite.config.js`).

Build de production :

```bash
npm run build
npm run preview
```

---

## 12. Configuration

Fichier `.env` à la racine du dépôt (les variables facultatives ont une valeur par défaut) :

```env
# Obligatoires
SECRET_KEY=<secret hexadécimal de 64 caractères>
JWT_SECRET_KEY=<autre secret hexadécimal de 64 caractères>
DATABASE_URL=postgresql+psycopg2://cashflow:cashflow_pwd_2026@localhost:5432/cashflow_guardian
CORS_ORIGINS=http://localhost:3000,http://localhost:5173

# Authentification
JWT_ACCESS_MINUTES=30
JWT_REFRESH_DAYS=7

# Documents
MAX_UPLOAD_MB=10
MAX_FILES_PER_REQUEST=10

# Extraction
EXTRACTION_AUTO=true
EXTRACTION_ASYNC=true
OCR_ENGINE=auto
TESSERACT_CMD=C:\Program Files\Tesseract-OCR\tesseract.exe
TESSERACT_LANG=fra+eng

# Modèle de langage local
OLLAMA_ENABLED=true
OLLAMA_URL=http://localhost:11434
OLLAMA_MODEL=llama3.1:8b
```

| Variable | Rôle | Défaut |
|---|---|---|
| `OCR_ENGINE` | `auto`, `tesseract` ou `paddle` | `auto` |
| `EXTRACTION_ASYNC` | Traitement en arrière-plan | `true` |
| `OLLAMA_ENABLED` | Active le modèle de langage local | `false` |
| `OLLAMA_MODEL` | Modèle utilisé (doit être installé) | `qwen2.5:3b` |
| `VALIDATION_MAX_AMOUNT` | Montant au-delà duquel un avertissement est levé | `1000000` |
| `RISK_STRESS_DELAY_DAYS` | Retard client simulé dans le scénario de stress | `15` |
| `RISK_CONCENTRATION_MEDIUM` et `HIGH` | Seuils de concentration des créances | `0.40` et `0.60` |
| `RISK_EXPENSE_RATIO_MEDIUM` et `HIGH` | Seuils de hausse des dépenses | `1.5` et `2.0` |
| `RECO_SUPPLIER_DELAY_DAYS` | Délai fournisseur proposé | `30` |
| `RECO_DEFER_DAYS` | Report de dépense proposé | `30` |

Les autres seuils des modules de validation, de risque et de recommandation sont également paramétrables par variable d'environnement (voir `config.py`).

---

## 13. Tests

Depuis la racine du dépôt, environnement virtuel activé :

```bash
pytest -v
```

**137 tests** couvrent les huit modules : authentification et isolation, documents, extraction (avec documents générés à la volée), validation, trésorerie, risques, simulation et recommandations, dashboard et PDF. La suite utilise SQLite en mémoire et un dossier de stockage temporaire : aucune donnée de développement n'est touchée. Le test d'OCR réel est ignoré automatiquement si Tesseract n'est pas détecté.

---

## 14. Parcours de démonstration

1. **Créer l'entreprise** : inscription en deux étapes (entreprise puis compte administrateur).
2. **Renseigner la trésorerie** : dans Trésorerie, onglet Solde et position, saisir le solde actuel. Dans Flux récurrents, ajouter loyer et salaires.
3. **Générer des documents de test** :
   ```bash
   python scripts/make_samples.py --company "NOM EXACT DE L'ENTREPRISE"
   ```
   Le nom doit être celui saisi à l'inscription : il permet de distinguer factures émises et reçues. Le dossier `samples/` contient des factures PDF natives, un faux scan incliné et bruité, un reçu, un ticket, un relevé PDF, un relevé CSV et un fichier Excel.
4. **Importer et vérifier** : importer les fichiers dans Documents. Ouvrir un document « À vérifier », comparer l'original aux données, corriger si besoin, puis valider.
5. **Analyser** : consulter le tableau de bord, lancer Risques puis Analyser.
6. **Simuler** : dans Simulations, tester « le client principal paie avec 15 jours de retard ».
7. **Décider** : générer les recommandations, accepter ou rejeter.
8. **Exporter** : télécharger le rapport PDF depuis le tableau de bord.

Résultat attendu pour l'exemple du cahier des charges : solde de 20 000, facture fournisseur de 15 000 à J+5, facture client de 10 000 à J+7, salaires de 8 000 à J+12. La prévision affiche 5 000, puis 15 000, puis 7 000.

---

## 15. Référence de l'API

Préfixe commun : `/api/v1`. Toutes les routes, sauf l'inscription, la connexion et `health`, exigent un jeton `Authorization: Bearer <access_token>`. Les erreurs suivent un format uniforme :

```json
{ "error": { "code": "validation_error", "message": "Données invalides.", "details": [] } }
```

Légende des rôles : **A** administrateur, **F** responsable financier, **D** dirigeant (lecture et simulation).

| Domaine | Endpoint | Méthode | Rôles |
|---|---|---|---|
| Authentification | `/auth/register`, `/auth/login` | POST | Public |
| | `/auth/refresh` | POST | Jeton de rafraîchissement |
| | `/auth/me`, `/auth/change-password` | GET, POST | Tous |
| Entreprise | `/company`, `/company/settings` | GET | Tous |
| | `/company` | PATCH | A |
| | `/company/settings` | PATCH | A, F |
| Utilisateurs | `/users`, `/users/<id>` | GET, POST, PATCH | A |
| Documents | `/documents` | GET | Tous |
| | `/documents` | POST (multipart) | A, F |
| | `/documents/<id>`, `/documents/<id>/file` | GET | Tous |
| | `/documents/<id>` | PATCH | A, F |
| | `/documents/<id>` | DELETE | A |
| | `/documents/<id>/validate`, `reject`, `reprocess` | POST | A, F |
| Validation | `/documents/<id>/checks` | GET | Tous |
| | `/documents/<id>/extracted-data` | PATCH | A, F |
| | `/documents/<id>/mark-duplicate` | POST | A, F |
| | `/documents/<id>/reopen` | POST | A, F (validé : A) |
| Registres | `/parties`, `/invoices`, `/invoices/<id>`, `/transactions` | GET | Tous |
| | `/parties/<id>` | PATCH | A, F |
| | `/invoices/<id>/payments` et `/<payment_id>` | POST, DELETE | A, F |
| Trésorerie | `/treasury/position`, `/treasury/balance`, `/treasury/forecast`, `/treasury/forecast/summary` | GET | Tous |
| | `/treasury/balance` | POST | A, F |
| | `/treasury/balance/snapshots` | GET, DELETE | Tous (DELETE : A, F) |
| | `/recurring-flows` | GET, POST, PATCH, DELETE | Lecture : tous. Écriture : A, F |
| | `/treasury/reconciliation/suggestions` | GET | Tous |
| | `/treasury/reconciliation/apply` | POST | A, F |
| Risques | `/risks/analyze` | POST | A, F |
| | `/risks/assessments`, `/assessments/latest`, `/assessments/<id>`, `/summary`, `/risks`, `/risks/<id>` | GET | Tous |
| | `/risks/assessments/<id>/explain`, `/risks/<id>/acknowledge`, `/risks/<id>/resolve` | POST | A, F |
| Simulations | `/simulations`, `/simulations/<id>`, `/simulations/scenario-types` | GET | Tous |
| | `/simulations` | POST | Tous |
| | `/simulations/<id>` | DELETE | A, F ou auteur |
| Recommandations | `/recommendations`, `/recommendations/<id>`, `/runs`, `/runs/latest`, `/runs/<id>` | GET | Tous |
| | `/recommendations/generate`, `/runs/<id>/explain`, `/<id>/accept`, `/<id>/reject` | POST | A, F |
| Dashboard | `/dashboard`, `/dashboard/filters` | GET | Tous |
| Rapport | `/reports/financial.pdf` | GET | Tous |
| Supervision | `/health` | GET | Public |

Filtres du dashboard et du rapport : `date_from`, `date_to`, `supplier_id`, `customer_id`, `category`, `horizon` (7, 30, 60 ou 90).

---

## 16. Tâches planifiées

Deux commandes sont prévues pour une exécution périodique (Planificateur de tâches Windows ou cron) :

```bash
# Analyse des risques de toutes les entreprises actives (une fois par jour)
flask risks analyze-all
flask risks analyze-all --explain

# Traitement des documents en attente, ou remise en file après un arrêt du serveur
flask extraction process-pending
```

---

## 17. Dépannage

| Symptôme | Cause probable et solution |
|---|---|
| Document en échec : Tesseract introuvable | `TESSERACT_CMD` mal renseigné dans `.env` (sans guillemets) |
| Document en échec : erreur de langue Tesseract | Pack de langue français non installé |
| Facture classée fournisseur avec avertissement | Le nom de l'entreprise n'apparaît pas dans le document : vérifier le nom ou renseigner le matricule fiscal |
| Avertissement « modèle local indisponible » | Ollama arrêté ou modèle non téléchargé : l'application continue en mode règles |
| Document bloqué en traitement | Serveur arrêté pendant l'extraction : lancer `flask extraction process-pending` |
| Prévision partant de 0 avec avertissement | Aucun solde connu : saisir le solde ou valider un relevé bancaire comportant les soldes |
| Erreur de connexion à l'API depuis l'interface | Backend non démarré, ou port différent de 5000 dans `vite.config.js` |
| Erreur au démarrage : configuration manquante | Variable obligatoire absente du fichier `.env` |

---

## 18. Limites connues et pistes d'évolution

**Limites actuelles**

- Une seule devise par entreprise : les factures et transactions dans une autre devise sont ignorées avec un avertissement, sans conversion.
- Les avoirs (montants négatifs) ne sont pas gérés.
- Un petit modèle local peut échouer sur des documents très atypiques : dans ce cas, la revue humaine reste la référence.
- Le solde est un solde de fin de journée : l'ordre des mouvements d'une même journée n'est pas deviné.
- L'extraction par règles est optimisée pour des documents en français au format courant tunisien.

**Pistes d'évolution**

- Déploiement : conteneurs Docker, serveur WSGI de production, sauvegardes PostgreSQL.
- Intégration de modèles de vision-langage locaux pour les documents les plus difficiles.
- Gestion multi-devises avec taux de change.
- Notifications par e-mail des alertes critiques.
- Connecteurs bancaires et export comptable.

---

## Licence et usage

Projet à vocation académique et professionnelle. Les prévisions et simulations sont des estimations, et les recommandations sont des propositions à valider par le responsable financier.