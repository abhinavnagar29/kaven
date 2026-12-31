# TRAVO on Linux

Tested on Ubuntu 24.04 with a GTX 1650 (4 GB).

```
sudo apt install postgresql postgresql-16-pgvector build-essential poppler-utils ffmpeg libreoffice
ops/travo setup
ops/travo sandbox          # once; asks for your password in a window
ops/travo start
```

`setup` makes a Python environment, a database of its own on port 5433 and `.env.linux`, all without touching other programs. The system's PostgreSQL is not used, only its programs.

**The model.** If `TRAVO_DATA_DIR/models` has the GGUF file named in `TRAVO_MODEL_FILE` and a `llama-server` is installed (Ollama brings one), that is used. Otherwise TRAVO asks Ollama for `qwen3:4b`.

| | |
| --- | --- |
| `ops/travo status` | What is running, and whether the sandbox isolates |
| `ops/travo sandbox` | Turn on the sandbox. Also on the desktop, on the page, and offered when a job needs it. Without a screen: `sudo sandbox/install-apparmor.sh` |
| `ops/travo chrome` | How to let TRAVO work in your own Chrome; `chrome forget` clears the sites you allowed |
| `ops/travo test` | All tests |
| `ops/travo attack` | Only the attacks on the sandbox |
| `ops/travo phone` | Use it from your phone on the same Wi-Fi or hotspot ([more](phone-and-maps.md)); `phone off` closes it |
| `ops/travo away` | Use it from anywhere, through Tailscale |
| `ops/travo logs` | What the server says |

**Reading photos of documents** needs `sudo apt install tesseract-ocr`. Without it, numbers can be typed in.
