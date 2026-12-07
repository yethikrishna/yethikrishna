# Mynd Labs — organization profile

This repository holds the page shown at [github.com/Mynd-labs](https://github.com/Mynd-labs).

- `profile/README.md` is the page itself.
- `profile/assets/` holds the images it embeds. They are generated; do not edit them by hand.
- `scripts/build_assets.py` regenerates the images. The copy and layout live in that script.

```bash
pip install fonttools uharfbuzz
python3 scripts/build_assets.py
```

The artwork follows the [Mynd Labs brand spec](https://myndlabs.tech/brand). Text is drawn as vector outlines, so no font files are stored here; the script downloads Satoshi and Geist Mono into a local cache when it runs.
