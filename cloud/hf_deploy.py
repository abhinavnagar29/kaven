"""Create/refresh the TRAVO Hugging Face Space and deploy it. Secrets come from laptop files, never the CLI.
    python cloud/hf_deploy.py            # full deploy (needs ~/.config/travo/{hf.token,neon.url,groq.key})
    python cloud/hf_deploy.py --no-db    # create+upload+secrets without the DB (to finish later)
"""
import secrets as _s
import sys
from pathlib import Path

from huggingface_hub import HfApi

CFG = Path.home() / ".config" / "travo"


def read(name: str) -> str:
    p = CFG / name
    return p.read_text().strip() if p.is_file() else ""


def main() -> None:
    token = read("hf.token")
    if not token:
        raise SystemExit("no HF token at ~/.config/travo/hf.token")
    api = HfApi(token=token)
    who = api.whoami()["name"]
    repo_id = f"{who}/travo"
    print(f"Space: {repo_id}")
    api.create_repo(repo_id, repo_type="space", space_sdk="docker", private=False, exist_ok=True)

    # non-secret settings
    for k, v in {"TRAVO_MODEL_BACKEND": "groq", "TRAVO_MODEL_NAME": "llama-3.3-70b-versatile",
                 "TRAVO_ALLOW_NON_LOOPBACK": "true", "TRAVO_DATA_DIR": "/tmp/travo"}.items():
        api.add_space_variable(repo_id, k, v)

    # secrets
    groq = read("groq.key")
    if groq:
        api.add_space_secret(repo_id, "TRAVO_GROQ_API_KEY", groq)
    pw_file = CFG / "site.pass"
    if not pw_file.is_file():
        pw_file.write_text(_s.token_urlsafe(10))
    api.add_space_secret(repo_id, "TRAVO_AUTH_PASSWORD", pw_file.read_text().strip())
    if "--no-db" not in sys.argv:
        neon = read("neon.url")
        if not neon.startswith(("postgresql://", "postgres://")):
            raise SystemExit("neon.url is not a postgresql:// URL -- re-save it")
        api.add_space_secret(repo_id, "TRAVO_DATABASE_URL_OVERRIDE", neon)

    here = Path(__file__).parent / "hf"
    api.upload_file(path_or_fileobj=here / "Dockerfile", path_in_repo="Dockerfile", repo_id=repo_id, repo_type="space")
    api.upload_file(path_or_fileobj=here / "README.md", path_in_repo="README.md", repo_id=repo_id, repo_type="space")
    print(f"Deployed. URL: https://{who}-travo.hf.space")
    print(f"Login password is in {pw_file}")


if __name__ == "__main__":
    main()
