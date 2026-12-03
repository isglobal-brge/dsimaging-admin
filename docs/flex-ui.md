# The dsimaging manager

Install the single package and open its manager workspace:

```bash
uv tool install dsimaging-admin
dsimaging start
```

The distribution remains named `dsimaging-admin` during the local repository consolidation; `dsimaging` is the primary command. The first run asks **Where do the images live?** A local folder is the default and needs no S3, controller or Docker. The other choices connect an institution's S3 or install and run the pinned Versity S3 Gateway. Its two identities separate management writes from DataSHIELD reads. Existing S3 deployments, AWS credentials from IAM roles or named profiles, custom endpoints, address styles, CA certificates and SSE options use the same generic adapter.

The UI binds to localhost by default. This is a trusted manager application with access to local paths and patient metadata. A remote deployment needs an authenticated HTTPS reverse proxy and network restrictions; it must not be exposed as an analyst portal. Put the manager home on encrypted storage. The container/Apptainer/Helm modes run this same application and can use a mounted folder, institution S3 or the bundled S3 profile.

## Four screens

1. **Collections:** create a collection and project; browse patient/case/series/asset relations, release history and derived assets. Deleting a patient removes their assets and dependent generations across every collection in the connected store, revokes affected releases and clears owned local intake. The receipt explicitly records the additional compute-session/cache coordination that the current dsImaging reader needs. Original source folders and independent institutional backups are outside the manager's deletion ownership.
2. **Add images:** select a folder, files/ZIP, a local path, DICOMweb (Orthanc/dcm4chee), XNAT or IDC. Folder and ZIP uploads preserve DICOM grouping. Staging shows progress, verifies chunks and resumes identical retries. The local preview reports missing/duplicate instances, spacing and geometry, references, private/identifying DICOM elements and burned-in annotation flags. It can display one local image slice. A manager reviews pixels, metadata and usage terms, chooses date handling and optional patient mapping, then prepares copies for a second local preview. Only **Release immutable version** sends these reviewed copies to the store. A changed source/prepared file requires a fresh review. Stable idempotency keys make publication retries safe. Derived outputs name their parents and conversion parameters.
3. **Resource:** copy or download the exact Opal/Armadillo settings and the current-reader instructions. For S3, set the endpoint reachable by the compute node; a manager's localhost address does not reach a different server. No secret is included in a downloaded plan. Optionally register a new resource through the Opal API using the manager's personal access token and a dedicated S3 reader identity. The managed store supplies that identity internally; existing resources are never overwritten. The Opal project and its permission to create resources must already exist. Registration does not grant analyst permissions.
4. **Store settings:** verify stored bytes/indexes, inspect pending work, start/stop managed S3, rotate its keys, replace institution credentials, clear unfinished intake and view deletion receipts. Institution keys are created/revoked with the provider; the UI validates and saves their replacements. Updating the separate reader credentials in existing resources remains necessary after rotation. The append-only manager audit records actions without credentials; collection operations also have store audit records.

Metadata preparation removes reviewed identifying fields, private tags, NIfTI free text and extensions, and consistently pseudonymizes patient and DICOM UIDs. It is not a DICOM PS3.15 certification or a pixel anonymizer. Slide labels, recognizable anatomy, burned-in text and opaque formats require local review or an appropriate external de-identification tool. Already public material can preserve reviewed source bytes with explicit licence provenance. The stable pseudonym key stays in the private manager home; retain it securely to keep later batches consistent. Supply the pseudonymous patient mapping when linking to an existing Opal table. When several images match a NIfTI mask's geometry, **Mask reference images** requires an explicit matching-image choice or an explicit decision to retain an unlinked mask; preparation preserves that choice through pseudonymization.

Connector discovery freezes an expected per-series inventory and provenance before staging. The UI offers exact-UID IDC discovery and an IDC JSON-manifest import. It retains licence/DOI/completeness per series. Source session credentials are kept in manager memory, never serialized into collections or resource plans. Network protocol checks are bounded fixture tests here; actual institutional DICOMweb/XNAT authentication and current IDC endpoints need site tests.

## Resume and publication limits

Streamlit receives each browser file before application staging. Reselecting the same files verifies/reuses staged chunks; after a browser disconnect it may need to resend the file. This is resumable server staging, not a custom browser chunk-upload protocol. Remote connector staging resumes when the source provides a strong validator; final S3 transfers use the backend's resumable multipart state. The browser has Streamlit's configured per-file size limit; use the local-folder path for larger files. The UI never declares an incomplete upload ready for release.

The folder backend works only where the compute node can read the same absolute path. Current dsImaging still needs the generated node registry and profile option. Those steps are shown on Resource and are a reader integration gap, documented in the collection contract; no dsImaging changes are made here. After deletion, terminate any active compute session that can hold the patient's cached data, and consume the invalidation receipt. The store cannot erase an independent machine's unregistered memory/cache by itself.

## Claude's local visual walk

From the local worktree, use the installed user-space tool:

```bash
/workspace/dsimaging/venv-store/bin/dsimaging start --home /workspace/dsimaging/wt/store-flex/ui-public-amos --port 8510
```

Open `http://127.0.0.1:8510`. The retained `public-amos` collection is a real filesystem release of the small AMOS image/mask sample, with a resource plan. For a fresh wizard use a new `--home` path. Create a collection, choose **Try a public sample**, and click **Load public AMOS sample**. The UI verifies the local sample or downloads just the two pinned members (about 15 MB), records DOI `10.5281/zenodo.7262581` and licence `CC BY 4.0`, and stops for local review. Preview, choose **Public source — preserve reviewed bytes**, complete the two local-review checks, prepare, and release. The existing original sample is `/workspace/dsimaging/design/astra/case-studies-open-evidence/samples/amos-0088` if testing a local path instead. The manager sample is one patient and is not sufficient for an analyst aggregate subject to dsBase's usual minimum group size.

`tests/test_flex_ui.py` tests the real wizard → NIfTI scrub → release → resource → deletion flow with Streamlit AppTest, per-series connector provenance, changed-after-review rejection, private state, upload retries/ZIP traversal and mocked Opal registration. `tests/measure_flex_ui.py` measures a new-home workflow and leaves the UI runnable; `--download` also measures a fresh verified AMOS download. Its receipt pins the UI source hash and distinguishes processing time from human review. The clean-install environment measured approximately five seconds including download and all automated UI actions; metadata/pixel review by a human is additional. Live Opal registration, real browser reconnection, large transfers and deployed proxy authentication still require host tests.

The Opal request format follows the official [opalr resource implementation](https://github.com/obiba/opalr/blob/master/R/opal.resource.R) and [authentication implementation](https://github.com/obiba/opalr/blob/master/R/opal.R). The UI uses a personal token, TLS for remote hosts, the session CSRF token, bounded timeouts, and rejects redirects; credentials do not enter logs or returned registration receipts.
