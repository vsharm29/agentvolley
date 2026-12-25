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
3. The tests must pass. Pull requests are tested on Linux, and releases on Linux and Windows.
4. Pull requests are squash-merged. The title becomes the commit message, so write it as `fix: stop child processes on Windows`.

## Guidelines

- Add a test for each behaviour change.
- No runtime dependencies. This keeps installation simple and the code easy to audit.
- Add user-visible changes to `CHANGELOG.md` under *Unreleased*.
- AI-assisted contributions are welcome. You must understand and have tested what you submit.

## Releases (maintainers)

| Change | Next version after 0.1.0 |
|---|---|
| A fix or a small change | `0.1.1` |
| A new feature, or something that works differently | `0.2.0` |
| A test version, only installed by people who ask for it | `0.2.0a1`, then `0.2.0a2` |

1. Change the version in `src/agentvolley/__init__.py`. It is the only place.
2. In `CHANGELOG.md`, move the entries from *Unreleased* to the new version, with the date.
3. After merging, tag `main`: `git tag v0.1.1 && git push origin v0.1.1`.

The release workflow then tests, builds and publishes to PyPI. A version can never be used twice, even after deleting it. Changes to documentation alone do not need a release.
