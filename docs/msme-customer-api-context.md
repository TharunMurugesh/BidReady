# BidReady: MSME Customer API and Account Context

## Product context

BidReady is a SaaS application for individual MSME businesses that want to discover government tenders, check whether they may qualify, save their work, and monitor tender changes.

The customer is not only using a public demo. They need a private account and a persistent workspace containing:

- Their business profile
- Eligibility information
- Supporting documents
- Saved tenders
- Assessment history
- Bid-watch subscriptions
- Search and activity history
- Team access in the future

Each customer must only see and manage data belonging to their own organisation.

## Primary customer journey

```text
Create account
      ↓
Create MSME business profile
      ↓
Add eligibility and supporting information
      ↓
Search or discover tenders
      ↓
Run an eligibility assessment
      ↓
Review evidence-backed result
      ↓
Save the tender and required documents
      ↓
Monitor corrigenda, extensions, and cancellations
      ↓
Return to assessment and activity history
```

## Account and organisation model

The account should be designed around an organisation workspace, even if the first version has only one user.

Suggested hierarchy:

```text
User account
    └── Organisation / MSME workspace
            ├── Business profile
            ├── Documents
            ├── Assessments
            ├── Saved tenders
            ├── Watches
            └── Activity history
```

This avoids redesigning the data model when an MSME later adds a partner, employee, consultant, or accountant.

## Account requirements

The customer should be able to:

- Register with email and password or a supported identity provider
- Verify their email address
- Sign in and sign out
- Reset a forgotten password
- Change their password
- View and update account details
- Delete or deactivate their account
- Export their organisation data
- Request deletion of stored data

Suggested endpoints:

```http
POST /auth/register
POST /auth/login
POST /auth/logout
POST /auth/refresh
POST /auth/forgot-password
POST /auth/reset-password
POST /auth/verify-email
GET  /me
PATCH /me
DELETE /me
```

Example registration request:

```json
{
  "name": "Asha Rao",
  "email": "asha@example.com",
  "password": "user-supplied-password",
  "organisation_name": "Rao Technology Supplies",
  "country": "IN"
}
```

The API should return a user, an organisation, and a session or access token without exposing sensitive internal fields.

## MSME organisation profile

The organisation profile is the basis for tender matching and eligibility checks.

Suggested model:

```json
{
  "id": "org_123",
  "legal_name": "Rao Technology Supplies",
  "trade_name": "Rao Tech",
  "entity_type": "proprietorship",
  "msme_status": true,
  "udyam_number": "optional-sensitive-value",
  "gstin": "optional-sensitive-value",
  "dpiit_startup": false,
  "registered_state": "Karnataka",
  "city": "Bengaluru",
  "business_roles": ["reseller"],
  "categories": ["laptops", "printers", "networking"],
  "brands": ["Brand A", "Brand B"],
  "created_at": "2026-12-04T00:00:00Z",
  "updated_at": "2026-12-04T00:00:00Z"
}
```

Suggested endpoints:

```http
GET   /organisation
PATCH /organisation
GET   /organisation/completion
```

The completion endpoint can show what is missing before an assessment:

```json
{
  "complete": false,
  "percentage": 72,
  "missing": ["turnover evidence", "OEM authorisation document"]
}
```

## Eligibility information

The customer should be able to maintain structured information used by the rules engine.

### Turnover

```json
{
  "financial_year": "FY2025-26",
  "amount_lakh": 85.5,
  "evidence_document_id": "doc_123",
  "verified": false
}
```

### Previous experience

```json
{
  "buyer": "State Government Department",
  "item_category": "network switches",
  "order_value_lakh": 18,
  "order_date": "2025-08-12",
  "evidence_document_id": "doc_456"
}
```

### OEM authorisations

```json
{
  "brand": "Brand A",
  "scope": "laptops and desktops",
  "valid_until": "2027-03-31",
  "evidence_document_id": "doc_789"
}
```

### EMD and exemption information

```json
{
  "available_funds_lakh": 10,
  "mse_registered": true,
  "startup_registered": false,
  "manufacturer_or_trader": "reseller"
}
```

All sensitive business information must be scoped to the organisation and should not be visible to other customers.

## Document management

Customers need a private document library for certificates and evidence.

Typical documents include:

- Udyam/MSME certificate
- GST certificate
- Startup or DPIIT certificate
- Turnover certificates
- Audited financial statements
- Purchase orders
- Completion certificates
- OEM authorisation letters
- Bank or EMD-related documents

Suggested endpoints:

```http
POST   /documents
GET    /documents
GET    /documents/{id}
PATCH  /documents/{id}
DELETE /documents/{id}
GET    /documents/{id}/download
```

Document metadata should include:

```json
{
  "id": "doc_123",
  "name": "Udyam Certificate.pdf",
  "type": "msme_certificate",
  "status": "valid",
  "expires_at": null,
  "uploaded_at": "2026-12-04T00:00:00Z",
  "size_bytes": 182034,
  "content_type": "application/pdf"
}
```

The API should store files in private object storage, scan uploads, restrict file types and sizes, and use short-lived download URLs.

## Tender discovery and assessment

The customer-facing API can use the replacement search and fetch service internally.

The customer should not need to know which external provider performed a search.

Suggested endpoints:

```http
GET  /tenders/search?q=<query>
GET  /tenders/{id}
POST /assessments
GET  /assessments
GET  /assessments/{id}
POST /assessments/{id}/rerun
```

Assessment request:

```json
{
  "tender_id": "tender_123",
  "organisation_id": "org_123"
}
```

The assessment response should contain:

- Tender details
- Assessment status
- Stage-by-stage progress
- Eligibility criteria
- Supplier facts used
- Exact document quotes
- Page numbers
- Validation status
- Missing documents
- Unresolved conditions
- Final verdict
- Rule version
- Created and completed timestamps

Suggested assessment statuses:

```text
queued
running
completed
partial
failed
cancelled
```

The verdict must remain deterministic and auditable. Search results or AI extraction may provide supporting data, but they must not independently decide eligibility.

## Customer history

History is a central customer feature. The customer should be able to return to previous work without repeating searches or losing evidence.

History should include:

- Searches performed
- Tenders viewed
- Assessments created
- Assessment results and verdicts
- Documents uploaded or replaced
- Saved tenders
- Watches created, changed, or cancelled
- Profile updates
- Account and organisation changes

Suggested endpoints:

```http
GET /history
GET /history/assessments
GET /history/searches
GET /history/activity
```

Example activity record:

```json
{
  "id": "activity_123",
  "type": "assessment.completed",
  "actor_id": "user_123",
  "organisation_id": "org_123",
  "resource_type": "assessment",
  "resource_id": "assessment_456",
  "summary": "Assessment completed for GEM/2026/B/8096659",
  "created_at": "2026-12-04T00:00:00Z"
}
```

History records should be append-only where they represent audit events. Editing a business profile should create a new version or audit entry rather than silently changing the past.

## Saved tenders and watches

Customers should be able to save tenders separately from running an assessment.

Suggested endpoints:

```http
POST   /saved-tenders
GET    /saved-tenders
DELETE /saved-tenders/{tender_id}
POST   /watches
GET    /watches
GET    /watches/{id}
POST   /watches/{id}/run
DELETE /watches/{id}
```

Watch results should show:

- Last checked time
- Whether a change was detected
- New results
- Corrigendum or extension signals
- Changed closing dates
- Links to the original sources
- Whether the result requires customer review

Creating a watch should be idempotent. Saving the same tender twice must not create duplicate watches or duplicate billing events.

## Multi-user readiness

The first customer may be a single MSME owner, but the data model should support additional users.

Suggested roles:

```text
owner
admin
member
viewer
consultant
```

Suggested future endpoints:

```http
GET    /members
POST   /members/invitations
DELETE /members/{user_id}
PATCH  /members/{user_id}/role
```

Permissions should be organisation-scoped. A consultant may be able to run assessments but should not automatically be able to change legal identity, financial information, or delete documents.

## Billing and usage readiness

If searches, assessments, document processing, or watches have variable cost, the API should track usage per organisation.

Track:

- Search requests
- Fetch requests
- Browser or rendering time
- Assessment runs
- Document-processing jobs
- Active watches
- Storage used

Suggested endpoints:

```http
GET /usage
GET /billing/plan
GET /billing/invoices
```

Paid or resource-intensive actions should use an explicit confirmation step before execution. The system should show what will happen and the expected usage impact.

## Security and privacy requirements

The API must provide:

- Organisation-level data isolation
- Secure password storage or a trusted identity provider
- Short-lived access tokens and refresh-token rotation
- Email verification
- Password-reset protection
- Rate limits per account and IP
- Private document storage
- Audit logs for sensitive actions
- Encryption in transit and at rest
- Redaction of secrets from logs
- CSRF protection where cookie sessions are used
- Session revocation on logout or credential changes
- Explicit account and data-deletion workflows

Sensitive fields such as GSTIN, Udyam numbers, financial figures, and uploaded certificates should not be returned unnecessarily in list endpoints.

## Recommended API boundary

```text
Customer API:
  Accounts, organisations, profiles, documents, saved tenders,
  assessments, history, watches, members, usage, and billing

Web-intelligence service:
  Search, fetch, render, extract, monitor, and detect changes

BidReady domain logic:
  Tender normalization, PDF evidence validation, supplier matching,
  deterministic rules, eligibility verdicts, and audit trail
```

The customer-facing API should hide the underlying search or browser provider. A provider can be changed without requiring customers to migrate accounts, history, assessments, or saved watches.

## Generalized product direction

The same account and organisation foundation can later support:

- Multiple businesses under one consultant account
- Tender pipelines and statuses such as new, reviewing, ready, submitted, won, or lost
- Team comments and assignments
- Customer-specific tender categories
- Notifications by email, WhatsApp, or webhook
- Renewal reminders for expiring certificates
- Tender comparison and shortlisting
- Exportable assessment reports
- API access for ERP or CRM integrations
- Organisation-level policy rules
- Custom document checklists

The key design principle is that each MSME owns a durable, private workspace. Search and monitoring are replaceable infrastructure; the customer's account, documents, assessments, history, and audit trail are the persistent product value.
