#!/usr/bin/env python3
import hashlib, json, os, re, subprocess, sys, time, urllib.request

SRV = os.path.expanduser("~/LocalAI/llama.cpp-bench/build/bin/llama-server")
MTP = "~/models/Qwen3.5-9B-UD-Q4_K_XL.gguf"
DRAFT_08 = "~/models/Qwen3.5-0.8B-Q4_K_M.gguf"
PORT = 18090
OUT_JSONL = os.path.expanduser(f"~/LocalAI/bench-2026-12-29/{sys.argv[1]}")

CODE_PROMPT = (
    "<|im_start|>user\n"
    "Refactor the following Python HTTP client class to add exponential backoff with jitter, "
    "typed exceptions, request timeout handling, context manager support, and pytest unit tests:\n\n"
    "```python\n"
    "import json\n"
    "import urllib.request\n"
    "import urllib.error\n\n"
    "class SimpleApiClient:\n"
    "    def __init__(self, base_url, api_key=None):\n"
    "        self.base_url = base_url.rstrip('/')\n"
    "        self.api_key = api_key\n\n"
    "    def get_json(self, path):\n"
    "        url = f\"{self.base_url}/{path.lstrip('/')}\"\n"
    "        req = urllib.request.Request(url)\n"
    "        if self.api_key:\n"
    "            req.add_header('Authorization', f'Bearer {self.api_key}')\n"
    "        with urllib.request.urlopen(req) as resp:\n"
    "            return json.loads(resp.read().decode('utf-8'))\n"
    "```\n"
    "Write the complete refactored implementation with docstrings and clean error handling."
    "<|im_end|>\n<|im_start|>assistant\n<think>\n\n</think>\n\n"
)

PROSE_PROMPT = (
    "<|im_start|>user\n"
    "Write a thorough technical essay explaining why memory bandwidth, cache hierarchy, "
    "DRAM page-row locality, and thermal power envelopes govern autoregressive token generation "
    "latency for nine-billion-parameter language models running on unified-memory laptops "
    "with integrated graphics. Contrast prompt prefill arithmetic intensity against single-token "
    "decode arithmetic intensity, and explain how speculative decoding shifts that balance."
    "<|im_end|>\n<|im_start|>assistant\n<think>\n\n</think>\n\n"
)

PROMPTS = [("code", CODE_PROMPT), ("prose", PROSE_PROMPT)]

def run_config(tag, cmd_prefix, args):
    log_path = f"/tmp/p3-{tag}.log"
    cmd = cmd_prefix + [SRV, "-m", MTP, "-fa", "on", "-c", "4096", "-np", "1",
                        "--host", "127.0.0.1", "--port", str(PORT)] + args
    cmd_str = " ".join(cmd)
    print(f"\n=== [{tag}] {time.strftime('%H:%M:%S')} ===")
    print(f"CMD: {cmd_str}")
    with open(log_path, "w") as lf:
        proc = subprocess.Popen(cmd, stdout=lf, stderr=subprocess.STDOUT)
        try:
            ready = False
            for _ in range(120):
                try:
                    with urllib.request.urlopen(f"http://127.0.0.1:{PORT}/health", timeout=2) as r:
                        if r.status == 200:
                            ready = True
                            break
                except Exception:
                    pass
                if proc.poll() is not None:
                    break
                time.sleep(0.5)
            if not ready:
                tail = open(log_path).read()[-1500:]
                print(f"SERVER FAILED TO START ({tag}):\n{tail}")
                rec = {"tag": tag, "cmd": cmd_str, "error": "server_failed", "log_tail": tail[-600:]}
                with open(OUT_JSONL, "a") as out:
                    out.write(json.dumps(rec) + "\n")
                return
            for ptype, ptext in PROMPTS:
                body = json.dumps({
                    "prompt": ptext,
                    "n_predict": 256,
                    "temperature": 0.0,
                    "seed": 42,
                    "cache_prompt": False,
                }).encode()
                req = urllib.request.Request(
                    f"http://127.0.0.1:{PORT}/completion",
                    data=body,
                    headers={"Content-Type": "application/json"},
                )
                t0 = time.perf_counter()
                with urllib.request.urlopen(req, timeout=600) as r:
                    data = json.load(r)
                wall = time.perf_counter() - t0
                t = data.get("timings", {})
                content = data.get("content", "")
                rec = {
                    "tag": tag,
                    "prompt_type": ptype,
                    "cmd": cmd_str,
                    "wall_s": round(wall, 3),
                    "out_sha": hashlib.sha256(content.encode()).hexdigest()[:12],
                    "stop_type": data.get("stop_type"),
                    "timings": t,
                }
                draft_n = t.get("draft_n", 0) or 0
                draft_acc = t.get("draft_n_accepted", 0) or 0
                acc_pct = (100.0 * draft_acc / draft_n) if draft_n else None
                print(
                    f"  {ptype:5s}: pp={t.get('prompt_n')} ({t.get('prompt_per_second',0):.2f} t/s) | "
                    f"tg={t.get('predicted_n')} ({t.get('predicted_per_second',0):.3f} t/s) | "
                    f"draft={draft_acc}/{draft_n} ({f'{acc_pct:.1f}%' if acc_pct is not None else 'n/a'}) | "
                    f"sha={rec['out_sha']} wall={wall:.1f}s"
                )
                with open(OUT_JSONL, "a") as out:
                    out.write(json.dumps(rec) + "\n")
        finally:
            proc.terminate()
            try:
                proc.wait(timeout=10)
            except subprocess.TimeoutExpired:
                proc.kill()
                proc.wait()
            time.sleep(2)
    # Grab speculative/checkpoint log highlights
    log_txt = open(log_path).read()
    hits = [l.strip() for l in log_txt.splitlines() if re.search(r'checkpoint|speculat|mtp|draft|offload|VRAM|buffer', l, re.I)]
    if hits:
        print("  LOG NOTES:")
        for h in hits[:12]:
            print(f"    {h}")

group = sys.argv[2]
CPU_PFX = ["taskset", "-c", "0-7"]
CPU_ARGS = ["-t", "8", "-dev", "none", "-ngl", "0"]
VK_ARGS = ["-ngl", "99"]
HYB_ARGS = ["-t", "8", "-ngl", "0"]  # devices=auto (op-offload on)

if group == "cpu_ab":
    run_config("cpu-base-r1",      CPU_PFX, CPU_ARGS + ["--spec-type", "none"])
    run_config("cpu-ngram-cache",  CPU_PFX, CPU_ARGS + ["--spec-type", "ngram-cache"])
    run_config("cpu-mtp-n1",       CPU_PFX, CPU_ARGS + ["--spec-type", "draft-mtp", "--spec-draft-n-max", "1"])
    run_config("cpu-mtp-n2",       CPU_PFX, CPU_ARGS + ["--spec-type", "draft-mtp", "--spec-draft-n-max", "2"])
    run_config("cpu-mtp-n3",       CPU_PFX, CPU_ARGS + ["--spec-type", "draft-mtp", "--spec-draft-n-max", "3"])
    run_config("cpu-base-r2",      CPU_PFX, CPU_ARGS + ["--spec-type", "none"])
elif group == "vk_hyb_draft":
    run_config("vk-base",          [],      VK_ARGS + ["--spec-type", "none"])
    run_config("vk-mtp-n1",        [],      VK_ARGS + ["--spec-type", "draft-mtp", "--spec-draft-n-max", "1"])
    run_config("vk-mtp-n2",        [],      VK_ARGS + ["--spec-type", "draft-mtp", "--spec-draft-n-max", "2"])
    run_config("hyb-base",         CPU_PFX, HYB_ARGS + ["--spec-type", "none"])
    run_config("hyb-mtp-n2",       CPU_PFX, HYB_ARGS + ["--spec-type", "draft-mtp", "--spec-draft-n-max", "2"])
    run_config("cpu-draft08-n3",   CPU_PFX, CPU_ARGS + ["--spec-type", "draft-simple", "-md", DRAFT_08, "-devd", "none", "-ngld", "0", "-td", "8", "--spec-draft-n-max", "3"])
