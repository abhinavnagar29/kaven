# travo-lm: a language model engine in plain C++

About 900 lines that take a Qwen3 model file to text: no PyTorch, no ggml, no BLAS. Written to understand what happens, and checked
against llama.cpp on the same file.

```
make
travo-lm MODEL.gguf generate "The capital of France is" -n 40
travo-lm MODEL.gguf bench
```

It reads GGUF files of the Qwen3 family with Q4_K, Q6_K and F32 weights (for example `qwen3:4b` from Ollama).

## What is in it

| File | |
| --- | --- |
| `tokenizer.cpp` | Byte-level BPE with the original splitting rules, Unicode included |
| `kernels.cpp` | Dot products of 4- and 6-bit weights with 8-bit vectors, in AVX2, each with a plain version to test it |
| `model.cpp` | GGUF reader, RoPE, grouped-query attention, SwiGLU, KV cache in half precision, a thread pool |

## Compared with llama.cpp (`compare.py`, `precision.py`)

Qwen3 4B, Q4_K_M, 6 threads on a Ryzen 5 4600H, both on the processor only.

| | travo-lm | llama.cpp |
| --- | --- | --- |
| Token splitting, 120 texts, 89,682 tokens | identical | reference |
| Likeliest next token, 11 prompts | agrees on all | reference |
| Average distance from the exact score | 0.136 | 0.151 |
| Writing | 13.7 tokens/s | 12.6 tokens/s |
| Reading a prompt | 22 tokens/s | 50 tokens/s |

Speeds were measured while other work was running on the machine, so take them as close, not as a ranking.

Both engines round vectors to 8 bits and so differ slightly from each other. To see whether that is rounding or a mistake, `TRAVO_LM_EXACT=1`
computes the same model without rounding: both are equally far from it.

## Where the time goes

91% of writing is matrix products, 6% attention. One token reads all 2.3 GB of weights once, so memory speed is the limit, not
arithmetic: that is why more threads than cores do not help. Prompts are different, because many vectors share each row. llama.cpp
interleaves eight rows to use that; this engine does not yet, hence 22 against 50.
