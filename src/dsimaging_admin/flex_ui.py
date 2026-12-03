"""The single dsimaging manager application.

Run with ``dsimaging start --home PATH``. This is a trusted data-manager
interface; the launcher binds it to loopback by default.
"""

from __future__ import annotations

import hashlib
import json
import os
from pathlib import Path

import requests
import streamlit as st

from dsimaging_admin.collection import CollectionStore
from dsimaging_admin.manager import (
    audit, clear_intake, home_path, load_profile, private_directory,
    pseudonym_secret, register_opal, save_profile, stage_uploads,
)


PAGES = ["Collections", "Add images", "Resource", "Store settings"]
STORE_CHOICES = ["A local folder", "My institution's S3", "A bundled S3 managed for me"]


def _flash(message: str) -> None:
    st.session_state["notice"] = message


def _error(exc: Exception, profile: dict | None = None) -> None:
    if isinstance(exc, (ValueError, FileNotFoundError)):
        message = str(exc)
        for key, value in (profile or {}).items():
            if any(word in key.lower() for word in ("secret", "token", "password", "access_key")) and value:
                message = message.replace(str(value), "[protected]")
        st.error(message)
    else:
        st.error("The action could not finish. Check the store connection and input values, then retry. "
                 f"({type(exc).__name__})")


def _clear_review() -> None:
    for key in list(st.session_state):
        if key.startswith(("review_", "connector_")) or key == "release_key":
            del st.session_state[key]


def _fingerprint(preview: dict) -> str:
    from dsimaging_admin.ingest import sha256_file

    identities = []
    for asset in preview.get("assets", []):
        for value in asset.get("files", [asset["path"]]):
            path = Path(value)
            identities.append((asset["asset_id"], path.name, path.stat().st_size, sha256_file(path)))
    return hashlib.sha256(json.dumps(sorted(identities)).encode()).hexdigest()


def _show_local_slice(assets: list[dict]) -> None:
    import numpy as np

    images = [asset for asset in assets if asset.get("role", "image") == "image"
              and asset.get("kind") in {"nifti", "dicom"}]
    if not images or not st.checkbox("Show one local slice", key="deid_show_slice"):
        return
    index = st.selectbox("Image to preview", range(len(images)), format_func=lambda value: images[value]["asset_id"], key="deid_image")
    asset = images[index]
    try:
        if asset["kind"] == "nifti":
            import nibabel as nib
            volume = nib.load(asset["path"])
            selection = [slice(None), slice(None)]
            selection.extend(length // 2 for length in volume.shape[2:])
            pixels = np.asarray(volume.dataobj[tuple(selection)], dtype=float)
        else:
            import pydicom
            files = asset.get("files") or sorted(str(path) for path in Path(asset["path"]).glob("*.dcm"))
            pixels = np.asarray(pydicom.dcmread(files[len(files) // 2]).pixel_array, dtype=float)
            while pixels.ndim > 2:
                pixels = pixels[len(pixels) // 2]
        finite = pixels[np.isfinite(pixels)]
        low, high = np.percentile(finite, [1, 99]) if finite.size else (0, 1)
        display = np.clip(np.nan_to_num((pixels - low) / max(float(high - low), 1e-12)), 0, 1)
        st.image(display, caption="Local preview for review; one slice cannot establish de-identification.", width=400)
    except Exception:
        st.info("This image needs a compatible local viewer or codec. Complete pixel review in your usual imaging software.")


def _mask_references(preview: dict, current: dict | None) -> tuple[dict, bool]:
    from dsimaging_admin.ingest import _same_geometry

    masks = [asset for asset in preview.get("assets", []) if asset.get("kind") == "nifti" and asset.get("role") == "mask"]
    selections = {}
    if not masks:
        return selections, True
    images = {asset["asset_id"]: asset for asset in (current or {}).get("assets", []) + preview["assets"]
              if asset.get("kind") == "nifti" and asset.get("role", "image") == "image"}
    with st.expander("Mask reference images", expanded=any(not mask.get("derived_from") for mask in masks)):
        st.caption("Select the matching image for each mask. Geometry must agree; the store also checks patient identity when releasing a relation.")
        for mask in masks:
            candidates = [identifier for identifier, image in images.items() if _same_geometry(mask["geometry"], image["geometry"])]
            defaults = mask.get("derived_from", [])
            options = [None, "__unlinked__", *candidates]
            default = options.index(defaults[0]) if len(defaults) == 1 and defaults[0] in candidates else 0
            def label(value):
                if value is None:
                    return "Choose a reference"
                if value == "__unlinked__":
                    return "Retain without a reference (reviewed)"
                return f"{value} · patient {images[value]['patient_id']}"
            selections[mask["asset_id"]] = st.selectbox(f"Reference for {mask['asset_id']}", options, index=default,
                                                         format_func=label, key="deid_ref_" + mask["asset_id"])
    return selections, all(value is not None for value in selections.values())


def _store_label(profile: dict) -> str:
    if profile["backend"] == "filesystem":
        return "Local folder"
    return "Managed S3" if _managed(profile) else "Institution S3"


def _managed(profile: dict) -> bool:
    return bool(profile.get("managed") or profile.get("provider") == "bundled")


def _managed_root(home: Path, profile: dict) -> Path:
    return Path(profile.get("managed_root", profile.get("bundled_root", home / "bundled-s3")))


def render_connection(home: Path, profile: dict | None = None) -> None:
    st.subheader("Where do the images live?")
    st.write("Start with a folder on this machine, connect an existing S3, or let dsimaging run a local S3 for you.")
    existing = profile or {}
    selected = 0 if existing.get("backend", "filesystem") == "filesystem" else (2 if _managed(existing) else 1)
    choice = st.radio("Choose your store", STORE_CHOICES, index=selected, key="connect_kind")
    candidate = {}
    if choice == STORE_CHOICES[0]:
        folder = st.text_input("Collection folder", existing.get("root", str(home / "store")), key="connect_folder")
        st.caption("No S3 or background service is needed. The DataSHIELD compute server must be able to read this folder.")
        candidate = {"backend": "filesystem", "root": str(Path(folder).expanduser().resolve())}
    elif choice == STORE_CHOICES[1]:
        endpoint = st.text_input("S3 endpoint", existing.get("endpoint_url", existing.get("endpoint", "")),
                                 placeholder="Leave empty for AWS S3", key="connect_endpoint")
        bucket = st.text_input("Bucket", existing.get("bucket", "imaging-data"), key="connect_bucket")
        region = st.text_input("Region", existing.get("region_name", existing.get("region", "us-east-1")), key="connect_region")
        auth = st.radio("Manager credentials", ["IAM role or named AWS profile", "Access key and secret"],
                        index=1 if existing.get("access_key") else 0, key="connect_auth")
        candidate = {"backend": "s3", "endpoint_url": endpoint.strip(), "bucket": bucket.strip(), "region_name": region.strip()}
        if auth == "Access key and secret":
            candidate["access_key"] = st.text_input("Manager access key", type="password", key="connect_access")
            candidate["secret_key"] = st.text_input("Manager secret key", type="password", key="connect_secret")
            candidate["session_token"] = st.text_input("Session token (optional)", type="password", key="connect_session")
        else:
            candidate["profile_name"] = st.text_input("AWS profile (optional)", existing.get("profile_name", ""), key="connect_aws_profile")
            st.caption("Leave the profile empty to use the compute environment's IAM role and standard AWS credential chain.")
        with st.expander("Connection options"):
            candidate["prefix"] = st.text_input("Store prefix (optional)", existing.get("prefix", ""), key="connect_prefix")
            styles = ["auto", "path", "virtual"]
            candidate["addressing_style"] = st.selectbox("S3 address style", styles,
                                                        index=styles.index(existing.get("addressing_style", "auto")), key="connect_style")
            encryptions = ["Provider default", "SSE-S3", "SSE-KMS"]
            enc = st.selectbox("Encryption at rest", encryptions, key="connect_encryption")
            if enc == "SSE-S3":
                candidate["sse"] = "AES256"
            elif enc == "SSE-KMS":
                candidate["sse"] = "aws:kms"
                candidate["sse_kms_key_id"] = st.text_input("KMS key ID", key="connect_kms")
            ca = st.text_input("Private certificate authority file (optional)", key="connect_ca")
            if ca:
                candidate["verify"] = ca
        st.caption("Use a writer identity here. Give DataSHIELD a separate reader identity. Credentials are saved privately on this machine.")
    else:
        st.info("dsimaging installs a pinned, hash-verified Versity S3 Gateway binary and manages it on this machine.")
        st.caption("The local service uses a private data folder and separate writer and reader identities.")
        service_root = _managed_root(home, existing)
        saved_path = service_root / "service.json"
        saved_service = json.loads(saved_path.read_text()) if saved_path.exists() else {}
        default_host = saved_service.get("host", os.environ.get("DSIMAGING_BUNDLED_HOST", "127.0.0.1"))
        if not saved_service and default_host not in {"127.0.0.1", "0.0.0.0", "::1"}:
            raise ValueError("DSIMAGING_BUNDLED_HOST must be 127.0.0.1, ::1 or 0.0.0.0.")
        network_choices = ["This machine only", "Private compute network (all interfaces)"]
        binding_key = f"_saved_{default_host}_{saved_service.get('port', 19010)}" if saved_service else ""
        port = st.number_input("Local S3 port", min_value=1024, max_value=65534,
                               value=int(saved_service.get("port", 19010)), disabled=bool(saved_service), key="connect_port" + binding_key)
        with st.expander("Network options"):
            network = st.radio("S3 connections from", network_choices,
                               index=0 if default_host in {"127.0.0.1", "::1"} else 1,
                               disabled=bool(saved_service), key="connect_bind" + binding_key)
            st.caption("For remote access, restrict the port to compute nodes with firewall rules and use an HTTPS proxy. "
                       "Inside a container this binds its network; host port publishing still controls access.")
        bind_host = (default_host if saved_service else "0.0.0.0" if network == network_choices[1]
                     else "::1" if default_host == "::1" else "127.0.0.1")
        if saved_service:
            st.caption(f"Saved service: {bind_host}:{int(port)}. Reconnecting preserves its saved binding and port.")
    if st.button("Connect store" if profile else "Create my store", type="primary", key="connect_submit"):
        try:
            with st.spinner("Connecting your store…"):
                if choice == STORE_CHOICES[2]:
                    from dsimaging_admin import bundled
                    candidate = bundled.start(service_root, port=int(port), host=bind_host)
                    candidate.update({"backend": "s3", "managed": True, "managed_root": str(service_root)})
                if candidate["backend"] == "filesystem":
                    # Preserve an institution's existing ACL/mode on its store.
                    Path(candidate["root"]).mkdir(parents=True, exist_ok=True, mode=0o700)
                CollectionStore(candidate).list_collections()
                save_profile(home, candidate)
                audit(home, "store-connected", backend=candidate["backend"])
                _clear_review()
                st.session_state["next_page"] = "Collections"
                _flash("Your store is ready. Create a collection to add your first images.")
                st.rerun()
        except Exception as exc:
            _error(exc, candidate)


def _collection_picker(store: CollectionStore, key: str) -> tuple[str | None, list[dict]]:
    rows = store.list_collections()
    if not rows:
        st.info("Create a collection on the Collections screen first.")
        return None, rows
    labels = {row["collection_id"]: f"{row.get('title') or row['collection_id']} · {row.get('project', 'default')}" for row in rows}
    selected = st.selectbox("Collection", list(labels), format_func=labels.get, key=key)
    return selected, rows


def _asset_rows(assets: list[dict]) -> list[dict]:
    return [{"Asset": asset.get("asset_id", ""), "Patient": asset.get("patient_id", ""),
             "Case": asset.get("case_id", ""), "Series": asset.get("series_id", ""),
             "Type": asset.get("kind", ""), "Role": asset.get("role", "image"),
             "Derived from": ", ".join(asset.get("derived_from", [])),
             "Geometry": json.dumps(asset.get("geometry", {}), sort_keys=True)}
            for asset in assets]


def render_collections(home: Path, store: CollectionStore) -> None:
    st.subheader("Your collections")
    rows = store.list_collections()
    if rows:
        st.dataframe(rows, hide_index=True, width="stretch")
    else:
        st.write("A collection holds related images, masks and derived results. Each release keeps an immutable version.")
    with st.expander("Create a collection", expanded=not rows):
        with st.form("create_collection"):
            name = st.text_input("Collection ID", placeholder="lung-research", key="new_collection")
            title = st.text_input("Title (optional)", key="new_title")
            project = st.text_input("Project", value="default", key="new_project")
            create = st.form_submit_button("Create collection", type="primary")
        if create:
            try:
                store.create_collection(name.strip(), project=project.strip(), title=title.strip() or None)
                audit(home, "collection-created", collection_id=name.strip())
                _flash("Collection created. Use Add images to preview and release your first version.")
                st.rerun()
            except Exception as exc:
                _error(exc)
    if not rows:
        return
    collection, _ = _collection_picker(store, "browse_collection")
    current = store.current(collection)
    if not current:
        st.info("This collection is ready for its first release. Open Add images.")
        return
    revisions = store.revisions(collection)
    revision_ids = [item["revision"] if isinstance(item, dict) else item for item in revisions]
    st.caption(f"Current release: {current['revision']} · {len(current.get('assets', []))} assets · {len(revision_ids)} releases")
    st.dataframe(_asset_rows(current.get("assets", [])), hide_index=True, width="stretch")
    with st.expander("Release history and derived assets"):
        st.dataframe(revisions, hide_index=True, width="stretch")
        derived = [asset for asset in current.get("assets", []) if asset.get("derived_from") or asset.get("generation")]
        if derived:
            st.dataframe(_asset_rows(derived), hide_index=True, width="stretch")
        else:
            st.caption("No derived assets have been written back yet.")
    with st.expander("Delete a patient everywhere"):
        st.write("This removes the patient's source and derived assets from all collections in this store, revokes affected releases, "
                 "and clears local intake. Existing compute sessions must be closed and their caches invalidated as listed in the deletion receipt.")
        patients = sorted({str(asset["patient_id"]) for asset in current.get("assets", []) if asset.get("patient_id")})
        if not patients:
            return
        patient = st.selectbox("Patient to delete", patients, key="delete_patient")
        confirmation = st.text_input("Type the patient ID to confirm deletion", key="delete_confirmation")
        if st.button("Delete patient everywhere", disabled=confirmation != patient, key="delete_submit"):
            try:
                receipts = [store.delete_patient(row["collection_id"], patient) for row in store.list_collections()]
                clear_intake(home)
                _clear_review()
                audit(home, "patient-deleted", count=len(receipts))
                st.session_state["deletion_receipt"] = receipts
                _flash("Patient deletion completed for this store. Local intake was cleared. Review the cache invalidation receipts in Store settings.")
                st.rerun()
            except Exception as exc:
                _error(exc)


def _connector_source(home: Path) -> tuple[list[str], dict]:
    from dsimaging_admin.connectors import DICOMwebConnector, IDCConnector, XNATConnector

    kind = st.selectbox("Source service", ["DICOMweb (Orthanc / dcm4chee)", "XNAT", "IDC search", "IDC manifest"], key="source_service")
    licence = st.text_input("Source licence", key="source_licence", placeholder="CC BY 4.0, or your institution's research agreement")
    doi = st.text_input("Source DOI (if available)", key="source_doi")
    source_is_public = st.checkbox("This is a public, de-identified source with reviewed usage terms", key="source_public")
    session = requests.Session()
    endpoint = ""
    if kind.startswith("IDC"):
        if kind == "IDC manifest":
            manifest = st.file_uploader("IDC discovery manifest (JSON)", type=["json"], key="idc_manifest")
            query = (manifest.getvalue().decode("utf-8") if manifest else "[]",)
        else:
            ids = st.text_area("Series Instance UIDs (one per line)", key="idc_uids")
            query = ({"terms": {"SeriesInstanceUID": [item.strip() for item in ids.splitlines() if item.strip()]}},)
            st.caption("Searches at most 20 exact series and retrieves the licence and citation for each. Narrow larger cohorts into batches.")
        connector = IDCConnector()
    else:
        endpoint = st.text_input("Source URL", key="source_endpoint", placeholder="https://images.example.org/dicom-web")
        credential_kind = st.selectbox("Source authentication", ["None", "Bearer token", "Username and password"], key="source_auth")
        if credential_kind == "Bearer token":
            token = st.text_input("Source token", type="password", key="source_token")
            session.headers["Authorization"] = "Bearer " + token
        elif credential_kind == "Username and password":
            username = st.text_input("Source username", key="source_username")
            password = st.text_input("Source password", type="password", key="source_password")
            session.auth = (username, password)
        if kind.startswith("DICOMweb"):
            query = (st.text_input("Study UID", key="source_study"),)
            connector = DICOMwebConnector(endpoint, session=session) if endpoint else None
        else:
            query = tuple(st.text_input(label, key="source_" + label.lower()) for label in ("Project", "Subject", "Experiment"))
            connector = XNATConnector(endpoint, session=session) if endpoint else None
    signature = hashlib.sha256(json.dumps([kind, endpoint, query, licence, doi, source_is_public]).encode()).hexdigest()
    if st.button("Discover series", key="source_discover"):
        try:
            if not connector:
                raise ValueError("Enter the source URL.")
            if not licence and not kind.startswith("IDC"):
                raise ValueError("Record the source licence or research agreement before staging a series.")
            with st.spinner("Discovering available series…"):
                if kind == "IDC manifest":
                    series = connector.discover(json.loads(query[0]))
                elif kind == "IDC search":
                    if not query[0]["terms"]["SeriesInstanceUID"]:
                        raise ValueError("Enter at least one Series Instance UID.")
                    series = connector.discover_remote(query[0], max_series=20)
                else:
                    series = connector.discover(*query, licence=licence, source_doi=doi)
                st.session_state["connector_series"] = series
                st.session_state["connector_signature"] = signature
        except Exception as exc:
            _error(exc)
    series = st.session_state.get("connector_series", []) if st.session_state.get("connector_signature") == signature else []
    if series:
        st.caption(f"{len(series)} series discovered. Each series retains its own source, licence and completeness record.")
        st.dataframe([{"Series": row["series_id"], "Expected instances": row["expected_instances"],
                       "Licence": row["provenance"].get("licence", ""), "Source DOI": row["provenance"].get("source_doi", "")}
                      for row in series], hide_index=True, width="stretch")
        labels = [str(row.get("series_uid", row.get("series_id", index))) for index, row in enumerate(series)]
        choices = st.multiselect("Series to stage", range(len(series)), format_func=lambda index: labels[index], key="source_selected")
        if st.button("Stage selected series", disabled=not choices, key="source_stage"):
            try:
                paths = []
                series_sources = []
                progress = st.progress(0.0, text="Staging series privately…")
                for position, index in enumerate(choices):
                    destination = private_directory(home / "connector-stage" / signature / str(index))
                    series_paths = [str(path) for path in connector.stage(series[index], destination)]
                    paths.extend(series_paths)
                    series_sources.append({"files": series_paths, "provenance": dict(series[index]["provenance"], source_is_public=source_is_public),
                                           "expected_instances": series[index]["expected_instances"]})
                    progress.progress((position + 1) / len(choices), text=f"Staged {position + 1} of {len(choices)} series")
                st.session_state["connector_paths"] = paths
                st.session_state["connector_staged_signature"] = signature
                st.session_state["connector_provenance"] = {"source_is_public": source_is_public, "source_doi": doi,
                                                             "licence": licence or "; ".join(sorted({item["provenance"]["licence"] for item in series_sources})),
                                                             "series_sources": series_sources}
                st.success("Series staged locally. Continue with the privacy preview below.")
            except Exception as exc:
                _error(exc)
    session.close()
    if st.session_state.get("connector_staged_signature") != signature:
        return [], {}
    return st.session_state.get("connector_paths", []), st.session_state.get("connector_provenance", {})


def render_add_images(home: Path, store: CollectionStore) -> None:
    from dsimaging_admin.ingest import prepare_assets, preview_assets

    st.subheader("Add images")
    collection, _ = _collection_picker(store, "intake_collection")
    if not collection:
        return
    source = st.radio("Choose images", ["Drop a folder", "Drop files or a ZIP", "Folder on this machine", "Try a public sample", "DICOMweb, XNAT or IDC"], key="intake_source")
    paths = []
    provenance = {}
    if source.startswith("Drop"):
        files = st.file_uploader("DICOM, NIfTI, masks and other imaging assets", accept_multiple_files="directory" if source == "Drop a folder" else True,
                                 key="intake_files", help="ZIP files keep nested DICOM folders intact. Only private local staging happens at this step.")
        if st.button("Stage files", disabled=not files, key="stage_files"):
            try:
                progress = st.progress(0.0, text="Saving private local intake…")
                paths = stage_uploads(home, files, progress=lambda value, name: progress.progress(value, text=f"Saving {name}"))
                st.session_state["review_paths"] = paths
                st.success("Files staged locally. Preview them before release.")
            except Exception as exc:
                _error(exc)
        paths = st.session_state.get("review_paths", [])
        st.caption("Reselect the same files after an interruption to resume verified local staging. Your browser may need to resend the files.")
    elif source == "Folder on this machine":
        local = st.text_input("Image file or folder", key="intake_local", placeholder="/data/research-export")
        paths = [local] if local else []
        st.caption("The preview reads this path locally. Source originals are kept; only prepared copies are released to the store.")
    elif source == "Try a public sample":
        from dsimaging_admin.ingest import public_sample_sources
        sample = public_sample_sources(os.environ.get("DSIMAGING_SAMPLE_BASE", "/workspace/dsimaging/design/astra"))["amos"]
        provenance = sample["provenance"]
        st.write("Try one AMOS22 image and its mask, about 15 MB, published under CC BY 4.0. Source DOI: 10.5281/zenodo.7262581.")
        if st.button("Load public AMOS sample", key="intake_sample"):
            try:
                with st.spinner("Loading and verifying the public sample…"):
                    folder = Path(sample["paths"][0])
                    if not folder.exists():
                        from dsimaging_admin.samples import download_public_sample
                        folder = download_public_sample(home / "uploads" / "public-amos")
                    else:
                        from dsimaging_admin.ingest import sha256_file
                        from dsimaging_admin.samples import AMOS_MEMBERS
                        if any(not (folder / item["filename"]).is_file() or
                               sha256_file(folder / item["filename"]) != item["sha256"] for item in AMOS_MEMBERS):
                            raise ValueError("The local public sample does not match the pinned source hashes.")
                    st.session_state["review_sample_paths"] = [str(folder)]
                st.success("Public image and mask are ready for a local preview.")
            except Exception as exc:
                _error(exc)
        paths = st.session_state.get("review_sample_paths", [])
    else:
        paths, provenance = _connector_source(home)
    with st.expander("Source and patient mapping", expanded=source != "DICOMweb, XNAT or IDC"):
        if not provenance:
            provenance = {"source_doi": st.text_input("Source DOI (optional)", key="intake_doi"),
                          "licence": st.text_input("Licence or research agreement", key="intake_licence"),
                          "source_is_public": st.checkbox("Public de-identified data; usage terms reviewed", key="intake_public")}
        mapping_text = st.text_area("Patient mapping (optional JSON)", value="{}", key="intake_mapping",
                                    help='Map original patient IDs, filenames or folders to the pseudonymous IDs in your Opal table. Example: {"case01.nii.gz": "P001"}. Otherwise private data gets stable local pseudonyms.')
    mapping = {}
    try:
        mapping = json.loads(mapping_text)
        if not isinstance(mapping, dict) or any(not isinstance(value, str) or not value for value in mapping.values()):
            raise ValueError("Patient mapping must be a JSON object with nonempty patient IDs.")
    except (ValueError, json.JSONDecodeError) as exc:
        st.error(str(exc))
        return
    signature = hashlib.sha256(json.dumps([collection, paths, mapping, provenance], sort_keys=True).encode()).hexdigest()
    if st.button("Preview privacy and quality", type="primary", disabled=not paths, key="intake_preview"):
        try:
            with st.spinner("Reviewing metadata and geometry locally…"):
                preview = preview_assets(paths, patient_mapping=mapping, provenance=provenance)
                st.session_state["review_result"] = preview
                st.session_state["review_signature"] = signature
                st.session_state["review_fingerprint"] = _fingerprint(preview)
                st.session_state["release_key"] = "ui-" + hashlib.sha256((signature + st.session_state["review_fingerprint"]).encode()).hexdigest()
        except Exception as exc:
            _error(exc)
    if st.session_state.get("review_signature") != signature:
        return
    preview = st.session_state["review_result"]
    st.subheader("Local preview")
    st.dataframe(_asset_rows(preview.get("assets", [])), hide_index=True, width="stretch")
    _show_local_slice(preview.get("assets", []))
    deid = preview.get("deidentification", {})
    st.json(deid, expanded=False)
    qc = preview.get("qc", [])
    if qc:
        st.dataframe(qc, hide_index=True, width="stretch")
    else:
        st.success("No completeness or geometry issues were detected in this preview.")
    references, references_ready = _mask_references(preview, store.current(collection))
    st.caption("Metadata checks do not prove that pixels are de-identified. Review faces, burned-in text, overlays and source usage terms locally.")
    profiles = ["research-v1"] + (["Public source — preserve reviewed bytes"] if provenance.get("source_is_public") else [])
    profile_name = st.selectbox("De-identification profile", profiles, key="deid_profile")
    preserve_public = profile_name != "research-v1"
    st.write("Keeps the reviewed public source unchanged and records its licence and provenance." if preserve_public else
             "Removes identifying DICOM fields and private tags, replaces patient and DICOM UIDs consistently, and records the preparation parameters.")
    date_policy = st.radio("Dates", ["Remove dates", "Shift dates"], horizontal=True, key="deid_dates")
    shift = int(st.number_input("Date shift in days", min_value=-36500, max_value=36500, value=0, key="deid_shift")) if date_policy == "Shift dates" else None
    metadata_reviewed = st.checkbox("I reviewed metadata, patient mapping and source permissions", key="deid_metadata")
    pixels_reviewed = st.checkbox("I reviewed pixels and other content for identifying information", key="deid_pixels")
    opaque = any(asset.get("kind") in {"wsi", "other"} for asset in preview.get("assets", []))
    external_reviewed = st.checkbox("An appropriate tool has de-identified this format, including slide labels and associated images", key="deid_external") if opaque else False
    derived = st.checkbox("These are derived results from assets already in this collection", key="intake_derived")
    parents = []
    conversion = {}
    if derived:
        current = store.current(collection) or {}
        parents = st.multiselect("Source asset IDs", [asset["asset_id"] for asset in current.get("assets", [])], key="derived_parents")
        conversion_text = st.text_area("Conversion or analysis parameters (JSON)", value="{}", key="derived_parameters")
        try:
            conversion = json.loads(conversion_text)
            if not isinstance(conversion, dict):
                raise ValueError("Parameters must be a JSON object.")
        except ValueError as exc:
            st.error(str(exc))
            return
    ready = bool(preview.get("assets")) and not any(item.get("severity") == "error" for item in qc)
    can_prepare = (ready and references_ready and metadata_reviewed and pixels_reviewed and bool(provenance.get("licence"))
                   and (not derived or bool(parents)) and (not opaque or external_reviewed or preserve_public))
    preparation_signature = hashlib.sha256(json.dumps([signature, st.session_state["review_fingerprint"],
                                                       profile_name, shift, parents, conversion, external_reviewed, references], sort_keys=True).encode()).hexdigest()
    if st.button("Prepare local preview", disabled=not can_prepare, key="intake_prepare"):
        try:
            if _fingerprint(preview) != st.session_state["review_fingerprint"]:
                raise ValueError("The source files changed after the preview. Preview them again before release.")
            with st.spinner("Preparing private copies for your review…"):
                deid_profile = {"name": profile_name, "pseudonym_secret": pseudonym_secret(home),
                                "date_shift_days": shift, "metadata_reviewed": metadata_reviewed,
                                "pixel_reviewed": pixels_reviewed, "external_deid_reviewed": external_reviewed,
                                "source_is_public": bool(provenance.get("source_is_public"))}
                staged = private_directory(home / "prepared" / preparation_signature)
                assets = prepare_assets(paths, staging_dir=staged, patient_mapping=mapping,
                                        profile=None if preserve_public else deid_profile, provenance=provenance)
                if len(assets) != len(preview["assets"]):
                    raise ValueError("The source inventory changed. Preview the source again.")
                prepared_ids = {source_asset["asset_id"]: prepared_asset["asset_id"]
                                for source_asset, prepared_asset in zip(preview["assets"], assets)}
                for source_asset, asset in zip(preview["assets"], assets):
                    reference = references.get(source_asset["asset_id"])
                    if reference:
                        asset["derived_from"] = [] if reference == "__unlinked__" else [prepared_ids.get(reference, reference)]
                        asset["provenance"]["reference_review"] = "explicitly retained without reference" if reference == "__unlinked__" else "manager selected matching geometry"
                    if derived:
                        asset["derived_from"] = parents
                st.session_state["review_prepared"] = assets
                st.session_state["review_prepared_signature"] = preparation_signature
                prepared_provenance = {name: value for name, value in provenance.items() if name != "series_sources"}
                prepared_preview = preview_assets([asset["path"] for asset in assets], provenance=prepared_provenance)
                st.session_state["review_prepared_deid"] = prepared_preview["deidentification"]
                st.session_state["review_prepared_fingerprint"] = _fingerprint(prepared_preview)
        except Exception as exc:
            _error(exc)
    prepared = st.session_state.get("review_prepared", []) if st.session_state.get("review_prepared_signature") == preparation_signature else []
    if prepared:
        st.write("Prepared copies — these patient IDs will appear in the collection:")
        st.dataframe(_asset_rows(prepared), hide_index=True, width="stretch")
        st.json(st.session_state["review_prepared_deid"], expanded=False)
    st.caption("Releasing writes prepared images and verified hashes, then advances the current collection pointer. Retrying the same release is safe.")
    def release_action():
        try:
            with st.spinner("Preparing and verifying the immutable release…"):
                prepared_provenance = {name: value for name, value in provenance.items() if name != "series_sources"}
                prepared_preview = preview_assets([asset["path"] for asset in prepared], provenance=prepared_provenance)
                if _fingerprint(prepared_preview) != st.session_state["review_prepared_fingerprint"]:
                    raise ValueError("The prepared files changed. Prepare and review fresh local copies before release.")
                key = "ui-" + preparation_signature
                if derived:
                    release = store.add_derived(collection, prepared, idempotency_key=key, conversion=conversion)
                else:
                    source_summary = {name: provenance[name] for name in ("source_doi", "licence", "source_is_public", "source") if name in provenance}
                    release = store.finalize(collection, prepared, idempotency_key=key, source=source_summary)
                audit(home, "collection-released", collection_id=collection, revision=release["revision"])
                clear_intake(home)
                _clear_review()
                st.session_state["last_release"] = release["revision"]
                _flash(f"Released {release['revision']}. Open Resource to connect this collection to DataSHIELD.")
                st.session_state["next_page"] = "Resource"
                st.session_state["reset_intake_widgets"] = True
        except Exception as exc:
            st.session_state["action_error"] = str(exc) if isinstance(exc, ValueError) else "The release could not finish. Check the store connection and retry."
    st.button("Release immutable version", type="primary", disabled=not can_prepare or not prepared,
              key="intake_release", on_click=release_action)


def render_resource(home: Path, store: CollectionStore, profile: dict) -> None:
    st.subheader("Connect to DataSHIELD")
    collection, _ = _collection_picker(store, "resource_collection")
    if not collection or not store.current(collection):
        st.info("Release a collection version before creating its resource settings.")
        return
    target = st.radio("DataSHIELD platform", ["Opal", "Armadillo"], horizontal=True, key="resource_target")
    project = st.text_input("DataSHIELD project", value="imaging", key="resource_project")
    default_name = collection.replace("-", "_").replace(".", "_") if target == "Armadillo" else collection
    name = st.text_input("Resource name", value=default_name, key=f"resource_name_{target}_{collection}")
    kwargs = {"project": project, "resource_name": name}
    if profile["backend"] == "s3":
        kwargs["resource_endpoint"] = st.text_input("S3 endpoint reachable by the compute server",
                                                     value=profile.get("endpoint_url", profile.get("endpoint", "")),
                                                     key="resource_compute_endpoint", placeholder="Leave empty for AWS S3")
        st.caption("Use the address the Opal/Rock or Armadillo node can reach. A localhost address only works when it shares this store's network namespace.")
    if target == "Armadillo":
        kwargs["armadillo_url"] = st.text_input("Armadillo URL", value="https://armadillo.example.org", key="resource_armadillo")
        kwargs["credentials_ref"] = st.text_input("Protected credential reference", value="imaging-reader", key="resource_creds_ref")
    try:
        plan = store.resource_settings(collection, target=target.lower(), **kwargs)
    except Exception as exc:
        _error(exc, profile)
        return
    st.write("Use these exact settings in the resource form on a compute server with dsImaging installed.")
    st.json(plan["resource"])
    for note in plan.get("reader_notes", []):
        st.info(note)
    st.caption(plan.get("credential_location", "Store reader credentials in the DataSHIELD resource; never in analyst code."))
    with st.expander("Complete settings and registration commands"):
        st.json(plan)
    st.download_button("Download resource settings", json.dumps(plan, indent=2), file_name=f"{collection}-{target.lower()}-resource.json",
                       mime="application/json", key="resource_download")
    if target == "Opal":
        with st.expander("Register with my Opal account"):
            st.caption("Your token is used for this request only. The existing project must allow you to create resources. Existing resources are preserved.")
            endpoint = st.text_input("Opal URL", placeholder="https://opal.example.org", key="opal_url")
            token = st.text_input("My Opal personal access token", type="password", key="opal_token")
            identity, secret = "", ""
            if plan.get("credentials_required"):
                reader = profile.get("reader", {})
                identity = profile.get("read_access_key", profile.get("reader_access_key", reader.get("access_key", "")))
                secret = profile.get("read_secret_key", profile.get("reader_secret_key", reader.get("secret_key", "")))
                if identity and secret:
                    st.caption("The managed store's dedicated reader identity will be sent securely to the Opal resource.")
                else:
                    identity = st.text_input("Read-only S3 access key", type="password", key="opal_reader_key")
                    secret = st.text_input("Read-only S3 secret key", type="password", key="opal_reader_secret")
            if st.button("Register resource in Opal", type="primary", disabled=not endpoint or not token, key="opal_register"):
                try:
                    result = register_opal(base_url=endpoint, token=token, resource=plan["resource"], identity=identity, secret=secret)
                    audit(home, "resource-registered", collection_id=collection, target="opal")
                    _flash(f"Registered {result['project']}.{result['name']} in Opal.")
                    st.session_state["reset_opal_widgets"] = True
                    st.rerun()
                except Exception as exc:
                    _error(exc, profile)


def render_settings(home: Path, store: CollectionStore, profile: dict) -> None:
    st.subheader("Store settings")
    st.write(f"Connected to: **{_store_label(profile)}**")
    st.caption("Restrict store access to your compute nodes and manager. Use HTTPS for remote S3 and an encrypted disk or provider encryption at rest.")
    with st.expander("Health and repair", expanded=True):
        if st.button("Check health and repair indexes", key="store_repair"):
            try:
                with st.spinner("Verifying stored bytes and indexes…"):
                    result = store.repair()
                    st.session_state["repair_result"] = result
                    audit(home, "store-repaired", backend=profile["backend"])
            except Exception as exc:
                _error(exc, profile)
        if "repair_result" in st.session_state:
            st.json(st.session_state["repair_result"])
        if _managed(profile):
            from dsimaging_admin import bundled
            root = _managed_root(home, profile)
            try:
                st.json(bundled.status(root))
            except Exception as exc:
                _error(exc, profile)
            if st.button("Start managed S3", key="managed_start"):
                try:
                    updated = bundled.start(root)
                    save_profile(home, {**profile, **updated})
                    _flash("Managed S3 started.")
                    st.rerun()
                except Exception as exc:
                    _error(exc)
            if st.button("Stop managed S3", key="managed_stop"):
                try:
                    bundled.stop(root)
                    _flash("Managed S3 stopped. Start it again before reading or releasing collections.")
                    st.rerun()
                except Exception as exc:
                    _error(exc)
    if profile["backend"] == "s3":
        with st.expander("Rotate credentials"):
            if _managed(profile):
                st.write("Rotate the managed writer and reader keys, then update existing DataSHIELD resources with the new reader identity.")
                if st.button("Rotate managed S3 keys", key="rotate_managed"):
                    try:
                        from dsimaging_admin import bundled
                        updated = bundled.rotate_keys(_managed_root(home, profile))
                        save_profile(home, {**profile, **updated})
                        audit(home, "credentials-rotated", backend="s3")
                        st.success("Keys rotated. Update existing DataSHIELD resources before the next analyst session.")
                    except Exception as exc:
                        _error(exc, profile)
            else:
                st.write("Create a replacement writer key with your S3 provider, save it here, then revoke the old key with the provider. "
                         "Rotate the resource's separate reader identity in Opal or Armadillo too.")
                access = st.text_input("New manager access key", type="password", key="rotate_access")
                secret = st.text_input("New manager secret key", type="password", key="rotate_secret")
                token = st.text_input("New session token (optional)", type="password", key="rotate_token")
                if st.button("Verify and save replacement keys", disabled=not access or not secret, key="rotate_save"):
                    try:
                        updated = {**profile, "access_key": access, "secret_key": secret, "session_token": token, "profile_name": ""}
                        CollectionStore(updated).list_collections()
                        save_profile(home, updated)
                        audit(home, "credentials-replaced", backend="s3")
                        st.success("Replacement writer credentials saved. Revoke the previous key with your provider.")
                    except Exception as exc:
                        _error(exc, updated)
    with st.expander("Local privacy and audit"):
        st.caption("Manager profiles, the pseudonym key and intake use private filesystem permissions. Keep the manager home on encrypted storage.")
        st.code(str(home / "manager-audit.jsonl"), language=None)
        if st.button("Clear unfinished local uploads", key="clear_intake"):
            clear_intake(home)
            _clear_review()
            st.success("Unfinished uploads and prepared copies cleared. Released collections remain available.")
        if "deletion_receipt" in st.session_state:
            st.json(st.session_state["deletion_receipt"])
    with st.expander("Connect a different store"):
        render_connection(home, profile)


def run_app() -> None:
    st.set_page_config(page_title="dsimaging", page_icon="◈", layout="wide")
    st.title("dsimaging")
    st.caption("Images ready for DataSHIELD · data manager workspace")
    if st.session_state.pop("reset_intake_widgets", False):
        for key in list(st.session_state):
            if key.startswith(("intake_", "deid_", "derived_", "source_")):
                del st.session_state[key]
    if st.session_state.pop("reset_opal_widgets", False):
        for key in ("opal_token", "opal_reader_key", "opal_reader_secret"):
            st.session_state.pop(key, None)
    if "next_page" in st.session_state:
        st.session_state["page"] = st.session_state.pop("next_page")
    home = home_path()
    try:
        profile = load_profile(home)
    except Exception as exc:
        _error(exc)
        return
    if not profile:
        render_connection(home)
        return
    st.sidebar.caption(_store_label(profile))
    page = st.sidebar.radio("Workspace", PAGES, key="page")
    st.sidebar.caption("Credentials stay with the manager and DataSHIELD resource. Analysts use the resource name.")
    if st.session_state.get("notice"):
        st.success(st.session_state.pop("notice"))
    if st.session_state.get("action_error"):
        st.error(st.session_state.pop("action_error"))
    try:
        store = CollectionStore(profile)
        if page == "Collections":
            render_collections(home, store)
        elif page == "Add images":
            render_add_images(home, store)
        elif page == "Resource":
            render_resource(home, store, profile)
        else:
            render_settings(home, store, profile)
    except Exception as exc:
        _error(exc, profile)



if __name__ == "__main__":
    run_app()
