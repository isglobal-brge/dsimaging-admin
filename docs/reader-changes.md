# dsImaging reader integration proposal

No dsImaging code was edited in this job. The current reader's resource scope,
privacy admission and exact-byte checks remain the acceptance boundary. The
manager emits both the new collection contract and a schema-1 projection that
the existing reader accepts.

## Working compatibility path

Each revision contains its own data/catalogs/manifest root. The current R scope
validator requires every manifest-declared URI inside the manifest's directory,
so pointers to sibling/shared blob directories cannot substitute for this
layout. Filesystem catalogs use CSV (no Arrow dependency); S3 catalogs use
Parquet. Metadata provides `sample_id`, `patient_id`, `case_id`, `series_id`,
`source_kind` and `n_files`. Sample and hash-index rows cover precisely the same
source-asset roster. Multiple series may share the same patient privacy unit.

`files_json` supplies exact per-file hashes, sizes and real S3 versions. For
DICOM series, the old reader's group hash is SHA-256 of UTF-8 lines sorted by
relative path: `path<TAB>decimal-size<TAB>sha256<LF>`. `primary_uri` is empty for
a series and the safe relative path for a single-file asset. ETags never stand
in for SHA-256. Paths are immutable under the writer and computation accounts
need only read/version-read/list access.

Direct Opal S3 resource URLs are
`imaging+dataset://<revision>?endpoint=...&bucket=...&prefix=<revision-root>&region=...`.
Credentials occupy the resource identity/secret fields. The URL pins a revision;
it does not follow current automatically. The schema-1 `manifest.yaml`
`dataset_id` is the revision ID: the existing R resolver requires it to equal
the final prefix segment. The relational manifest retains the collection ID.
`resource_endpoint` can override the manager's endpoint with a compute-reachable
HTTP(S) host/port; creating the handoff does not contact that host or send keys.
The R handoff defaults `region` to empty for a custom endpoint because current
`aws.s3` prefixes nonempty regions onto its hostname. Boto signing still uses
the configured region. Native AWS handoffs explicitly use
`https://s3.amazonaws.com` and the configured region (for example `eu-west-1`);
the current reader turns an empty endpoint into an invalid hostname instead of
using the SDK default. Offline checks of `aws.s3`'s URL constructor verified
`s3.amazonaws.com` for `us-east-1` and `s3-eu-west-1.amazonaws.com` for
`eu-west-1`, with no AWS requests. An explicit `resource_region` override remains
available for site-specific R configurations.

These are standard commercial AWS handoff settings, not live AWS qualification.
China/GovCloud partitions, FIPS/access-point endpoints and temporary role
credentials need separate reader work/qualification. The Python writer uses
the normal SDK credential chain, profiles and optional session tokens; the
current DataSHIELD resource reader passes only static identity/secret fields
and does not propagate an STS session token. Do not copy temporary credentials
into a resource and claim automatic role renewal.

There is a further current-reader limitation for generic institution FQDNs:
dsImaging's `.auto_region` treats explicit empty region as unspecified and
returns `us-east-1` for most dotted hostnames. IP, localhost, single-label and
`.local` endpoints avoid that behavior and were used for the real local S3
admission. Merely emitting `region=` therefore does not prove that an arbitrary
institution FQDN works with the unchanged reader. The proposed reader change
must preserve an explicit empty region and separate signing region from
endpoint construction. A site-local DNS/proxy route with correctly configured
TLS can be qualified in the meantime; do not disable certificate checks or
claim this was tested against an institutional host.
The prepared S3 compute flavour must supply **`aws.s3 >= 0.3.22`**, along with
Arrow. Qualification found that 0.3.21 omitted a signed
`x-amz-content-sha256` header that the bundled S3 service requires; this is an
upstream client issue, not permission to weaken server request authentication.
See the [upstream signing issue](https://github.com/cloudyr/aws.s3/issues/362)
and the [CRAN release](https://cran.r-project.org/package=aws.s3). The job report
records the actual task-local R dependency and admission result.

Current filesystem resources resolve a dataset ID through the node registry.
To pin several revisions simultaneously, `resource.yaml` uses a
revision-qualified dataset ID and the generated `registry.yaml` retains each
nonrevoked release's entry. The filesystem resource is
`imaging+dataset://<collection>.<revision>`. Its node must mount the store at the
same absolute path and set `dsimaging.registry_path` to the generated registry.
Armadillo's resource format similarly names the revision-qualified registry
entry; its injected JWT is not used as an S3 credential. The manager returns the
exact marker/registry/resource commands, without credentials.

This registry configuration is a current-reader limitation: the desired
administrator workload is only the store and resource. It is not described as
already solved by asking administrators to maintain another study registry.
Prepared compute profiles can mount/configure the single generated store
registry once, while the tool maintains all collection/revision entries.

The compatibility `images` roster projects reviewed source image assets.
Additional masks, RT references and partial-roster derived assets remain in the
relational manifest with their full lineage; `reader_projection` explicitly
lists those not projected. They are not dropped from storage. Existing R
snapshot admission expects one record per admitted sample for each projected
asset root, so pretending sparse longitudinal masks/derivations are a complete
root would be incorrect. The relational reader work below removes that gap.
Multi-file non-DICOM bundles such as MIRAX remain `file_bundle` assets, never
mislabelled as DICOM. Current-reader projection also inherits its 1 MiB
`files_json` record bound; very large series need a bounded relational reader
instead of weakening that admission limit.

## Proposed reader changes, after plug-and-play

1. Add a versioned `imaging+collection` resource form with a manifest location
   and optional explicit revision/current selector. Keep S3 credentials in the
   resource. Permit an administrator-selected filesystem manifest location in
   the resource itself, validated against profile-level allowed roots. The
   analyst receives only the resource name; no path/key is an analyst argument.
   This removes the per-collection registry dependency without weakening scope.
2. Resolve `current.json` once during admission, validate its manifest SHA-256,
   freeze the explicit revision and validate all case/series/asset relations,
   byte identities, source and geometry/reference provenance. Reject unknown
   major contract versions. A new release does not mutate an admitted snapshot.
3. Keep the **complete patient roster** as the privacy unit while allowing
   several cases/series/ROI/derived assets per patient, missing optional masks,
   WSI pyramids, MRI frames and RT references. Trusted computations select
   scientific inputs inside that admitted collection; aggregates retain
   dsBase-aligned patient-level disclosure gates. Sparse assets must never
   silently shrink the admitted privacy cohort.
4. Bind derived identities to exact input revision plus asset/file digests and
   the effective tool/model/parameters/reference geometry. Add a trusted
   server-side writeback adapter with a scoped writer capability, staging and
   explicit finalize. Analysts never receive the capability or individual
   derived assets. Register each derived generation and cache's full input
   patient set with the store. A source change invalidates dependent derivation
   identities even if a logical asset name is reused.
5. Add revocation checks before staging, at trusted-reference resolution and
   before result acceptance. A site-local deletion coordinator must drain active
   sessions/jobs, reject renewed capabilities, clear worker/session caches,
   propagate removal to registered derivatives/backups and return an
   acknowledgment. Until that exists, the store receipt honestly leaves compute
   and backup coordination pending. Revoking a manifest already blocks the
   current reader's subsequent admission/revalidation; it does not erase RAM.
6. Preserve current CSV/file functionality and optional Arrow/S3 adapters. Add
   shared Python/R contract fixtures for single-file, DICOM, multi-series,
   geometry/RT references, sparse masks, derived generations and revocation,
   including a malicious out-of-scope URI and version drift.

All changes are resource/runtime preparation. They introduce no per-analysis
contracts, administrator study rosters, operation approvals or new analyst
credentials. Scientific capability and disclosure decisions remain inside the
prepared DataSHIELD server profile.
