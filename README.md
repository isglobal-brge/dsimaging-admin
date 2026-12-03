# dsimaging-admin is superseded

**Use [isglobal-brge/dsimaging-store](https://github.com/isglobal-brge/dsimaging-store).**
The complete tool and its history now live there. This repository retains its
history and a small transitional PyPI package; it no longer implements the tool.

## Switch

Remove the old distribution, then install the replacement in the environment
where you used the tool:

```sh
python -m pip uninstall dsimaging-admin
python -m pip install --upgrade --force-reinstall dsimaging-store
# Or, for an isolated command-line installation:
pipx install dsimaging-store
```

Reinstallation restores the `dsimaging` command if removing the previous
distribution removed that shared command file. For a fresh environment,
`python -m pip install dsimaging-store` is sufficient.

Run `dsimaging start` for the **dsImaging store** web interface and
`dsimaging-store --help` for the CLI. Replace `dsimaging-admin` with
`dsimaging-store` in scripts, and Python imports of `dsimaging_admin` with
`dsimaging_store`. The person operating the tool remains the data manager.
Existing `DSIMAGING_HOME`, storage profiles, collections and resource settings
continue to work; no data migration is needed for this rename.

If you installed with pipx, remove the old isolated installation first with
`pipx uninstall dsimaging-admin`, then install `dsimaging-store`.
Version 0.4.0 of this transitional distribution depends on `dsimaging-store`;
its only command, `dsimaging-admin`, prints this notice. It does not forward old
arguments or replace the new package's commands. Install `dsimaging-store`
directly for future updates.
