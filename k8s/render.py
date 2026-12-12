"""Render Kubernetes manifests with the canonical PostgreSQL initialization SQL."""

from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SQL_FILE = ROOT / "services" / "db" / "init.sql"
BASE_FILE = Path(__file__).with_name("base.yaml")


def render() -> str:
    sql = SQL_FILE.read_text(encoding="utf-8").rstrip("\n")
    base = BASE_FILE.read_text(encoding="utf-8").lstrip("\n")
    namespace, separator, remaining = base.partition("---\n")
    if not separator or "kind: Namespace" not in namespace:
        raise ValueError("base.yaml debe empezar con el Namespace rail-control")
    indented_sql = "\n".join(f"    {line}" if line else "" for line in sql.splitlines())
    config_map = (
        "apiVersion: v1\n"
        "kind: ConfigMap\n"
        "metadata: {name: rail-db-init, namespace: rail-control}\n"
        "data:\n"
        "  init.sql: |\n"
        f"{indented_sql}\n"
    )
    return (
        namespace.rstrip() + "\n---\n" + config_map + "---\n" + remaining.lstrip("\n")
    )


if __name__ == "__main__":
    print(render(), end="")
