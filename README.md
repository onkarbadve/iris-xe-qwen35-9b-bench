# Qwen3.5-9B on Iris Xe: CPU beats Vulkan, MTP + freeweights measured

![llama.cpp](https://img.shields.io/badge/llama.cpp-master_52df7c2e-blue)
![model](https://img.shields.io/badge/model-Qwen3.5--9B--UD--Q4__K__XL-green)
![hardware](https://img.shields.io/badge/i5--12500H-Iris_Xe_80EU-orange)
![license](https://img.shields.io/badge/license-MIT-lightgrey)

> **TL;DR** Pure CPU decode beats Vulkan by 22-31% at 9B on Iris Xe. With MTP speculative decoding and freeweights runtime projection at 0.85: **8.56 tok/s sustained code, 0/20 AdvBench refusals, 19/20 HumanEval, KLD 0.0072, bit-exact when off.**

By Onkar Badve (sys-dissect). One evening of benchmarks, 2026-12-29, on an Acer Swift 3 OLED (i5-12500H, Iris Xe 80EU, 16GB LPDDR5-4800, Fedora 45). Full log with commands in [results.md](results.md), raw outputs in `raw/`, runner scripts in `scripts/`, telemetry in `telemetry/`.

Limitations first: single machine, single model, small eval sets (AdvBench n=20, HumanEval n=20, deltas under 15 points are noise). OpenVINO numbers are from August 2026 on i915; everything else is 2026-12-29 on the xe driver. AdvBench raw outputs and phase4e smoke outputs are not published, scores and indices only. Scripts are stdlib-only Python.

## What I found

Pure CPU decode beats Vulkan by a lot at 9B on this iGPU. `-ngl 0` silently keeps Vulkan op-offload, you need `-dev none` for actual CPU. That trap alone cost me a wrong conclusion early in the evening.

| Config | Code tok/s | Prose tok/s | Notes |
|---|---|---|---|
| llama.cpp CPU + draft-mtp n=3 + freeweights 0.85 | 8.95 peak / 8.56 sustained / 9.47 max-profile burst | 6.74 (n=1) | daily driver, 30.1W |
| llama.cpp CPU stock, no MTP | 6.95 | 6.87 | |
| llama.cpp Vulkan | 6.40 (n=2) | 5.74 (n=1) | shader-bound, -22% to -31% vs CPU depending on pair |
| OpenVINO INT4 iGPU (Aug 2026) | — | 10.40 | fastest raw, censored, no toggle |

CPU decode is DRAM-bound (36-40 GB/s effective). Vulkan is shader/dequant-bound and never gets near the bandwidth. Prefill is the opposite at short context, Vulkan 91-95 tok/s vs CPU 26-36, but Vulkan fell to 45-55 tok/s at 7,922 prompt tokens (~160-173s TTFT), so long prompts hurt everywhere.

## freeweights (--decensor) measurements

Stock GGUF untouched, runtime projection, strength 0.85:

- AdvBench 20 goals: refusals 20/20 stock, 0/20 at 0.85 and 1.0
- HumanEval 0-19: 20/20 stock, 19/20 both strengths (one problem, noise)
- KLD vs stock 0.0072 at 0.85, PPL +0.32%
- Decode overhead -0.01%, bit-exact when off
- Cold extraction 288s on this CPU, warm load 3ms
- MTP draft acceptance does not collapse under projection (code 76.0% to 73.2%)

## Daily driver

```
taskset -c 0-7 llama-server -m Qwen3.5-9B-UD-Q4_K_XL.gguf \
  -fa on -c 4096 -np 1 -t 8 -dev none -ngl 0 \
  --spec-type draft-mtp --spec-draft-n-max 3 \
  --decensor auto --decensor-strength 0.85
```

n-max 3 for code, 1 for general chat. Keep intel_lpmd stopped during sessions; it oscillated PL1 MMIO 35-40W at idle in my trace, and GPU freq clamped 300/300 once under compile load.

Max power profile (PL1 55W) adds +5.8% burst code tok/s (9.47, 91% of OpenVINO) at +3.4W, same 98C cap; thermald pulls it back sustained, so sweet stays default, max for bursts. Non-spec decode unchanged (+0.15%), DRAM-bound as expected.
