"""Pull the small, local Ollama models used by the prototype."""

import subprocess

for model in ("qwen2.5:3b-instruct-q2_K", "qwen3-embedding:0.6b"):
    subprocess.run(["ollama", "pull", model], check=True)
