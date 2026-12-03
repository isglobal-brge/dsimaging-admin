# Local repository consolidation proposal

The data manager installs **dsimaging-admin**, with primary command **dsimaging**.
The familiar advanced `dsimaging-admin` CLI remains available from that same
wheel. This avoids a package rename during first adoption. Version 0.4.0 is a
local proposal until David approves release naming and distribution.

Move the store controller implementation into `dsimaging_admin.watcher` and its
HTTP/SQS/reconcile tests into the admin package. No second Python package is
installed. The UI, collection contract, backend adapters, intake/connectors,
explicit indexing, resource handoff, managed S3 lifecycle, Dockerfile, Apptainer
definition and native systemd examples all live alongside that code.

Keep `isglobal-brge/dsimaging-store` as an optional deployment/examples repository:
Compose, Helm, infrastructure documentation, and a tiny entrypoint importing the
installed package. It no longer owns controller logic or pins a second runtime
through an old admin GitHub archive. Its Compose build uses the sibling admin
source; a future approved release should replace local image tags with actually
built and verified registry digests. Nothing is renamed, archived or published
on GitHub by this change.

The normal write path is explicit `finalize`: verify complete bytes and relations,
publish an immutable revision, then compare-and-swap its current pointer. No
service is required between imports. `watch` periodically verifies/repairs
releases, and `serve` optionally retains S3 webhook/SQS reconciliation for
existing direct-write schema-1 pipelines. The latter is not allowed to mutate an
immutable collection revision in place.

Old S3 stores connect through the generic adapter. Migrate selected inventories
with `import-s3`, verify and re-admit, then retire old writers only after rollback
is no longer required. No historical vendor administration/notification API is
used. Breaking changes are deployment names, environment variables, and removal
of the former bundled provider; preserve source pixels and import them via S3.
