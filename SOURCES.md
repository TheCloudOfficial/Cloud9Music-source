# Source code of the parts inside Cloud9Music

Some parts of the app are under the GPL, LGPL, AGPL or MPL, which say you can get their source code too. [sources.tsv](sources.tsv) lists each one: the version in the app, its license, where its source is and its SHA-256 checksum.

- **App:** Python packages, and Essentia, which does the audio analysis.
- **Inside Essentia:** the libraries that come with its Mac build. They were built from Homebrew's recipes as they were on July 24, 2025, so the recipe and patches are listed with each library.
- **The ffmpeg program:** built by Martin Riedl. The scripts that build it are listed first.

To download them all into `sources/` and check them:

```bash
./get_sources.sh
```

The same files are attached to each release on this page. Python packages under the MPL (certifi, bidict, tqdm) are shipped unchanged; their source is on [PyPI](https://pypi.org) under the versions in `requirements.txt`.
