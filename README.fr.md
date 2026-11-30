[English](README.md) | [Français](README.fr.md)

# hybrid-msp-controlplane

**SaaS B2B hybride distribué via des partenaires infogérants (MSP) — revenus récurrents (MRR) avec immunité totale au Cloud Act américain.**

`hybrid-msp-controlplane` démontre la faisabilité industrielle d'un SaaS B2B dont le **Control Plane** tourne dans le cloud (multi-tenant, métadonnées uniquement) tandis que le **Data Plane** reste on-premise chez la PME. Comme aucune donnée métier client — fichiers, tableurs, données financières, salariés — ne transite ni n'est stockée dans le control plane cloud, le produit est **immunisé contre le Cloud Act par construction**, et il est commercialisé via des infogérants (MSP) qui perçoivent une commission récurrente de 25 %.

## Résumé exécutif

- **Control Plane (cloud, multi-tenant, FastAPI + PostgreSQL en production / SQLite en test local automatisé)** gère uniquement : tenants, licences/abonnements (simulation MRR façon Stripe), rétrocessions MSP, registre de releases Docker signées (SHA-256 + HMAC-SHA256) et télémétrie de santé (ping / version / statut).
- **Data Plane (appliance on-premise)** détient 100 % des données métier : file de quarantaine SQLite **WAL**, consolidation write-back sous verrou exclusif **Mutex** avec validation humaine Double Écran, archives horodatées et **rollback < 2 s** (mesuré, voir ci-dessous).
- **Zéro port entrant / Pull-Only** : le pare-feu client n'ouvre rien. Le data plane initie des appels chiffrés sortants (mTLS simulé via l'en-tête `X-Client-Cert-Fingerprint`) à 03h00 pour vérifier sa licence et télécharger les **manifestes signés**, en vérifiant SHA-256 + HMAC-SHA256 avant toute application. Toute image altérée est rejetée avec une alerte tracée.
- **Économie du canal MSP** (calcul exact en `Decimal`, sans float) : setup logiciel **1 950 EUR** one-off (matériel financé séparément en leasing client → zéro capex éditeur), forfait réseau **490 EUR/mois**, commission MSP **25 % = 122,50 EUR/mois**, net éditeur **367,50 EUR/mois (75 %)**, LTV à 36 mois = **13 230 EUR**, **LTV/CAC = 37,8 > 30** avec un CAC indirect < 350 EUR (contre 1 500–2 000 EUR en vente directe).

## Architecture découplée Control Plane / Data Plane

```
                       ┌──────────────────────────────────────────────┐
   CLOUD (multi-tenant)│  CONTROL PLANE  FastAPI + PostgreSQL/SQLite │
                       │  tenants · licences/MRR · facturation MSP 25%│
                       │  registre de releases signées (SHA-256+HMAC) │
                       │  heartbeats de santé (ping/version/statut)   │
                       │  *** AUCUNE donnée métier client, jamais *** │
                       └───────────────▲──────────────────────────────┘
              8000 entrant (le seul   │  pull-only sortant, mTLS simulé
              port exposé de toute     │  nocturne 03h00 — AUCUN port entrant
              l'architecture)          │  ouvert sur le pare-feu client
                       ┌───────────────┴──────────────────────────────┐
   ON-PREM (PME/MSP)   │  DATA PLANE  pull_agent (sortant uniquement) │
                       │  file d'attente SQLite WAL (quarantaine)     │
                       │  MutexEngine → fusion Write-Back atomique    │
                       │  archive Master_AAAAMMJJ_HHMMSS + rollback<2s│
                       │  fichier maître (JSON/CSV/XLSX) — données   │
                       └──────────────────────────────────────────────┘
```

## Modèle de sécurité : immunité Cloud Act & zéro port entrant

1. **Rejet au niveau schéma** : chaque modèle Pydantic du Control Plane utilise `extra="forbid"` — tout champ inconnu ou métier dans une requête est rejeté en **HTTP 422**.
2. **Garde-fou de contenu** (`control_plane/security_guard.py`) : scan récursif des clés et valeurs signalant tableurs, données financières, IBAN, salaires, noms de salariés, pièces jointes → **HTTP 422/403**.
3. **mTLS simulé** : chaque appel d'agent doit porter `X-Client-Cert-Fingerprint` (SHA-256 du certificat client, un par tenant) → absent/malformé = **401**, non rattaché au tenant = **403**.
4. **Mises à jour pull-only** : le data plane n'ouvre **aucun port entrant** ; il tire à 03h00 en TLS sortant. Avant d'appliquer une image, il recalcule le **SHA-256** de l'artefact et vérifie la signature **HMAC-SHA256** du manifeste (comparaison à temps constant via `cryptography`) ; toute image corrompue, altérée ou non signée lève `TamperedImageError` et est rejetée avec alerte.

## Flux Write-Back à 3 barrières & synchronisation Mutex

```
 delta ──▶ [1] validation stricte (Pydantic + Decimal : pas de texte dans un
              prix, remise ≤ 20 %, aucun champ supplémentaire)
        ──▶ [2] quarantaine : SQLite WAL staging_writeback, statut
              PENDING_DOUBLE_SCREEN (horodatage + id opérateur)
        ──▶ [3] approve_batch (Double Écran humain)
              → verrou exclusif MutexEngine (thread + fichier inter-processus)
              → fusion atomique dans le fichier maître
              → archive horodatée Master_AAAAMMJJ_HHMMSS.json
              → rollback_to_previous_version() restaure l'état en < 2 s (mesuré)
```

## Économie unitaire MSP & pass-through matériel

| Poste | Valeur |
|---|---|
| Setup logiciel (one-off, HT) | **1 950 EUR** |
| Matériel | leasing côté client, dissocié → débours éditeur **0 EUR** |
| MRR forfait réseau (PME, par mois) | **490 EUR** |
| MRR forfait monoposte | 89 EUR |
| Commission récurrente MSP | **25 % = 122,50 EUR/mois** sur un forfait 490 EUR |
| Revenu net éditeur | **75 % = 367,50 EUR/mois** |
| CAC indirect via MSP | **< 350 EUR** (contre 1 500–2 000 EUR en direct) |
| LTV (36 mois) | **13 230 EUR** |
| LTV / CAC | **37,8 > 30** ✓ |

## Résultats de benchmark vérifiés (mesurés, jamais inventés)

Run `2026-11-30T20:45:20Z` sur cette machine (Windows 11, Python 3.14.7) via `python benchmarks/run_concurrency_benchmark.py` — table complète dans `benchmarks/CONCURRENCY_RESULTS.md` (suivi dans git volontairement) :

| Métrique | Valeur mesurée |
|---|---|
| Stress-test Mutex | 20 threads × 25 deltas = 500 enregistrements attendus / **500 écrits** |
| Écritures perdues | **0** |
| Corruption détectée | **false** |
| Temps mural | **15,9416 s** |
| Débit | **31,36 enregistrements/s** |
| Mode journal SQLite | `wal` |
| Acquisitions Mutex / contentions / attente max | 500 / 0 / **2,015 ms** |
| Version du maître après fusions | **346** |
| Archives horodatées créées | **16** |
| Rollback (5 runs) | moy. **0,002282 s**, max **0,003123 s** — tous **< 2 s** ✓ |

**État des tests : 30/30 tests pytest passés** (`python -m pytest -v`) — immunité Cloud Act, Mutex/rollback, rejet des images altérées en pull-only SHA-256, et économie MSP exacte en Decimal.

## Démarrage rapide

```bash
# 1. environnement virtuel local
python -m venv .venv && .venv/Scripts/pip install -r requirements.txt   # Windows
# python -m venv .venv && .venv/bin/pip install -r requirements.txt     # Linux/macOS

# 2. lancer le Control Plane
python -m uvicorn control_plane.app:app --host 0.0.0.0 --port 8000

# 3. lancer la suite de tests complète (doit être 100 % verte)
python -m pytest -v

# 4. lancer le vrai benchmark de concurrence + rollback
python benchmarks/run_concurrency_benchmark.py

# 5. agent pull-only du data plane (sortant uniquement, zéro port entrant)
python -m data_plane.pull_agent --once \
  --base-url http://localhost:8000 --tenant-id <tenant> --cert-fingerprint <64-hex>

# 6. Docker Compose (control plane exposé sur 8000 ; data plane exposé sur RIEN)
docker compose up --build
```

## Arborescence du dépôt

```
hybrid-msp-controlplane/
├── AGENTS.md                          # règles normatives (immunité Cloud Act, pull-only, 3 barrières)
├── README.md / README.fr.md           # ce document, miroir EN + FR
├── docs/EXECUTIVE_BRIEF_EN.md         # fiche de soutenance EMBA / COMEX d'une page
├── LICENSE                            # MIT
├── .gitattributes                     # fins de ligne LF partout
├── .gitignore                         # secrets, .venv, caches, bases locales — jamais commités
├── requirements.txt
├── pytest.ini
├── Dockerfile.controlplane            # exposé sur 8000 (seul port entrant)
├── Dockerfile.dataplane               # AUCUN port exposé — pull-only
├── docker-compose.yml
├── sql/control_plane_postgres_schema.sql
├── config/approved_vendor_list.json   # homologation matérielle Tier-1 (pass-through leasing)
├── config/mtls_policy.json            # rotation mTLS, empreinte par tenant, zéro port entrant
├── control_plane/                     # API FastAPI multi-tenant (métadonnées)
│   ├── models.py                      # Pydantic v2 strict (extra="forbid")
│   ├── security_guard.py              # inspecteur d'immunité Cloud Act
│   ├── database.py                    # SQLite (local/test) + aides de signature HMAC
│   └── app.py                         # endpoints REST
├── data_plane/                        # agent on-premise
│   ├── pull_agent.py                  # pull-only 03h00 + vérif SHA-256/HMAC (cryptography)
│   ├── mutex_engine.py                # verrou exclusif (thread + fichier), journalisé
│   ├── writeback_queue.py             # 3 barrières + archive + rollback < 2 s
│   └── unit_economics.py              # économie MSP exacte en Decimal
├── benchmarks/
│   ├── run_concurrency_benchmark.py
│   └── CONCURRENCY_RESULTS.md         # preuve mesurée — suivie dans git volontairement
└── tests/                             # pytest : immunité, mutex/rollback, pull/SHA-256, économie
```

## Licence

MIT — voir [LICENSE](LICENSE). Tous les tenants, MSP et données de ce dépôt sont synthétiques ; aucun secret réel ni donnée client n'est jamais commité.
