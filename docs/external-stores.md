# External stores and DICOM catalog migration

These are administrator operations. Analysts use the registered resource
through dsImagingClient and DSI; they do not need paths or storage credentials.

## Connect and check

Provision a private bucket with versioning enabled using the provider's tools.
Use a supported backend and configure TLS and scoped credentials outside the
profile. The existing external profile works without Docker:

```bash
dsimaging-admin profile add research --backend s3-compatible \
  --endpoint https://s3.example.org --bucket imaging
dsimaging-admin --profile research doctor --skip-controller
dsimaging-admin --profile research store probe --write-checks --output json
dsimaging-admin --profile research dataset publish study /data/study --verify full
dsimaging-admin --profile research dataset resource-plan study --target opal \
  --project IMAGING --resource-endpoint https://s3.example.org
```

The probe checks conditional create, versioned GET/HEAD, versioned range and
copy, version listing, exact-version deletion, delete markers and restoration.
It uses two tiny keys below `_controller/probes/<random-id>/`, validates its
cleanup inventory and removes only those keys' versions and delete markers.
It refuses to start without `--write-checks`; disabled versioning fails before
any object write. A failed cleanup reports the prefix for operator inspection.
Grant the probe identity read/write/list/version/delete rights to that prefix.
Do not grant these write rights to the resource's read identity.

Passing does not certify multipart transfers, concurrent writers, TLS, IAM,
event delivery, replication, restart recovery or durability. Test these for the
chosen deployment. `doctor` checks health without running the write probe;
it requires access only to the configured bucket, not `ListAllMyBuckets`.

Publication builds its own catalog. For external/direct uploads, explicitly
rescan or request controller reconciliation after the upload batch unless an
event adapter has been qualified. A backend returning success for a notification
configuration GET does not prove it delivers notifications. `/webhook/s3` in
the corresponding controller source accepts S3 `Records`, not arbitrary filer
events. Keep the existing MinIO and AWS provisioning paths for their providers.

`resource-plan` produces a handoff, not a remote registration. Execute the
generated command with an authorized Opal/Armadillo administrator connection
and a separate read identity. Use an endpoint reachable from the R worker;
loopback on the data manager's laptop is normally the wrong address.

## Existing DICOM catalogs

Older writers hashed concatenated slice hashes and omitted slice identity in
`files_json`. That can pass legacy admin verification but fails dsImaging 0.7
admission. New writers hash the UTF-8 bytes of sorted lines:

```text
relative-path<TAB>decimal-byte-size<TAB>lowercase-sha256<LF>
```

Paths are relative to `source/images/`. Each DICOM file record contains `path`,
`role`, `size`, `content_hash` and, on versioned S3, `version_id`. Versions locate
bytes and are excluded from the content digest. Verification rejects partial
identity records, changed file rosters and changed pinned slice versions.
`--quick` still hashes DICOM series; it does not skip their integrity checks.

1. Back up the catalog and all source versions it references. Stop competing
   writers and old controllers; do not run old and new writers together.
2. Install this admin code and a controller built with the same updated admin
   dependency. The existing published controller/image pins do not include it.
3. Run `dataset rescan DATASET_ID` or the updated controller's
   `dataset reconcile DATASET_ID`, then `dataset verify DATASET_ID`.
4. Open a new dsImaging session and re-admit the named resource. Source pixels
   need no re-upload, but the DICOM series identity and catalog revision change.

Verification still recognizes wholly legacy records so existing collections
can be inspected before migration. This does not make them admissible to 0.7.
For rollback, restore the previous catalog with its original source versions
and use its matching runtime; do not fabricate new version IDs. Moving to a
different store generally assigns new IDs and requires reindexing/re-admission.

## Interrupted publication and backups

A publication lock is intentional protection, not an expiring lease. After a
crash, quiesce writers and inspect the lock, staging and backup prefixes before
recovery. Never blindly delete a lock to make the doctor green. A copy-based
rollback requires free space and produces new object versions; rescan and
verify before re-admission. There is not yet a general recovery CLI or durable
transaction journal, so preserve evidence and backups for operator recovery.

Versioning is not an independent backup. Retain the versions referenced by
active snapshots, catalog files, metadata, runtime versions and separately
protected configuration/credentials. Test restoration to an isolated bucket.
Temporary versions may remain when the publishing identity lacks history-delete
rights; monitor their storage use and apply an intentional retention policy.
