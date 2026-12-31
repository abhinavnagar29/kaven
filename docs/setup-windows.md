# Setting up TRAVO on Windows 11

Target machine: a laptop with 16 GB RAM, GTX 1650 (4 GB VRAM), Windows 11.
Project folder: `C:\TRAVO`. Data folder: `C:\TRAVO-data` (outside the repo).

## 1. Encrypt the drives first

TRAVO will hold personal data, so the disks must be encrypted before real data goes in.

- Open **Settings > Privacy & security > Device encryption** (Windows 11 Home) or **BitLocker** (Pro/Education).
- Encrypt **both C: and D:**. TRAVO's data folder is on D:, and Docker Desktop stores the database disk under
  `%LOCALAPPDATA%\Docker` on C:.
- If neither option appears, your edition or hardware does not support it. Tell me and we will choose another route
  (for example, moving TRAVO's data into an encrypted container file).
- Save the recovery key somewhere safe and offline.

## 2. Install the tools

**What this laptop uses (ADR 010):** portable PostgreSQL 18.7 in `TRAVO-data\postgresql` (no Docker, no admin) and the
llama.cpp **Vulkan** build in `TRAVO-data\llama.cpp`. Only Git and uv are needed from the list below. The Docker and
CUDA instructions stay here for a future machine or after a driver update.

To set up the portable database on a new machine: download `postgresql-18.x-1-windows-x64-binaries.zip` from
get.enterprisedb.com, extract its `pgsql` folder as `TRAVO-data\postgresql`, then run `ops\scripts\start-db.ps1`.
The first run creates the cluster with the password from `.env`.

Run in PowerShell:

```powershell
winget install --id Git.Git -e
winget install --id astral-sh.uv -e
winget install --id Docker.DockerDesktop -e
```

- Docker Desktop asks to enable WSL2; accept and restart. In Docker Desktop settings, turn off
  "Send usage statistics".
- Update the NVIDIA driver (GeForce Experience or nvidia.com). Check with `nvidia-smi`.
- uv installs the right Python version for the project automatically.

## 3. Put the code in place

The code is already in `C:\TRAVO`. Then:

```powershell
cd "C:\TRAVO"
git init
git add .
git commit -m "TRAVO foundation"
START-HERE.cmd
```

Or double-click `START-HERE.cmd` in Explorer. It runs setup and then the tests (35 should pass).

If you push to GitHub, make the repository **private**. `.env`, models and data are git-ignored.

## 4. Install llama.cpp (the model runtime)

1. Open the official releases page: https://github.com/ggml-org/llama.cpp/releases
2. From one release, download the **Windows x64 CUDA 12** build zip and the matching **cudart** zip.
3. Extract both into `C:\TRAVO-data\llama.cpp\` so `llama-server.exe` sits there.
4. Note the release number in `docs/progress.md` so builds are reproducible.
5. Optional but recommended (as Administrator): `ops\scripts\block-outbound.ps1` blocks llama-server from the internet.

The GTX 1650 is supported by CUDA 12 builds, but they need NVIDIA driver 551 or newer (this laptop has 472.19).
With the older driver use the **Vulkan** build (`llama-bXXXX-bin-win-vulkan-x64.zip`); `start-model.ps1` already
sets the variables that stop Vulkan hanging on the AMD + NVIDIA graphics switching.

## 5. Download the models

On the publisher's Hugging Face page, find the Q4_K_M GGUF file for Qwen3.5 4B (and 2B). Each file page shows its
SHA-256. Then:

```powershell
ops\scripts\get-model.ps1 -Url "<file download URL>" -Sha256 "<sha256 from the page>" -FileName qwen3.5-4b-q4_k_m.gguf
```

Use only the official publisher repository. Record the hash in `brain\models.yaml`.

## 6. Run it

Three terminals:

```powershell
ops\scripts\start-db.ps1
ops\scripts\start-model.ps1 -Model qwen3.5-4b-q4_k_m.gguf -GpuLayers 99 -Context 8192
ops\scripts\start-api.ps1
```

Open http://127.0.0.1:8000 for the Control Centre (API docs at /docs). All three dots at the top should be green.

To try the UI before the model is ready, run `ops\scripts\start-stub.ps1` in place of start-model. It is a
rule-based stand-in, not a model.

Or just double-click `RUN-TRAVO.cmd`, which does all three. The 4B model fits fully on the GTX 1650 (`-GpuLayers 99`, about 3.7 GB VRAM at 8K context). If llama-server reports out of memory, lower `-GpuLayers`.

## 7. Measure (Milestone 1, step 2)

```powershell
uv run python ops\scripts\bench_model.py --runs 3
```

Record tokens per second for each model and GPU-layer setting in `docs/progress.md`. Then check quality:

```powershell
uv run python evals\run.py --examples --label "4B ngl24"
```

Repeat with the 2B model and keep the better one (ADR 002).

## Backups

`ops\scripts\backup-db.ps1` writes a database dump to `TRAVO-data\backups`. Keep that on an encrypted drive.
Copy it to an external drive you own regularly.
