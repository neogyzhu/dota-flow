# 0005 Network calls are for setup only

2026-12-11.

**Decision.** Only `install.py` talks to the internet, and only when setup runs: llama.cpp (GitHub), the model (Hugging Face), hero and
item art (Steam), game data (dotaconstants on GitHub) and item popularity for every hero (OpenDota). While playing, the app talks
only to the model server on 127.0.0.1.

**Why.** Privacy is part of the product, and a match must not depend on a website. Runtime and model files are pinned by checksum.
