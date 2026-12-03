# Store flexibility implementation

Version 0.4.0 consolidates the controller into the manager package, makes
filesystem collections the default, adds immutable revisions and explicit
finalization, a managed hash-verified S3 binary, source connectors and a simple
UI. See README.md and docs/repository-merge.md. Docker/Apptainer/Helm recipes need
their respective hosts for runtime qualification. Local filesystem and S3
binary tests are recorded in the store-flex report.
