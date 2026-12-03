# dsimaging — one tool for the data manager

Install this package and start its local UI. Create a collection, review images,
release an immutable version, then copy its DataSHIELD resource settings. The
default is a private local folder: no containers, S3 or controller required.

This 0.4.0 implementation is a local development branch, **not a published
release**. From the checked-out source:

```sh
uv tool install .
dsimaging start
```

After an approved release, the first command becomes `uv tool install
dsimaging-admin==0.4.0` (or `pipx install dsimaging-admin==0.4.0`). Do not run that
published-package command until the release exists. The UI ships in the same
package and opens a first-run wizard: local folder / institution S3 / bundled S3.
The bundled choice builds a pinned Versity S3 Gateway 1.11.0 derivative with
patched Go dependencies, verifies its reproducible binary hash, and runs it as
a private local service. This verified build currently supports Linux x86_64;
its first preparation needs up to 1300 MiB of temporary space and ten minutes.
The compiler and caches are removed afterward. Closing the UI does not delete
collections. Stop its managed S3 explicitly in Store settings.

The UI uses four screens: Collections, Add images, Resource, Store settings.
DICOM and NIfTI folders can be selected in the browser or supplied as ZIP files;
local manager paths also support large imports without a browser memory copy.
Previews, QC results and patient identities are manager-only. A pseudonymisation
profile removes selected identifiers before upload, requires pixel/header review,
and keeps the mapping secret local. It does not certify arbitrary images as
anonymous. See [UI walkthrough](docs/flex-ui.md) and [ingestion](docs/ingestion-and-connectors.md).

Read [collection contract](docs/collection-contract.md), [installation and privacy](docs/install-modes.md),
[backend decision](docs/backend-decision.md), and [repository merge](docs/repository-merge.md).
With dsImaging 0.7.0 or later, the Resource screen and `dsimaging resource`
produce the pinned `imaging+collection` URL, identity and secret directly.
Copy the fields, download the private settings, or register with your Opal
account. Armadillo uses the supplied protected JSON descriptor and resource
form fields. Filesystem compute nodes read the same absolute data path; no
registry mount, resource conversion or extra reader option is needed. See
[DataSHIELD resource setup](docs/reader-changes.md).

## Explicit jobs and advanced operations

The UI calls the same Python API as the CLI. Reviewed input JSON descriptors
contain `path`, `patient_id`, `case_id`, `series_id`, `asset_id`, `kind`, `role`,
`geometry`, `provenance`, and optional `derived_from`. The same idempotency key
returns the same release; a changed request under that key is rejected.

```sh
dsimaging --home ./private-state finalize collection reviewed-assets.json --idempotency-key import-001
dsimaging --home ./private-state resource collection --target opal
dsimaging --home ./private-state repair
dsimaging --home ./private-state watch --interval 300
```

`CollectionStore.add_derived()` writes patient-level results back into the site;
analysts continue receiving only gated outputs through dsImaging. Patient deletion
revokes historical releases, purges affected source/derived bytes and registered
caches, and records remaining compute-cache coordination. Never describe a
pending compute purge as complete deletion.

`dsimaging import-s3` migrates any S3 provider into the new immutable layout with
verified bytes. For existing schema-1 datasets, `dsimaging-admin dataset` retains
publication, rescan, verification, status, deletion/purge and resource-planning
commands. Run `dsimaging-admin --help` for advanced profiles/AWS provisioning.
All endpoints use the generic S3 client; no provider-specific compatibility API
or notification service is needed. The historical controller now ships in this
package as optional `dsimaging serve`, using `/webhook/s3` or SQS. Events only
accelerate indexing. New immutable collection revisions require explicit
finalization; legacy direct-to-S3 pipelines retain their reconciler.

Keep manager credentials in protected local configuration, use separate scoped
read credentials in Opal/Armadillo resources, and restrict storage access to
compute nodes. Do not send resource keys or image paths to analysts. For network
UI access, put authentication and TLS in front of the manager and allow only
trusted managers. The loopback UI is not a public multi-tenant web service.
