# Releasing

1. Bump `__version__` in `src/fixtureodds/_version.py` and add a section to `CHANGELOG.md`.
2. Commit, push, and wait for CI.
3. Publish a GitHub release whose tag is the version (`v0.2.0` or `0.2.0`).

The `Release` workflow tests, builds and uploads to PyPI through trusted publishing (PyPI project
`fixtureodds`, publisher: this repository, workflow `release.yml`, environment `pypi`). No token is
stored in the repository.
