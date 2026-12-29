---
name: app-store-release
description: "Prepare or audit App Store and TestFlight releases, including 上架文案, signing, review, rollout and App Store Connect API automation."
---

# App Store Release

For local copy, draft only the requested locales from approved claims.
Mark it unsaved and flag unverified field limits. No rebuild or new media
is needed for copy alone. Work offline from supplied records when requested.
Keep audits and status checks read-only.

Match team, bundle ID, platform, version, build and audience. Reuse project
tools and evidence for the exact candidate. Refresh affected checks after
replacement. Verify changing requirements against current Apple guidance.
Leave unsupported ownership, privacy and compliance answers open.

## Choose the relevant stage

| Task | Preparation and checks | Connect API and CI |
| --- | --- | --- |
| Metadata, media and declarations | `references/store-information.md` | `references/api/store-version.md` |
| Signing, upload and TestFlight | `references/build-and-upload.md` | `references/api/builds-and-testflight.md` |
| Submission, rejection and release | `references/review-and-release.md` | `references/api/review-and-rollout.md` |

For JWT setup, app lookup or request validation see `references/api/requests.md`.
For shipped dependencies see `references/open-source-distribution.md`.
Separate package inspection, runtime tests and outstanding terms assessments.

## Live work

Read current state and check automatic distribution and release settings
before acting. Stop at the authorized stage. Upload alone grants no permission
to invite testers or submit. Keep credentials, signed URLs and reviewer
details private.

Follow pagination before concluding a record is missing. Read back affected
records and relationships after every write, even on empty responses.
Reconcile the record and parent after timeouts or conflicts. Pause uncertain
writes and continue independent work. For monitoring, respect retry delays
and stop at the requested state, actionable failure or agreed deadline.

Report identifiers, observed state, time, blockers and next check. Distinguish
upload from processing, assignment from tester access, draft from submission
and approval from availability. Retain revision, hashes and dated evidence
in the release handoff.
