"""Bounded UI acceptance and timing with an existing public AMOS sample.

This is administrator setup automation, not an analyst script. It opens no
external service and registers no resource. Run after installing the package:

  python tests/measure_flex_ui.py --home /tmp/dsimaging-ui-demo --output timing.json
"""

import argparse
import hashlib
import importlib.metadata
import json
import os
from pathlib import Path
import time

from streamlit.testing.v1 import AppTest
from dsimaging_admin.collection import CollectionStore
from dsimaging_admin.ingest import public_sample_sources
from dsimaging_admin.manager import load_profile
import dsimaging_admin.flex_ui


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--home", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--download", action="store_true", help="Ignore existing public files and include a fresh verified download")
    args = parser.parse_args()
    if (args.home / "profile.json").exists():
        parser.error("Choose a new manager home to measure first run.")
    if args.download:
        os.environ["DSIMAGING_SAMPLE_BASE"] = str(args.home / "no-existing-samples")
    sample = public_sample_sources()["amos"]
    source = Path(sample["paths"][0])
    if not source.exists() and not args.download:
        parser.error("The existing public AMOS sample is unavailable.")
    os.environ["DSIMAGING_HOME"] = str(args.home.resolve())
    start = time.perf_counter()
    app = AppTest.from_file(dsimaging_admin.flex_ui.__file__, default_timeout=120).run()
    app.button(key="connect_submit").click().run()
    app.text_input(key="new_collection").set_value("public-amos")
    app.text_input(key="new_title").set_value("AMOS public sample")
    app.text_input(key="new_project").set_value("public_samples")
    app.button(key="FormSubmitter:create_collection-Create collection").click().run()
    app.radio(key="page").set_value("Add images").run()
    app.radio(key="intake_source").set_value("Try a public sample").run()
    app.button(key="intake_sample").click().run()
    assert not app.error, [item.value for item in app.error]
    actual_source = Path(app.session_state["review_sample_paths"][0])
    source_bytes = sum(path.stat().st_size for path in actual_source.rglob("*") if path.is_file())
    app.button(key="intake_preview").click().run()
    app.selectbox(key="deid_profile").set_value("Public source — preserve reviewed bytes")
    app.checkbox(key="deid_metadata").check()
    app.checkbox(key="deid_pixels").check().run()
    app.button(key="intake_prepare").click().run()
    app.button(key="intake_release").click().run()
    elapsed = time.perf_counter() - start
    assert not app.exception, [item.value for item in app.exception]
    assert not app.error, [item.value for item in app.error]
    assert app.radio(key="page").value == "Resource"
    store = CollectionStore(load_profile(args.home))
    revision = store.current("public-amos")
    settings = store.resource_settings("public-amos", target="opal")
    record = {"mode": "real filesystem + Streamlit AppTest", "ui_seconds": elapsed,
              "source": "fresh verified AMOS download" if args.download else str(source), "source_bytes": source_bytes,
              "source_doi": sample["provenance"]["source_doi"], "licence": sample["provenance"]["licence"],
              "source_download_included": args.download, "human_review_time_included": False,
              "home": str(args.home.resolve()), "ui_module": dsimaging_admin.flex_ui.__file__,
              "ui_source_sha256": hashlib.sha256(Path(dsimaging_admin.flex_ui.__file__).read_bytes()).hexdigest(),
              "package_version": importlib.metadata.version("dsimaging-admin"),
              "streamlit_version": importlib.metadata.version("streamlit"),
              "assets": len(revision["assets"]), "patient_count": len({asset["patient_id"] for asset in revision["assets"]}),
              "revision": revision["revision"], "resource_settings": settings,
              "registered": False, "commands_for_manager": ["uv tool install .", "dsimaging start"],
              "limits": ("Fresh sample download included. " if args.download else "Sample was already downloaded. ") +
                        "Timing automates the UI and excludes human metadata/pixel review. No Opal server contacted."}
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(json.dumps(record, indent=2) + "\n")
    print(json.dumps({"ui_seconds": elapsed, "assets": record["assets"], "patient_count": record["patient_count"],
                      "home": record["home"], "output": str(args.output)}, indent=2))


if __name__ == "__main__":
    main()
