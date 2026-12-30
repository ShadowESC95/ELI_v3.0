"""A real small model on the processor and on the card, each way in a process of its own."""
import subprocess
import sys

CHILD = r'''
import sys, time, llama_cpp
name, model = sys.argv[1], sys.argv[2]
kw = {"processor": dict(n_gpu_layers=0, op_offload=False, offload_kqv=False), "card": dict(n_gpu_layers=-1),
      "card, flash attention": dict(n_gpu_layers=-1, flash_attn=True)}[name]
llm = llama_cpp.Llama(model, n_ctx=1024, verbose=True, **kw)
text = "The capital of France is Paris. The capital of Italy is Rome. The capital of Spain is"
llm(text, max_tokens=1)
t = time.perf_counter(); llm.reset(); r = llm(text * 12, max_tokens=1); read = r["usage"]["prompt_tokens"] / (time.perf_counter() - t)
t = time.perf_counter(); r = llm(text, max_tokens=32, temperature=0); took = time.perf_counter() - t
print(f"### {name}: reads {read:.0f} and writes {r['usage']['completion_tokens'] / took:.1f} tokens a second: {r['choices'][0]['text']!r}", flush=True)
'''
for name in ("processor", "card", "card, flash attention"):
    print(f"===== {name}", flush=True)
    try:
        out = subprocess.run([sys.executable, "-c", CHILD, name, sys.argv[1]], capture_output=True, text=True, errors="replace", timeout=420)
        code, said, err = out.returncode, out.stdout, out.stderr
    except subprocess.TimeoutExpired as late:
        code, said, err = "too slow", (late.stdout or b"").decode("utf-8", "replace"), (late.stderr or b"").decode("utf-8", "replace")
    print(said, "\n".join((err or "").splitlines()[-60:]), f"\n===== {name}: ended with {code}", flush=True)
