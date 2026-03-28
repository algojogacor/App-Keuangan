# ARCHITECTURE.md — FinTrack PWA: System Blueprint

> **Status:** LOCKED FOUNDATION v2 — Patched 2026-03-28 (5 architectural holes sealed).
> **Last Updated:** 2026-03-28
> **Audience:** Principal Engineer, any contributor joining mid-build.

---

## Table of Contents

1. [Project Vision & Constraints](#1-project-vision--constraints)
2. [High-Level System Diagram (Data Flow)](#2-high-level-system-diagram-data-flow)
3. [Open-Source Tech Stack Decision Rationale](#3-open-source-tech-stack-decision-rationale)
4. [Local-First Database Architecture](#4-local-first-database-architecture)
   - 4.1 [Dexie.js Schema (Browser / IndexedDB)](#41-dexiejs-schema-browser--indexeddb)
   - 4.2 [MongoDB Schema (Cloud / Source of Truth)](#42-mongodb-schema-cloud--source-of-truth)
5. [Offline-to-Online Synchronization Strategy](#5-offline-to-online-synchronization-strategy)
   - 5.1 [Last-Write-Wins (LWW) Conflict Resolution](#51-last-write-wins-lww-conflict-resolution)
   - 5.2 [Background Sync Pipeline](#52-background-sync-pipeline)
   - 5.3 [Initial Pull Sync (Fresh Device / OOM Prevention)](#53-initial-pull-sync-fresh-device--oom-prevention)
   - 5.4 [Service Worker Caching Strategy](#54-service-worker-caching-strategy)
6. [Financial Domain Rules ("The Law")](#6-financial-domain-rules-the-law)
   - 6.1 [Double-Entry Accounting Principles](#61-double-entry-accounting-principles)
   - 6.2 [Monetary Precision](#62-monetary-precision)
   - 6.3 [Transaction Types](#63-transaction-types)
   - 6.4 [Split Expense Engine](#64-split-expense-engine)
   - 6.5 [Multi-Currency & Auto-Conversion](#65-multi-currency--auto-conversion)
   - 6.6 [JSON-Based Budgeting Rule Engine](#66-json-based-budgeting-rule-engine)
7. [Free OCR Pipeline Architecture](#7-free-ocr-pipeline-architecture)
8. [Security Architecture](#8-security-architecture)
   - 8.1 [Authentication: NextAuth.js + WebAuthn](#81-authentication-nextauthjs--webauthn)
   - 8.2 [FastAPI JWT Verification (Cross-Service Auth)](#83-fastapi-jwt-verification-cross-service-auth)
   - 8.3 [Data Security](#82-data-security)
9. [API Contract (FastAPI)](#9-api-contract-fastapi)
10. [FastAPI Deployment: 512MB RAM Constraint](#10-fastapi-deployment-512mb-ram-constraint)
11. [Frontend Aesthetic System](#11-frontend-aesthetic-system)
12. [Implementation Phases](#12-implementation-phases)

---

## 1. Project Vision & Constraints

**What we are building:** An enterprise-grade, Offline-First Progressive Web App (PWA) personal finance tracker targeting Gen Z users. It must work fully without internet, sync intelligently when online, and proactively consult — not just record.

**Hard Constraints (non-negotiable):**
- 100% free and open-source technology stack. Zero paid SaaS, zero credit card required.
- All monetary values stored as integers (IDR: full value in rupiah, USD: cents). Never `float`.
- The app must be installable, function fully offline, and sync seamlessly in the background.
- OCR must use only Tesseract.js (browser) or PaddleOCR (server). Never Google Vision, AWS Textract.
- Authentication uses NextAuth.js + WebAuthn only. Never Auth0, Clerk, Firebase Auth.

---

## 2. High-Level System Diagram (Data Flow)

```
┌─────────────────────────────────────────────────────────────────────────────┐
│                          CLIENT (Browser / PWA)                             │
│                                                                             │
│  ┌──────────────────────┐      ┌──────────────────────────────────────┐    │
│  │   Next.js UI Layer   │      │         Service Worker               │    │
│  │  (React + Shadcn UI) │      │  - Cache: Stale-While-Revalidate     │    │
│  │  Framer Motion       │◄────►│  - Background Sync Queue             │    │
│  │  Zustand (UI State)  │      │  - Push Notifications                │    │
│  └──────────┬───────────┘      └──────────────┬───────────────────────┘    │
│             │                                 │                             │
│             ▼                                 ▼                             │
│  ┌──────────────────────────────────────────────────────────────────────┐  │
│  │                    Dexie.js  (IndexedDB)                             │  │
│  │  Local Source of Truth while OFFLINE                                 │  │
│  │  Tables: transactions, accounts, categories, sync_queue,             │  │
│  │          exchange_rates, budget_rules, ocr_queue, merchant_map       │  │
│  └──────────────────────────┬───────────────────────────────────────────┘  │
│                             │  useLiveQuery (reactive reads)               │
│                             ▼                                               │
│  ┌──────────────────────────────────────────────────────────────────────┐  │
│  │          Sync Engine (foreground + background)                       │  │
│  │  1. On mutation → write to Dexie, push to sync_queue                 │  │
│  │  2. On connectivity → flush sync_queue → POST /api/sync/batch        │  │
│  │  3. On server response → apply LWW conflict resolution               │  │
│  └──────────────────────────────────────────────────────────────────────┘  │
└─────────────────────────────────────────────────────────────────────────────┘
                              │  HTTPS / REST
                              ▼
┌─────────────────────────────────────────────────────────────────────────────┐
│                      BACKEND  (FastAPI / Python)                            │
│                                                                             │
│  ┌─────────────────┐  ┌──────────────────┐  ┌────────────────────────┐    │
│  │  /api/sync      │  │  /api/ocr        │  │  /api/exchange-rates   │    │
│  │  Batch upsert   │  │  PaddleOCR       │  │  Frankfurter API proxy │    │
│  │  LWW resolution │  │  receipt parser  │  │  Hourly cron worker    │    │
│  └────────┬────────┘  └────────┬─────────┘  └──────────┬─────────────┘    │
│           │                   │                         │                  │
│           └───────────────────▼─────────────────────────┘                  │
│                               │                                             │
│                    ┌──────────▼──────────┐                                 │
│                    │   MongoDB Atlas M0   │                                 │
│                    │   (Free Tier)        │                                 │
│                    │   Source of Truth    │                                 │
│                    │   for conflict res.  │                                 │
│                    └─────────────────────┘                                 │
└─────────────────────────────────────────────────────────────────────────────┘
                              │
                              ▼
                 ┌────────────────────────┐
                 │  Frankfurter API       │
                 │  (ECB, no API key)     │
                 │  https://frankfurter.  │
                 │  dev/latest            │
                 └────────────────────────┘
```

**Data Lifecycle (complete flow):**

```
User Action → Zustand optimistic update → Dexie.js write (sync_status: 0)
    → Service Worker detects online → Flush sync_queue → FastAPI /sync/batch
    → MongoDB upsert with LWW → Server returns canonical record
    → Dexie.js updated (sync_status: 1) → Zustand rehydrated via useLiveQuery
```

---

## 3. Open-Source Tech Stack Decision Rationale

| Layer | Technology | Rationale | Alternative Rejected |
|---|---|---|---|
| **Frontend Framework** | Next.js 14 (App Router) | SSR for auth pages, RSC for perf, best PWA support via `next-pwa` | Vite/CRA (no SSR); Remix (weaker PWA) |
| **UI Components** | Shadcn UI + TailwindCSS | Copy-owned, no runtime overhead, fully customizable | Chakra UI (runtime), MUI (opinionated) |
| **Animations** | Framer Motion | Declarative, performant, gesture support for mobile | GSAP (paid commercial), CSS-only (no gestures) |
| **State Management** | Zustand | Minimal boilerplate, works seamlessly with Dexie's `useLiveQuery` | Redux (verbose), Jotai (less ecosystem) |
| **Local Database** | Dexie.js (IndexedDB) | Best-in-class IndexedDB wrapper, reactive queries, Dexie Cloud (future) | localForage (no reactive), PouchDB (CouchDB dependency) |
| **Backend** | FastAPI (Python) | Async, automatic OpenAPI docs, superior for PaddleOCR integration | NestJS (requires Node, less natural for OCR) |
| **Cloud Database** | MongoDB Atlas M0 | Free tier, Decimal128 native support for money, flexible schema | PostgreSQL (Atlas M0 free but smaller; Supabase free tier limited) |
| **Authentication** | NextAuth.js v5 | OSS, built-in session handling, WebAuthn adapter available | Auth0/Clerk (paid SaaS), Firebase Auth (Google lock-in) |
| **Biometric Auth** | WebAuthn (browser API) | W3C standard, zero dependency, works with FaceID/Fingerprint | Custom crypto (insecure), TouchID SDK (iOS only) |
| **In-Browser OCR** | Tesseract.js (WASM) | Full in-browser, no server round-trip, no API key | Google Vision (paid), AWS Textract (paid) |
| **Server OCR** | PaddleOCR (Python) | Best open-source receipt OCR accuracy, GPU-optional | Tesseract (Python) (lower accuracy on receipts) |
| **Currency API** | Frankfurter API | Open-source, ECB data, no key, no rate limits | ExchangeRate-API (free tier limited), Open Exchange Rates (paid) |
| **Caching** | In-memory (Python) + Dexie | Sufficient for exchange rates; no infra needed | Upstash Redis (free but external service) |
| **PWA** | next-pwa (Workbox) | Maintained, Workbox-based, easy `next.config.js` integration | Manual Workbox (complex), vite-pwa (wrong framework) |

---

## 4. Local-First Database Architecture

### Mental Model

```
[User Action]
      │
      ▼
[Zustand: optimistic UI update]   ← instant, no loading spinner
      │
      ▼
[Dexie.js write]                  ← persisted locally, offline-safe
      │
      ├──► [useLiveQuery]          ← Zustand rehydrates from Dexie reactively
      │
      └──► [sync_queue push]      ← queued for background sync
                  │
                  ▼ (when online)
           [FastAPI /sync/batch]
                  │
                  ▼
           [MongoDB upsert + LWW]
                  │
                  ▼
           [Dexie sync_status = 1]
```

### 4.1 Dexie.js Schema (Browser / IndexedDB)

> **Monetary Rule:** All `amount` fields in Dexie are stored as **integers** (IDR in full rupiah, USD in cents).
> `35000` IDR = `35000`. `$3.50 USD` = `350`. Never use floats.

```typescript
// src/lib/db/schema.ts
import Dexie, { type EntityTable } from 'dexie';

// ─── Type Definitions ────────────────────────────────────────────────────────

export type SyncStatus = 0 | 1 | 2; // 0=pending, 1=synced, 2=conflict
export type TransactionType = 'expense' | 'income' | 'transfer';
export type TransactionSource = 'manual' | 'ocr' | 'api';
export type OcrQueueStatus = 'queued' | 'processing' | 'done' | 'failed';

export interface Transaction {
  id: string;                     // UUID v4, client-generated
  user_id: string;
  type: TransactionType;
  amount: number;                 // INTEGER — smallest unit (IDR: full value, USD: cents)
  currency: string;               // ISO 4217 e.g. "IDR", "USD"
  native_amount: number;          // INTEGER — in user's home currency
  native_currency: string;        // user's home currency
  exchange_rate: number;          // float ONLY for rate storage, never for money
  account_id: string;
  category_id: string;
  tags: string[];
  note: string;
  is_split: boolean;
  parent_id: string | null;
  split_items: SplitItem[];
  source: TransactionSource;
  raw_ocr_text?: string;
  ocr_merchant_name?: string;
  ocr_confidence?: number;        // 0.0–1.0; if < 0.8, flag for review
  ocr_flagged?: boolean;
  created_at: string;             // ISO 8601
  updated_at: string;             // ISO 8601 — used for LWW
  sync_status: SyncStatus;
  deleted_at: string | null;      // soft delete — never hard-delete locally
}

export interface SplitItem {
  id: string;
  category_id: string;
  amount: number;                 // INTEGER
  note?: string;
}

export interface Account {
  id: string;
  user_id: string;
  name: string;
  type: 'cash' | 'bank' | 'ewallet' | 'credit_card' | 'investment';
  currency: string;
  balance: number;                // INTEGER — derived, recalculated on sync
  color: string;                  // hex
  icon: string;
  is_active: boolean;
  created_at: string;
  updated_at: string;
  sync_status: SyncStatus;
}

export interface Category {
  id: string;
  user_id: string;
  name: string;
  icon: string;
  color: string;
  type: 'expense' | 'income';
  financial_type: 'need' | 'want' | 'investment';  // for smart analysis
  parent_id: string | null;
  created_at: string;
  updated_at: string;
  sync_status: SyncStatus;
}

export interface SyncQueueItem {
  id?: number;                    // auto-increment PK
  entity_type: 'transaction' | 'account' | 'category' | 'budget_rule';
  entity_id: string;
  // STRICT RULE: 'delete' is NOT a valid operation. All deletes are 'update' operations
  // that set deleted_at to an ISO 8601 timestamp. The server treats deleted_at != null
  // as a soft delete. Hard deletes DO NOT EXIST in this system — they break LWW and audit trails.
  operation: 'create' | 'update';
  payload: string;                // JSON.stringify of the full entity (including deleted_at if soft-deleted)
  created_at: string;
  retry_count: number;
}

// ─── Soft Delete Helper ───────────────────────────────────────────────────────
// The ONLY correct way to delete any entity:
//
//   await softDelete(db.transactions, transactionId);
//
// async function softDelete(table: Table, id: string): Promise<void> {
//   const now = new Date().toISOString();
//   await table.update(id, { deleted_at: now, updated_at: now, sync_status: 0 });
//   await db.sync_queue.add({
//     entity_type: 'transaction',
//     entity_id: id,
//     operation: 'update',              // ← always 'update', never 'delete'
//     payload: JSON.stringify(await table.get(id)),
//     created_at: now,
//     retry_count: 0,
//   });
// }

export interface ExchangeRate {
  id: string;                     // e.g. "USD_IDR_2026-03-28"
  base: string;
  target: string;
  rate: number;                   // float — only used for rate display/conversion
  fetched_at: string;
  valid_until: string;            // fetched_at + 1 hour
}

export interface BudgetRule {
  id: string;
  user_id: string;
  name: string;
  trigger: string;                // e.g. "expense_created"
  conditions: string;             // JSON string
  action: string;                 // e.g. "send_notification"
  is_active: boolean;
  created_at: string;
  updated_at: string;
  sync_status: SyncStatus;
}

export interface OcrQueue {
  id?: number;                    // auto-increment PK
  image_data: string;             // base64
  status: OcrQueueStatus;
  transaction_draft: string;      // JSON — partial transaction awaiting confirmation
  created_at: string;
  processed_at?: string;
  error?: string;
}

export interface MerchantMapping {
  merchant_name: string;          // PK — e.g. "STARBUCKS"
  canonical_name: string;         // e.g. "Starbucks"
  category_id: string;
  financial_type: 'need' | 'want';
  last_used: string;
}

// ─── Database Definition ─────────────────────────────────────────────────────

export class FinTrackDB extends Dexie {
  transactions!: EntityTable<Transaction, 'id'>;
  accounts!: EntityTable<Account, 'id'>;
  categories!: EntityTable<Category, 'id'>;
  sync_queue!: EntityTable<SyncQueueItem, 'id'>;
  exchange_rates!: EntityTable<ExchangeRate, 'id'>;
  budget_rules!: EntityTable<BudgetRule, 'id'>;
  ocr_queue!: EntityTable<OcrQueue, 'id'>;
  merchant_mappings!: EntityTable<MerchantMapping, 'merchant_name'>;

  constructor() {
    super('FinTrackDB');
    this.version(1).stores({
      transactions: 'id, user_id, type, account_id, category_id, created_at, updated_at, sync_status, deleted_at, parent_id',
      accounts:     'id, user_id, type, currency, sync_status',
      categories:   'id, user_id, type, financial_type, parent_id, sync_status',
      sync_queue:   '++id, entity_type, entity_id, operation, created_at',
      exchange_rates: 'id, base, target, fetched_at',
      budget_rules: 'id, user_id, trigger, is_active, sync_status',
      ocr_queue:    '++id, status, created_at',
      merchant_mappings: 'merchant_name, category_id',
    });
  }
}

export const db = new FinTrackDB();
```

### 4.2 MongoDB Schema (Cloud / Source of Truth)

> **Monetary Rule:** All `amount` fields in MongoDB use **Decimal128**. The FastAPI backend converts integers received from the client into `Decimal128` before writing. This is the canonical representation.

```javascript
// MongoDB Collection: transactions
{
  "_id": "uuid-v4-string",              // same as Dexie id
  "user_id": "uuid-v4-string",
  "type": "expense",                    // "expense" | "income" | "transfer"
  "amount": { "$numberDecimal": "35000.00" },       // Decimal128 — MANDATORY
  "currency": "IDR",
  "native_amount": { "$numberDecimal": "35000.00" }, // Decimal128
  "native_currency": "IDR",
  "exchange_rate": 1.0,                 // float — only for rate reference
  "account_id": "uuid-v4-string",
  "category_id": "food",
  "tags": ["lunch", "grab"],
  "note": "",
  "is_split": true,
  "parent_id": null,
  "split_items": [
    {
      "id": "uuid-split-1",
      "category_id": "food",
      "amount": { "$numberDecimal": "25000.00" },
      "note": "Nasi goreng"
    },
    {
      "id": "uuid-split-2",
      "category_id": "snack",
      "amount": { "$numberDecimal": "10000.00" },
      "note": "Es teh"
    }
  ],
  "meta": {
    "source": "ocr",                    // "manual" | "ocr" | "api"
    "note": "",
    "raw_ocr_text": "GRAB FOOD\n35,000\n..."
  },
  "ocr_metadata": {
    "merchant_name": "Grab Food",
    "canonical_name": "GrabFood",
    "confidence": 0.95,
    "flagged_for_review": false
  },
  "created_at": { "$date": "2026-03-28T00:00:00Z" },
  "updated_at": { "$date": "2026-03-28T00:00:00Z" }, // LWW KEY FIELD
  "deleted_at": null,
  "sync_version": 1                     // incremented on each server write
}

// MongoDB Collection: accounts
{
  "_id": "uuid-v4-string",
  "user_id": "uuid-v4-string",
  "name": "BCA Savings",
  "type": "bank",                       // "cash" | "bank" | "ewallet" | "credit_card" | "investment"
  "currency": "IDR",
  "balance": { "$numberDecimal": "5000000.00" },    // Decimal128 — derived, recalculated server-side
  "color": "#00FF88",
  "icon": "bank",
  "is_active": true,
  "created_at": { "$date": "2026-03-28T00:00:00Z" },
  "updated_at": { "$date": "2026-03-28T00:00:00Z" }
}

// MongoDB Collection: categories
{
  "_id": "food",
  "user_id": "uuid-v4-string",
  "name": "Food & Beverage",
  "icon": "🍜",
  "color": "#FF6B35",
  "type": "expense",
  "financial_type": "want",             // "need" | "want" | "investment"
  "parent_id": null,
  "created_at": { "$date": "2026-03-28T00:00:00Z" },
  "updated_at": { "$date": "2026-03-28T00:00:00Z" }
}

// MongoDB Collection: budget_rules
{
  "_id": "budget_alert_food",
  "user_id": "uuid-v4-string",
  "name": "Food Budget Alert",
  "trigger": "expense_created",
  "conditions": {
    "category_id": "food",
    "month_total_gt": "budget.food",
    "threshold_pct": 80                 // alert at 80% of budget
  },
  "action": "send_notification",
  "action_payload": {
    "title": "Food budget at 80%",
    "body": "You've spent {{spent}} of {{budget}} this month on Food."
  },
  "is_active": true,
  "created_at": { "$date": "2026-03-28T00:00:00Z" },
  "updated_at": { "$date": "2026-03-28T00:00:00Z" }
}

// MongoDB Collection: exchange_rates_cache (server-side)
{
  "_id": "USD_IDR",
  "base": "USD",
  "target": "IDR",
  "rate": 16250.50,
  "fetched_at": { "$date": "2026-03-28T12:00:00Z" },
  "valid_until": { "$date": "2026-03-28T13:00:00Z" }
}

// MongoDB Collection: merchant_mappings
{
  "_id": "STARBUCKS",
  "canonical_name": "Starbucks",
  "category_id": "coffee",
  "financial_type": "want",
  "last_used": { "$date": "2026-03-28T00:00:00Z" },
  "usage_count": 47
}

// MongoDB Indexes (mandatory for performance)
// transactions: { user_id: 1, created_at: -1 }
// transactions: { user_id: 1, updated_at: -1 }  ← LWW sync query
// transactions: { user_id: 1, account_id: 1, created_at: -1 }
// transactions: { parent_id: 1 }  ← split expense cascade
// transactions: { "meta.source": 1, "ocr_metadata.flagged_for_review": 1 }
```

---

## 5. Offline-to-Online Synchronization Strategy

### 5.1 Last-Write-Wins (LWW) Conflict Resolution

**Rule:** The record with the **most recent `updated_at` timestamp wins**. MongoDB (server) is the final arbiter for conflicts. The client always writes to Dexie first (optimistic), then the server reconciles.

```
CLIENT writes record A at T=100 (offline)
SERVER has record A at T=90

On sync:
  client_updated_at (100) > server_updated_at (90)
  → Server ACCEPTS client version, upserts with T=100
  → Client confirms: sync_status = 1

CONFLICT SCENARIO:
  client_updated_at (100) < server_updated_at (110)
  → Server WINS, returns server record
  → Client overwrites Dexie record with server version
  → sync_status = 1 (resolved, no user action needed)
  → Audit log: { resolved_at, winner: 'server', client_ts: 100, server_ts: 110 }
```

**LWW Algorithm (FastAPI):**

```python
# pseudo-code — backend/app/services/sync_service.py

async def upsert_with_lww(entity: dict, collection: Collection) -> dict:
    existing = await collection.find_one({"_id": entity["_id"]})

    if existing is None:
        # New record — insert directly
        await collection.insert_one(entity)
        return {"status": "created", "record": entity}

    client_ts = parse_iso(entity["updated_at"])
    server_ts = existing["updated_at"]  # already a datetime

    if client_ts >= server_ts:
        # Client wins — upsert
        await collection.replace_one({"_id": entity["_id"]}, entity, upsert=True)
        return {"status": "accepted", "record": entity}
    else:
        # Server wins — reject client, return server version
        return {"status": "rejected", "record": existing, "reason": "server_newer"}
```

**Client-side reconciliation:**

```typescript
// src/lib/sync/reconcile.ts

async function reconcileResponse(serverResponse: SyncResponse[]) {
  for (const response of serverResponse) {
    if (response.status === 'rejected') {
      // Server won — overwrite local Dexie record with server's canonical version
      const serverRecord = mapServerToLocal(response.record);
      await db.transactions.put({ ...serverRecord, sync_status: 1 });
    } else {
      // Client won or new record — just mark as synced
      await db.transactions.update(response.record.id, { sync_status: 1 });
    }
  }
}
```

### 5.2 Background Sync Pipeline

```
Trigger: navigator.onLine = true  OR  Service Worker 'sync' event fires
         (tag: 'fintrack-sync')

Step 1: Read all sync_queue items WHERE sync_status = 0, ORDER BY created_at ASC
Step 2: Batch into chunks of 50 items (avoid payload size limits)
Step 3: POST /api/sync/batch with JWT auth header
Step 4: For each item in server response:
          - status=accepted OR status=created → update Dexie sync_status=1, remove from sync_queue
          - status=rejected → apply LWW reconcile (server overwrites local)
          - status=error → increment retry_count; if retry_count >= 3, mark sync_status=2 (conflict)
Step 5: Notify UI via BroadcastChannel if any conflicts detected
```

**Service Worker Registration (background sync):**

```typescript
// src/app/sw.ts (next-pwa custom worker)

self.addEventListener('sync', (event: SyncEvent) => {
  if (event.tag === 'fintrack-sync') {
    event.waitUntil(flushSyncQueue());
  }
});

self.addEventListener('online', () => {
  // Trigger immediate sync when connectivity restored
  self.registration.sync.register('fintrack-sync');
});
```

### 5.3 Initial Pull Sync (Fresh Device / OOM Prevention)

**Problem:** A user with 2 years of transaction history (~10,000 records) logging in on a new device.
If the client requests all records at once: server serializes 10K MongoDB documents (~5–15MB JSON),
client tries to `JSON.parse()` 15MB in one shot → browser tab freezes or OOM-crashes on low-end phones.

**Solution:** Cursor-based paginated hydration, executed in phases, with yields between chunks.

```
Phase 1 — Metadata first (fast, small)
  GET /sync/full?type=accounts&limit=100         → max 100 accounts
  GET /sync/full?type=categories&limit=200       → max 200 categories
  GET /sync/full?type=budget_rules&limit=100     → max 100 rules
  → Write to Dexie immediately. UI is usable after this phase.

Phase 2 — Recent transactions (last 90 days, likely fits in one page)
  GET /sync/full?type=transactions&days=90&limit=500&cursor=null
  → Write 500 records to Dexie. Show last 90 days in UI.

Phase 3 — Historical data (background, chunked, low priority)
  Repeat until cursor = null:
    GET /sync/full?type=transactions&cursor=<last_id>&limit=500
    → Write chunk to Dexie
    → await new Promise(r => setTimeout(r, 50))  // yield to main thread
    → Update progress indicator: "Syncing history... 2,500 / 10,000"
  Total memory per chunk: ~500 records × ~600 bytes = ~300KB. Safe.
```

**Server endpoint spec:**
```
GET /sync/full

Query params:
  type      : 'transactions' | 'accounts' | 'categories' | 'budget_rules'
  limit     : integer, max 500 (server enforces — rejects > 500 with 400)
  cursor    : string | null  (last _id from previous page, MongoDB cursor)
  days      : integer | null (only for transactions — filter to last N days)

Response:
  {
    "data": [...],           // array of records, max 500
    "next_cursor": "uuid",   // null when no more pages
    "total_count": 10000,    // total for progress bar
    "page_count": 20         // ceil(total / limit)
  }
```

**Client hydration engine:**
```typescript
// src/lib/sync/initial-pull.ts

export async function performInitialPull(userId: string, accessToken: string): Promise<void> {
  const headers = { Authorization: `Bearer ${accessToken}` };

  // Phase 1: Metadata (blocking — UI waits)
  for (const type of ['accounts', 'categories', 'budget_rules'] as const) {
    const res = await fetch(`/api/v1/sync/full?type=${type}&limit=200`, { headers });
    const { data } = await res.json();
    await db[type as keyof FinTrackDB].bulkPut(data);  // Dexie bulkPut is batch-optimized
  }

  // Phase 2 & 3: Transactions (non-blocking background)
  let cursor: string | null = null;
  let totalSynced = 0;

  do {
    const url = cursor
      ? `/api/v1/sync/full?type=transactions&limit=500&cursor=${cursor}`
      : `/api/v1/sync/full?type=transactions&limit=500&days=90`;  // Phase 2: recent first

    const res  = await fetch(url, { headers });
    const { data, next_cursor, total_count } = await res.json();

    await db.transactions.bulkPut(data);     // write chunk
    totalSynced += data.length;
    cursor = next_cursor;

    // Yield to main thread — prevent janky UI during background sync
    await new Promise(r => setTimeout(r, 50));

    // Broadcast progress to UI
    new BroadcastChannel('fintrack-sync').postMessage({
      type: 'INITIAL_PULL_PROGRESS',
      synced: totalSynced,
      total: total_count,
    });

  } while (cursor !== null);
}
```

**Memory budget per chunk:**
- 500 transactions × ~600 bytes JSON avg = 300KB in JS heap
- Dexie `bulkPut` writes then releases references = GC-able
- Peak in-flight heap: ~2MB. Safe even on 1GB RAM phones.

### 5.4 Service Worker Caching Strategy

| Resource Type | Strategy | TTL |
|---|---|---|
| Next.js App Shell (HTML/JS/CSS) | **Cache First** | Until next deploy |
| API responses (`/api/categories`, `/api/accounts`) | **Stale-While-Revalidate** | 5 minutes |
| Exchange rates (`/api/rates`) | **Stale-While-Revalidate** | 1 hour |
| OCR WASM binary (Tesseract) | **Cache First** | Indefinite (versioned) |
| Transaction mutations (`/api/sync/*`) | **Network Only** → SW queues if offline | N/A |
| Static assets (fonts, icons) | **Cache First** | 30 days |

---

## 6. Financial Domain Rules ("The Law")

> These rules are immutable. Any code that violates these rules is a bug, not a feature.

### 6.1 Double-Entry Accounting Principles

- Every transaction **must** reference an `account_id`. No orphan transactions.
- **Expense:** Decreases account balance. `account.balance -= amount`
- **Income:** Increases account balance. `account.balance += amount`
- **Transfer:** Creates TWO linked records. A debit from `from_account` and a credit to `to_account`. Never a single record. Both reference a shared `transfer_group_id`.
- Account `balance` is **always recalculated** server-side by summing all non-deleted transactions. Never trust a client-sent balance.

### 6.2 Monetary Precision

```
RULE 1: Dexie stores integers (IDR: 35000, USD-cents: 350)
RULE 2: MongoDB stores Decimal128 (IDR: "35000.00", USD: "3.50")
RULE 3: Display layer converts: integer → Decimal → formatted string
RULE 4: Arithmetic is ALWAYS done in integers. Never add two floats for money.
RULE 5: Exchange rate conversion: result = Math.round(amount_integer * rate)
         e.g., 350 USD-cents * 16250.50 IDR/USD = Math.round(350 * 162.505) = 56877 IDR
RULE 6: Fractional currency (e.g., IDR has no cents): round half-up to nearest integer.
```

### 6.3 Transaction Types

```typescript
type TransactionType = 'expense' | 'income' | 'transfer';

// Transfer creates two linked transactions:
interface TransferPair {
  debit: Transaction;   // type='transfer', amount negative on from_account
  credit: Transaction;  // type='transfer', amount positive on to_account
  transfer_group_id: string; // shared UUID linking the pair
}

// ATM withdrawal example:
// debit:  { account_id: 'bca_savings', amount: -500000, type: 'transfer' }
// credit: { account_id: 'cash_wallet', amount: +500000, type: 'transfer' }
// This is NOT an expense. It moves money, not destroys it.
```

### 6.4 Split Expense Engine

```
Event-Driven Split Flow:

1. User creates split expense: { amount: 35000, splits: [{cat: food, 25000}, {cat: snack, 10000}] }
2. Validate: sum(split_items.amount) === transaction.amount (enforce this — throw if not)
3. Emit event: SPLIT_EXPENSE_CREATED
4. Write parent transaction: { is_split: true, split_items: [...], parent_id: null }
5. Write child transactions (one per split item):
     { parent_id: parent.id, category_id: split.category_id, amount: split.amount, is_split: false }
6. Store event in audit_log collection: { event, parent_id, split_count, created_at }

Delete cascade rule:
  DELETE parent → automatically soft-delete all children (deleted_at = now())
  NEVER hard-delete. Use soft deletes + deleted_at timestamp.

Correction rule:
  UPDATE parent splits → recalculate children → emit SPLIT_EXPENSE_UPDATED event
  → server reconciles child records, old children marked deleted, new ones created
```

### 6.5 Multi-Currency & Auto-Conversion

```
Storage Model:
  transaction.amount          = amount in WALLET's currency (integer)
  transaction.currency        = wallet's currency (e.g., "USD")
  transaction.native_amount   = amount converted to USER's home currency (integer)
  transaction.native_currency = user's home currency (e.g., "IDR")
  transaction.exchange_rate   = rate used at time of transaction (float, for reference only)

Conversion Flow:
  1. User adds $3.50 USD transaction to a USD wallet; home currency is IDR
  2. Look up cached rate: USD→IDR = 16250.50
  3. native_amount = Math.round(350 * 162.505) = 56877 IDR  (350 = $3.50 in cents)
  4. Store: { amount: 350, currency: "USD", native_amount: 56877, native_currency: "IDR" }

Rate Caching:
  - FastAPI cron job runs every hour: GET https://frankfurter.dev/latest?base=IDR
  - Stores result in MongoDB exchange_rates_cache collection
  - FastAPI serves /api/rates to client
  - Client caches in Dexie.exchange_rates (valid_until = fetched_at + 1 hour)
  - Offline conversion uses last cached rate (acceptable precision degradation)
```

### 6.6 JSON-Based Budgeting Rule Engine

```typescript
// Schema for a Budget Rule (stored in Dexie & MongoDB)
interface BudgetRule {
  id: string;
  trigger: 'expense_created' | 'income_created' | 'balance_below' | 'month_end';
  conditions: RuleCondition;
  action: RuleAction;
  action_payload: Record<string, string>;
  is_active: boolean;
}

interface RuleCondition {
  category_id?: string;           // optional filter
  account_id?: string;            // optional filter
  month_total_gt?: string;        // e.g., "budget.food" (resolves against user budgets)
  month_total_pct_gt?: number;    // e.g., 80 (80% of budget)
  balance_lt?: number;            // integer, account balance threshold
  amount_gt?: number;             // integer, single transaction threshold
}

type RuleAction = 'send_notification' | 'flag_transaction' | 'lock_category';

// Example rules:
const EXAMPLE_RULES: BudgetRule[] = [
  {
    id: "food_budget_80pct",
    trigger: "expense_created",
    conditions: { category_id: "food", month_total_pct_gt: 80 },
    action: "send_notification",
    action_payload: {
      title: "Food budget at 80%",
      body: "You've spent {{spent_formatted}} of {{budget_formatted}} on Food & Beverage this month."
    },
    is_active: true
  },
  {
    id: "wants_spending_alert",
    trigger: "expense_created",
    conditions: { financial_type: "want", month_total_pct_gt: 100 },
    action: "flag_transaction",
    action_payload: { flag_reason: "Over 'Wants' budget for the month" },
    is_active: true
  },
  {
    id: "low_balance_alert",
    trigger: "expense_created",
    conditions: { account_id: "cash_wallet", balance_lt: 50000 },
    action: "send_notification",
    action_payload: {
      title: "Low Cash Balance",
      body: "Your cash wallet has less than Rp 50,000 remaining."
    },
    is_active: true
  }
];

// Rule Engine Evaluation (runs client-side after every mutation)
// src/lib/finance/rule-engine.ts
async function evaluateRules(transaction: Transaction): Promise<void> {
  const activeRules = await db.budget_rules
    .where('is_active').equals(1)
    .and(r => r.trigger === 'expense_created')
    .toArray();

  for (const rule of activeRules) {
    if (await conditionsMet(rule.conditions, transaction)) {
      await executeAction(rule.action, rule.action_payload, transaction);
    }
  }
}
```

---

## 7. Free OCR Pipeline Architecture

**MANDATORY: Client-Side Compression Before Any Encoding**

A phone camera produces 3–8MB images. Base64 inflates by ~33%. Without compression, a single OCR
request = 10MB+ payload → server OOM, slow parse, 413 rejection. Compression is NOT optional.

```typescript
// src/lib/ocr/compress-image.ts
// MUST be called before any base64 encoding or Tesseract.js processing.

const OCR_MAX_WIDTH  = 1920;  // px — sufficient for receipt text
const OCR_MAX_HEIGHT = 2560;  // px — portrait receipt
const OCR_JPEG_QUALITY = 0.72; // 72% — sweet spot: readable text, small file
const OCR_MAX_BYTES  = 200_000; // 200KB target after compression

export async function compressImageForOcr(file: File | Blob): Promise<string> {
  return new Promise((resolve, reject) => {
    const img = new Image();
    const objectUrl = URL.createObjectURL(file);

    img.onload = () => {
      URL.revokeObjectURL(objectUrl);

      // 1. Calculate scaled dimensions (maintain aspect ratio)
      let { width, height } = img;
      if (width > OCR_MAX_WIDTH || height > OCR_MAX_HEIGHT) {
        const ratio = Math.min(OCR_MAX_WIDTH / width, OCR_MAX_HEIGHT / height);
        width  = Math.round(width  * ratio);
        height = Math.round(height * ratio);
      }

      // 2. Draw to offscreen canvas
      const canvas = new OffscreenCanvas(width, height);
      const ctx = canvas.getContext('2d')!;

      // 3. Apply grayscale + contrast boost for better OCR accuracy
      ctx.filter = 'grayscale(100%) contrast(1.4) brightness(1.1)';
      ctx.drawImage(img, 0, 0, width, height);

      // 4. Convert to JPEG blob, then base64
      canvas.convertToBlob({ type: 'image/jpeg', quality: OCR_JPEG_QUALITY })
        .then(blob => {
          if (blob.size > OCR_MAX_BYTES) {
            // Re-compress at lower quality if still too large (e.g. dense receipt)
            return canvas.convertToBlob({ type: 'image/jpeg', quality: 0.55 });
          }
          return blob;
        })
        .then(blob => {
          const reader = new FileReader();
          reader.onloadend = () => resolve((reader.result as string).split(',')[1]); // strip data: prefix
          reader.onerror  = reject;
          reader.readAsDataURL(blob);
        })
        .catch(reject);
    };

    img.onerror = () => { URL.revokeObjectURL(objectUrl); reject(new Error('Image load failed')); };
    img.src = objectUrl;
  });
}

// Size audit logging (dev only):
// console.debug(`OCR image: ${(base64.length * 0.75 / 1024).toFixed(1)} KB after compression`);
```

> **Rule:** `compressImageForOcr()` is the ONLY entry point for images going to Tesseract.js or the
> FastAPI `/ocr/process` endpoint. Never pass raw `File.arrayBuffer()` directly. Never skip this step.

```
                    ┌─────────────────────────────────────────────────┐
                    │              OCR INPUT SOURCES                   │
                    │   Camera capture  │  File upload  │  Screenshot  │
                    └──────────────────┬──────────────────────────────┘
                                       │
                          ┌────────────▼──────────────────┐
                          │   compressImageForOcr()        │
                          │   (Canvas API — MANDATORY)     │
                          │   - Max 1920×2560px            │
                          │   - Grayscale + contrast       │
                          │   - JPEG 72% quality           │
                          │   - Target: ≤ 200KB            │
                          └────────────┬───────────────────┘
                                       │
                    ┌──────────────────▼──────────────────┐
                    │         Routing Decision              │
                    │  Online AND good connectivity?       │
                    └──────────┬──────────────┬────────────┘
                               │ YES           │ NO
                               ▼               ▼
              ┌────────────────────┐  ┌─────────────────────────┐
              │  FastAPI Backend   │  │  Tesseract.js (Browser) │
              │  PaddleOCR         │  │  WebAssembly            │
              │  (higher accuracy) │  │  (offline capable)      │
              └────────┬───────────┘  └──────────┬──────────────┘
                       │                          │
                       └────────────┬─────────────┘
                                    ▼
                    ┌───────────────────────────────────┐
                    │        Raw OCR Text Output         │
                    └───────────────┬───────────────────┘
                                    ▼
                    ┌───────────────────────────────────┐
                    │      Receipt Parser (Regex + NLP)  │
                    │  Extract:                          │
                    │  1. merchant_name                  │
                    │  2. transaction_date               │
                    │  3. total_amount (excl. tax)       │
                    │  4. line_items[]                   │
                    │  confidence_score (0.0 – 1.0)      │
                    └───────────────┬───────────────────┘
                                    ▼
                    ┌───────────────────────────────────┐
                    │     Merchant Mapping Lookup        │
                    │  e.g., "GRAB FOOD" → GrabFood      │
                    │        category: food, want        │
                    └───────────────┬───────────────────┘
                                    ▼
                    ┌───────────────────────────────────┐
                    │     Transaction Draft Created      │
                    │  confidence >= 0.8 → auto-fill     │
                    │  confidence < 0.8  → flag,         │
                    │    show manual review UI           │
                    └───────────────────────────────────┘
```

**Key fields extracted:**

| Field | OCR Target | Fallback |
|---|---|---|
| `merchant_name` | Header lines / bold text | "Unknown Merchant" |
| `transaction_date` | Date pattern near top | Current date |
| `total_amount` | "TOTAL", "GRAND TOTAL", last large number | null — user must fill |
| `line_items` | Itemized list | [] |

**OCR Queue (offline):**

```typescript
// If offline when user captures receipt:
// 1. Store image as base64 in Dexie.ocr_queue { status: 'queued' }
// 2. Service Worker 'sync' tag: 'fintrack-ocr-queue'
// 3. When online → POST /api/ocr/process for each queued item
// 4. On result → create transaction draft → notify user to review
```

---

## 8. Security Architecture

### 8.1 Authentication: NextAuth.js + WebAuthn

```
Authentication Flows:

FLOW 1: First-time Setup (Email/Password + Biometric Registration)
  1. User registers with email + password (hashed with bcrypt, stored MongoDB users collection)
  2. NextAuth.js creates session (JWT, HTTP-only cookie)
  3. Browser prompts: "Enable biometric login?"
  4. WebAuthn registration: navigator.credentials.create() → stores credential in MongoDB
  5. Next login can use fingerprint/FaceID via navigator.credentials.get()

FLOW 2: Returning User (Biometric)
  1. App loads → detect stored WebAuthn credential ID in localStorage
  2. navigator.credentials.get({ publicKey: challenge }) → hardware authenticator
  3. Server verifies signature → NextAuth.js issues new session token
  4. User is logged in without typing password

FLOW 3: Offline Access (PIN fallback)
  1. If WebAuthn fails or not available → fallback to 6-digit PIN
  2. PIN is hashed with PBKDF2 (WebCrypto API) and stored in IndexedDB
  3. Verified locally — does NOT require server round-trip for offline unlock
  4. Session remains valid for 24h offline before requiring online re-auth
```

**NextAuth.js configuration:**

```typescript
// src/app/api/auth/[...nextauth]/route.ts
// Providers: CredentialsProvider (email+password) + WebAuthn adapter
// Session strategy: JWT (works offline)
// JWT signed with NEXTAUTH_SECRET (HS256 HMAC — PyJWT compatible)
// All API routes protected with getServerSession() or auth() middleware
```

### 8.3 FastAPI JWT Verification (Cross-Service Auth)

**Problem:** NextAuth.js lives in the Next.js layer. FastAPI is a separate process. FastAPI must be able to independently verify NextAuth JWTs without calling back to Next.js on every request — that would add latency and create a hard dependency.

**Solution:** Both services share the same `NEXTAUTH_SECRET` environment variable. NextAuth.js signs JWTs with **HS256 (HMAC-SHA256)** using this secret. FastAPI decodes and verifies the same token using `python-jose[cryptography]`.

> **Critical:** NextAuth.js v5 defaults to **HS256** for JWT strategy when `NEXTAUTH_SECRET` is set.
> Do NOT generate an Ed25519 keypair for this setup — HS256 with the shared secret is the correct, compatible approach.

**Shared secret setup:**
```
NEXTAUTH_SECRET=<generate with: openssl rand -base64 32>
# Same value set in both:
#   frontend/.env.local  →  NEXTAUTH_SECRET=...
#   backend/.env         →  NEXTAUTH_SECRET=...
```

**NextAuth.js JWT payload shape** (what FastAPI will decode):
```json
{
  "sub": "uuid-user-id",
  "email": "user@example.com",
  "name": "Arya",
  "iat": 1711584000,
  "exp": 1711670400,
  "jti": "unique-jwt-id"
}
```

**FastAPI dependency — JWT guard:**
```python
# backend/app/auth/jwt_guard.py
from fastapi import Depends, HTTPException, status
from fastapi.security import HTTPBearer, HTTPAuthorizationCredentials
from jose import JWTError, jwt
from app.config import settings

bearer_scheme = HTTPBearer()

async def get_current_user(
    credentials: HTTPAuthorizationCredentials = Depends(bearer_scheme),
) -> dict:
    """
    Decode and verify the NextAuth.js JWT.
    Raises HTTP 401 if token is missing, expired, or tampered.
    """
    token = credentials.credentials
    try:
        payload = jwt.decode(
            token,
            settings.NEXTAUTH_SECRET,
            algorithms=["HS256"],
            options={"verify_aud": False},  # NextAuth v5 omits 'aud' claim
        )
        user_id: str = payload.get("sub")
        if user_id is None:
            raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Invalid token: missing sub")
        return {"user_id": user_id, "email": payload.get("email")}
    except JWTError as e:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail=f"Token validation failed: {str(e)}",
            headers={"WWW-Authenticate": "Bearer"},
        )

# Usage on any protected route:
# @router.get("/sync/delta")
# async def sync_delta(user=Depends(get_current_user)):
#     user_id = user["user_id"]
```

**Token flow diagram:**
```
Browser                   Next.js (NextAuth)          FastAPI
   │                            │                         │
   ├─── POST /api/auth/login ──►│                         │
   │◄── Set-Cookie: session ────│                         │
   │    (JWT, HTTP-only)        │                         │
   │                            │                         │
   ├─── GET /api/auth/token ───►│                         │
   │◄── { accessToken: "..." } ─│                         │
   │    (extracted from session)│                         │
   │                            │                         │
   ├─── POST /api/sync/batch ───────────────────────────►│
   │    Authorization: Bearer <token>                     │
   │                            │   jwt.decode(token,     │
   │                            │   NEXTAUTH_SECRET,      │
   │                            │   HS256) ✓              │
   │◄── 200 OK ─────────────────────────────────────────-│
```

> The Next.js frontend exposes a `/api/auth/token` route that reads the HTTP-only session cookie
> and returns the raw JWT string for use in `Authorization: Bearer` headers when calling FastAPI.

### 8.2 Data Security

| Concern | Implementation |
|---|---|
| **Passwords** | bcrypt (cost factor 12) in FastAPI backend |
| **JWT Tokens** | Ed25519 signed, 24h expiry, HTTP-only cookies |
| **IndexedDB Data** | Not encrypted at rest (browser security boundary) — acceptable for PWA |
| **API Transport** | HTTPS only in production. HSTS header enforced. |
| **CORS** | Strict allow-list: only PWA origin. No wildcard. |
| **MongoDB** | Atlas network access: only FastAPI server IP. No public access. |
| **WebAuthn** | Challenge is server-generated UUID, single-use, 5 minute TTL |
| **Rate Limiting** | FastAPI: slowapi library. `/api/auth/*`: 10 req/min. `/api/sync/*`: 100 req/min. |
| **Input Validation** | Pydantic models for all FastAPI endpoints. Never raw dict unpacking. |
| **SQL/NoSQL Injection** | All MongoDB queries use parameterized Motor async driver. Never string concat. |
| **XSS** | Next.js escapes by default. Never `dangerouslySetInnerHTML` without sanitize. |
| **CSRF** | NextAuth.js CSRF token on all mutating auth forms. |

---

## 9. API Contract (FastAPI)

```
Base URL: /api/v1

─── AUTH ────────────────────────────────────────────────────────────────────
POST   /auth/register          → { user_id, email }
POST   /auth/login             → { access_token, user }
POST   /auth/webauthn/register → { challenge }  (begin WebAuthn registration)
POST   /auth/webauthn/verify   → { verified: bool }

─── SYNC ────────────────────────────────────────────────────────────────────
POST   /sync/batch             → { results: SyncResult[] }
       Body: { transactions[], accounts[], categories[], budget_rules[] }
       Response: per-item { id, status: 'accepted'|'rejected'|'created', record? }

GET    /sync/delta?since=ISO8601 → { transactions[], accounts[], ... }
       Used for full re-sync after long offline period

─── OCR ─────────────────────────────────────────────────────────────────────
POST   /ocr/process            → { merchant_name, date, total_amount, items[], confidence }
       Body: { image_base64: string }

─── RATES ───────────────────────────────────────────────────────────────────
GET    /rates?base=IDR         → { base, rates: {USD: 0.0000615, ...}, fetched_at }

─── ANALYTICS (read-only) ───────────────────────────────────────────────────
GET    /analytics/summary?month=2026-03 → { total_expense, total_income, by_category[] }
GET    /analytics/cashflow?months=6     → { predictions[], actuals[] }

─── All endpoints require Bearer JWT in Authorization header ─────────────────
─── Rate limiting: 429 response with Retry-After header ─────────────────────
```

---

## 10. FastAPI Deployment: 512MB RAM Constraint

> This section is non-negotiable. The backend MUST run on a free-tier VPS (512MB RAM).
> Violating any rule here will cause the server to OOM-kill the Python process in production.

### Memory Budget (512MB total)

```
┌─────────────────────────────────────────────────────────┐
│                  512MB VPS RAM Budget                    │
├──────────────────────────────────┬──────────────────────┤
│ OS (Linux kernel + system daemons) │  ~100 MB           │
│ Python runtime + FastAPI base      │  ~60 MB            │
│ Motor (async MongoDB driver)       │  ~20 MB            │
│ slowapi + pydantic + jose          │  ~20 MB            │
│ PaddleOCR (loaded lazily, peak)    │  ~130–150 MB       │
│ Request buffer + temporary objects │  ~40 MB            │
│ Safety headroom                    │  ~22–42 MB         │
├──────────────────────────────────┴──────────────────────┤
│ TOTAL                              │  ~392–432 MB       │
│ SWAP (mandatory)                   │  1 GB on disk      │
└─────────────────────────────────────────────────────────┘
```

### Rule 1: Single Worker — No Fork

```bash
# backend/start.sh — PRODUCTION startup script
# --workers 1 is MANDATORY. Multiple workers each load Python + deps = instant OOM.
# --limit-concurrency caps async tasks to prevent spike memory usage.
uvicorn app.main:app \
  --host 0.0.0.0 \
  --port 8000 \
  --workers 1 \
  --loop uvloop \
  --limit-concurrency 20 \
  --timeout-keep-alive 10
```

> `uvloop` replaces asyncio's default loop with a faster, lower-overhead C implementation.
> Do not use `--workers > 1` under any circumstances on this VPS tier.

### Rule 2: Lazy-Load PaddleOCR (Do Not Import at Module Level)

```python
# backend/app/routers/ocr.py
#
# WRONG — This loads PaddleOCR at startup, consuming 130MB before the first request:
# from paddleocr import PaddleOCR
# ocr_engine = PaddleOCR(use_angle_cls=True, lang='en')
#
# CORRECT — Load only when first OCR request arrives:

from typing import Optional
import asyncio
import gc

_ocr_engine: Optional[object] = None
_ocr_lock = asyncio.Lock()

async def get_ocr_engine():
    """
    Singleton lazy loader. Thread-safe via asyncio lock.
    PaddleOCR is loaded ONCE on first use, then reused.
    Memory: ~130MB resident after first load.
    """
    global _ocr_engine
    if _ocr_engine is None:
        async with _ocr_lock:
            if _ocr_engine is None:  # double-check after acquiring lock
                from paddleocr import PaddleOCR  # deferred import
                # use_gpu=False: mandatory for CPU-only VPS
                # use_angle_cls: detects rotated receipts
                # det_model_dir / rec_model_dir: cache models to disk on first download
                _ocr_engine = PaddleOCR(
                    use_angle_cls=True,
                    lang='en',
                    use_gpu=False,
                    show_log=False,
                    det_model_dir='/app/models/det',
                    rec_model_dir='/app/models/rec',
                    cls_model_dir='/app/models/cls',
                )
    return _ocr_engine
```

### Rule 3: Aggressive GC After OCR Requests

```python
# backend/app/routers/ocr.py

@router.post("/ocr/process")
async def process_receipt(
    body: OcrRequest,
    user: dict = Depends(get_current_user),
):
    ocr = await get_ocr_engine()
    result = None
    try:
        # Decode base64 → numpy array → run OCR
        image_bytes = base64.b64decode(body.image_base64)
        np_array    = np.frombuffer(image_bytes, dtype=np.uint8)
        image       = cv2.imdecode(np_array, cv2.IMREAD_COLOR)

        result = ocr.ocr(image, cls=True)
        parsed = parse_receipt_text(result)
        return parsed
    finally:
        # Explicitly delete large objects and force GC
        # This frees the decoded image and OCR result from heap immediately
        del image_bytes, np_array, image, result
        gc.collect()  # force CPython to reclaim memory now, not at next cycle
```

### Rule 4: Mandatory Swap File (VPS Setup)

```bash
# Run once on VPS provisioning (as root):
# Creates a 1GB swap file — provides overflow buffer for PaddleOCR model loading spikes.

fallocate -l 1G /swapfile
chmod 600 /swapfile
mkswap /swapfile
swapon /swapfile
echo '/swapfile none swap sw 0 0' >> /etc/fstab  # persist across reboots

# Tune swappiness: 10 = only use swap as last resort (prefer RAM)
echo 'vm.swappiness=10' >> /etc/sysctl.conf
sysctl -p
```

### Rule 5: MongoDB Connection Pool Cap

```python
# backend/app/db/mongodb.py
# Motor's default pool size is 100. On a 512MB server, each idle connection
# holds state + buffers. Cap to 5 connections.

from motor.motor_asyncio import AsyncIOMotorClient

client = AsyncIOMotorClient(
    settings.MONGODB_URI,
    maxPoolSize=5,        # max 5 concurrent connections to MongoDB Atlas
    minPoolSize=1,        # keep 1 warm connection alive
    serverSelectionTimeoutMS=5000,
    connectTimeoutMS=10000,
)
```

### Rule 6: Request Body Size Limit

```python
# backend/app/main.py
# Reject oversized request bodies before they're parsed into memory.
# OCR images are compressed to ≤200KB → base64 ≤ ~267KB → safe limit is 500KB.

from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError

app = FastAPI()

@app.middleware("http")
async def limit_request_size(request: Request, call_next):
    content_length = request.headers.get("content-length")
    if content_length and int(content_length) > 500_000:  # 500KB hard limit
        from fastapi.responses import JSONResponse
        return JSONResponse(status_code=413, content={"detail": "Request body too large"})
    return await call_next(request)
```

### Deployment Checklist

```
[ ] VPS has 1GB swap file created and enabled
[ ] uvicorn started with --workers 1
[ ] PaddleOCR models pre-downloaded to /app/models/ (not downloaded at runtime)
[ ] NEXTAUTH_SECRET identical in both .env files
[ ] MongoDB Atlas IP whitelist contains only the VPS IP
[ ] systemd service configured with MemoryMax=450M (OOM kill before kernel does it)
```

**systemd memory guard:**
```ini
# /etc/systemd/system/fintrack-api.service
[Service]
MemoryMax=450M       # kill cleanly if we exceed budget — better than kernel OOM killer
MemorySwapMax=600M   # allow swap up to 600MB during OCR model loading
Restart=on-failure
RestartSec=5s
```

---

## 11. Frontend Aesthetic System

**Design Language:** Dark mode glassmorphism + brutalism accents. Built for Gen Z.

```css
/* CSS Custom Properties — Design Tokens */
:root {
  /* Base */
  --color-bg-primary:    #0A0A0F;    /* near-black, not pure black */
  --color-bg-secondary:  #111118;
  --color-surface:       rgba(255, 255, 255, 0.04);  /* glass panels */
  --color-border:        rgba(255, 255, 255, 0.08);

  /* Accent — neon electric palette */
  --color-accent-green:  #00FF88;   /* income, positive */
  --color-accent-red:    #FF3366;   /* expense, negative */
  --color-accent-blue:   #00D4FF;   /* info, transfer */
  --color-accent-yellow: #FFD600;   /* warning, OCR flag */
  --color-accent-purple: #9B5DE5;   /* budgets, rules */

  /* Typography */
  --font-display:   'Space Grotesk', sans-serif;    /* headers, numbers */
  --font-body:      'Plus Jakarta Sans', sans-serif; /* body copy */
  --font-mono:      'JetBrains Mono', monospace;    /* amounts, codes */

  /* Motion */
  --ease-snap:      cubic-bezier(0.34, 1.56, 0.64, 1);  /* spring-like */
  --ease-out-expo:  cubic-bezier(0.16, 1, 0.3, 1);
}
```

**Typography scale:**
- H1 (Dashboard balance): `Space Grotesk` 48px/bold, `--color-accent-green`
- Body amounts: `JetBrains Mono` 16px, tabular numbers
- Labels: `Plus Jakarta Sans` 12px/medium, uppercase, letter-spacing 0.08em

**Key UI Patterns:**
- **Glass cards:** `backdrop-filter: blur(16px)`, thin border `rgba(255,255,255,0.08)`
- **Transaction rows:** swipe-to-delete (touch), hover reveals action icons (desktop)
- **Receipt share card:** Shareable component styled as a physical receipt — user can screenshot and share budget goals
- **Micro-interactions:** Framer Motion spring animations on add/delete, stagger list entries

---

## 12. Implementation Phases

```
Phase 1 — Foundation (Offline Core)
  [x] ARCHITECTURE.md (this document)
  [ ] Next.js project init + TailwindCSS + Shadcn UI
  [ ] Dexie.js schema + migration setup
  [ ] Zustand stores + useLiveQuery integration
  [ ] Service Worker registration (next-pwa)
  [ ] Core financial domain logic (TDD): amounts, split, transfer validation
  [ ] Design system tokens + base components

Phase 2 — UI & Transactions
  [ ] Dashboard screen (balance, recent transactions, quick-add)
  [ ] Transaction CRUD (manual entry)
  [ ] Account management
  [ ] Category management (with Need/Want tagging)
  [ ] Split expense UI + validation

Phase 3 — Sync & Backend
  [ ] FastAPI project scaffold + MongoDB connection
  [ ] Authentication endpoints + NextAuth.js integration
  [ ] WebAuthn registration + verification
  [ ] LWW sync engine (POST /sync/batch)
  [ ] Delta sync (GET /sync/delta)

Phase 4 — Advanced Features
  [ ] Multi-currency + Frankfurter API integration
  [ ] Exchange rate caching (Dexie + MongoDB)
  [ ] OCR pipeline (Tesseract.js browser)
  [ ] OCR pipeline (PaddleOCR backend)
  [ ] JSON Rule Engine + Push Notifications

Phase 5 — Analytics & Polish
  [ ] Cashflow predictions
  [ ] Budget vs. actual charts
  [ ] Shareable receipt card component
  [ ] PWA manifest + install prompts
  [ ] Performance audit (Lighthouse PWA score ≥ 90)
```

---

> **Sign-off checkpoint:** Review all sections in this document before any `npm init` or `npx create-next-app` is run.
> Sections 6 (Financial Domain Rules) and 5.1 (LWW) are the most critical to internalize.
> Any deviation from Section 6.2 (Monetary Precision) is a showstopper bug.
