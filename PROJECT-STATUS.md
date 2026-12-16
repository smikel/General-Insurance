# General Insurance status

**Working ref:** `main`, integrated from the verified [Python workbench baseline](https://github.com/smikel/General-Insurance/tree/68e5d15b9d1e40d817e80be38cdf6bb4f04124b6). This is a local Python research workbench, not a deployed or production actuarial system.

## Run and test

Use Python 3.12 from the repository root. See the [workbench guide](docs/tools/README.md) for Windows setup, pinned dependencies, required data and outputs. This smoke run needs no third-party dependencies. Use a fresh output directory each time.

```sh
python3.12 -m general_insurance --help
mkdir -p runs
python3.12 -m general_insurance commercial --example --out runs/commercial-example
python3.12 -m unittest discover -s tests
```

**Verified on Linux:** the CLI listed its workflows; the synthetic commercial example generated the documented audit pack; the standard test suite ran 188 tests (151 passed, 37 skipped). Install the [pinned base dependencies](requirements.txt) before running the suite; some optional-model, pinned-data and live-source checks remain unverified. Windows execution and real-data replay were not repeated. No official Kaggle score, production validation, or live deployment was verified.

**History:** Earlier commercial, reserving, retail and statistics variants are retained in history and in the [branch archive index](BRANCH-ARCHIVE.md). The working tree uses the newer Python workbench implementations. Keep raw data, credentials and generated outputs outside Git.
