# Contributing

Thanks for helping. For anything larger than a small fix, open an issue first so we can agree on the approach.

## Set up

```bash
git clone https://github.com/vsharm29/agentvolley
cd agentvolley
python -m venv .venv
source .venv/bin/activate        # Windows: .venv\Scripts\activate
pip install -e . ruff
python -m unittest discover -s tests
ruff check .
```

The tests use a stand-in agent, so they need no accounts and cost nothing.

## Branches

`main` is always releasable. Nobody pushes to it directly.

1. Branch from `main`, using one of these prefixes: `feat/`, `fix/`, `docs/`, `chore/`. Example: `fix/windows-cancel`.
2. Open a pull request into `main`. Keep it to one topic.
3. The tests must pass on Windows, macOS and Linux.
4. Pull requests are squash-merged. The title becomes the commit message, so write it as `fix: stop child processes on Windows`.

## Guidelines

- Add a test for each behaviour change.
- No runtime dependencies. This keeps installation simple and the code easy to audit.
- Add user-visible changes to `CHANGELOG.md` under *Unreleased*.
- AI-assisted contributions are welcome. You must understand and have tested what you submit.

## Releases (maintainers)

1. In a pull request, update the version in `pyproject.toml` and `src/agentvolley/__init__.py`, and date the changelog entry.
2. After merging, tag `main`: `git tag v0.1.0 && git push origin v0.1.0`.
3. The release workflow tests, builds and publishes to PyPI. This needs a PyPI trusted publisher for the `pypi` environment, set up once.

Versions follow [Semantic Versioning](https://semver.org). Before 1.0, a minor version may break things.
