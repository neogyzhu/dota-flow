# 0003 llama.cpp with Qwen3.5 by default, Seppia optional

2026-12-11.

**Decision.** Ship llama.cpp and pick Qwen3.5 2B, 4B or 9B by graphics memory. Talk to it through the OpenAI-style HTTP API, so
Seppia or anything else can be used by changing `brain.url`.

**Why.** Runs on NVIDIA, AMD and Intel, and fits beside Dota on an 8 GB card. Apache 2.0 weights, MIT engine. Seppia is faster on
big cards but is CUDA-only, early beta, and needs the 35B model.
