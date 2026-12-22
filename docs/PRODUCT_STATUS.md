# Study for Baby — Full product implementation map

Personal project, isolated Windows E: development. No company services, credentials or data are used.

## Product boundaries

Three separate audiences use the same React/FastAPI modular backend: teaching Studio, learner classroom, guardian portal. PostgreSQL is the authority for immutable course releases, identity grants, learning events and due reviews. Local immutable content-addressed object folders store original teaching files/materials; this is not a running MinIO service. Providers are opt-in personal HTTPS services, never inherited from unrelated projects. Child media is processed only with explicit per-use confirmation plus the guardian's current server-verified consent; raw media/transcript is not persisted. This implementation is a local controlled release, not a publicly deployed children's production service.

## T01–T09 implementation

| ID | Implemented scope | Remaining external or product validation |
|---|---|---|
| T01 | Word, sentence, relationship and competency entries; source versioning, local text/PDF/DOCX extraction, HTTPS search, candidate approval, source references | Expand curriculum corpus with approved source material; no OCR or vector index required for current corpus |
| T02 | Repeatable unique step IDs, bounded ordered workflow, forward-only branches, picture/letter/speaking/vision/listening kinds, feedback by result, legacy versions, event idempotency | Add subject-specific activity templates and competency content as curriculum expands |
| T03 | Step editor, preview, local/cloud draft persistence, approved image and exact-transcript WAV selection with private pinned-version access; local illustrated teacher states | Richer drag/drop and animation asset collection |
| T04 | Durable async authoring queue, capped attempts/lease/idempotency, structured brief, arbitrary approved English word with teacher-selected approved target/foil images, and generated 3–8-step validated plan, knowledge sourcing, teacher handoff | Configure actual personal model/search account and validate educational output |
| T05 | Independent reviewer key, completed rehearsal submission, explicit test → gray → formal release, invitation-scoped nonformal version, existing sessions remain pinned, version provenance | Operational reviewer identities and broader release cohort management before multi-staff deployment |
| T06 | Local TTS, text fallback, bounded microphone speech + optional public HTTPS ASR adapter, per-use consent, interrupt/cancel and stale activity checks, constrained teacher response | Actual real-time provider, physical mic/speaker and real language validation |
| T07 | Local ball recognition, explicit guardian-authorized single-frame cloud visual supplement, low confidence and skip fallback | Real camera/phone and actual cloud vision service; currently only the ball target |
| T08 | Separate guardian credentials, learner-scoped alias/consent, initial/retake evidence and course versions, 1/7-day due retakes, delete own child records, teaching analytics, approved competency IDs and cross-course evidence memory with explicit denominator | Longitudinal real-family evaluation and richer adaptive practice strategies |
| T09 | Isolated PostgreSQL schema/test DBs, browser end-to-end, previous course compatibility, no PII in fixtures | Independent production HTTPS hosting, security/operations acceptance, guardian-authorized physical device and longitudinal study |

Status reflects implementation scope and does not equate simulated provider results with real provider validation. The local release keeps existing personal records and does not expose E-drive DB or third-party services. Real children are not needed for synthetic engineering tests.

## Local entry points

- /?mode=admin (teacher overview; login required)
- /?mode=studio (course editor, draft, materials, family provisioning, review)
- /?mode=knowledge (knowledge and AI authoring)
- /?mode=review (separate reviewer credential)
- /?mode=analytics (teacher aggregates)
- /?mode=family (guardian; learner records and reviews)
- / (learner)

Native Windows loopback: frontend 5173, API 8000, PostgreSQL 15432. Use scripts/start-local.ps1 to run migrations and API; frontend npm run build / npm run preview. The developer can read the personal Studio and Reviewer keys privately using -ShowEditorKey and -ShowReviewerKey; neither belongs in source control. Configure personal providers explicitly through scripts/configure-personal-providers.ps1, which stores encrypted Windows DPAPI settings outside the repository. Default external media/model integrations remain disabled. The release pipeline should not be skipped for real courses.

Cloud container recipe defaults to review-required policy, but actual public hosting and configured personal remote providers have not been deployed or verified. Set separate reviewer key and persistent private knowledge/material storage mounts before cloud use.

2026-12-22 integration: 72 PostgreSQL/backend tests passed after general topic support; production Vite build passed. The real Windows Chromium platform scenario covered repeated picture/speaking/listening, independent review, test/gray/formal release, guardian classroom, reports and analytics. The existing knowledge-center browser scenario also passed with real database and synthetic provider outputs. Actual provider and physical device validation remain open.
