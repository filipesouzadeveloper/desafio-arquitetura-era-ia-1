"""Métrica de acoplamento (Main Sequence) de um pacote Python.

Uso:
    python metrics/coupling.py <caminho/para/app/helpdesk> <nome>

Grava metrics/results/<nome>.csv (component,ca,ce,i,a,d) e metrics/results/<nome>.png.

Régua (requisito 3 do desafio):
- componente: cada módulo .py do pacote, inclusive em subpastas, exceto __init__.py,
  identificado pelo caminho com pontos relativo ao pacote (ex.: adapters.gateway);
- dependência: um import, relativo ou absoluto, que resolve para outro componente;
  bibliotecas externas e da biblioteca padrão não contam;
- Ca: quantos componentes importam este; Ce: quantos este importa;
- I = Ce / (Ce + Ca), ou 0 quando os dois são zero;
- A = classes abstratas (herdam de typing.Protocol ou abc.ABC) / total de classes, ou 0 sem classes;
- D = |A + I - 1|; valores arredondados para 2 casas.
"""
import ast
import csv
import sys
from pathlib import Path

ABSTRACT_BASES = {"Protocol", "typing.Protocol", "typing_extensions.Protocol", "ABC", "abc.ABC"}
RESULTS = Path(__file__).parent / "results"


def discover(root: Path) -> dict[str, Path]:
    """Mapeia nome do componente (com pontos) -> arquivo."""
    components = {}
    for file in sorted(root.rglob("*.py")):
        if file.name == "__init__.py":
            continue
        rel = file.relative_to(root).with_suffix("")
        components[".".join(rel.parts)] = file
    return components


def package_of(name: str, file: Path, root: Path) -> list[str]:
    """Partes do pacote que contém o módulo, relativas à raiz (vazio = raiz)."""
    return list(file.relative_to(root).parent.parts)


def resolve(target: str, names: list[str], components: dict[str, Path]) -> set[str]:
    """Resolve `from <target> import <names>` (target relativo à raiz) para componentes."""
    found = set()
    if target in components:
        found.add(target)
    for n in names:
        candidate = f"{target}.{n}" if target else n
        if candidate in components:
            found.add(candidate)
    return found


def strip_root(dotted: str, root_name: str) -> str | None:
    """'helpdesk.adapters.gateway' -> 'adapters.gateway'; None se não for do pacote."""
    if dotted == root_name:
        return ""
    if dotted.startswith(root_name + "."):
        return dotted[len(root_name) + 1:]
    return None


def dependencies(name: str, file: Path, root: Path, components: dict[str, Path]) -> set[str]:
    tree = ast.parse(file.read_text(encoding="utf-8"), filename=str(file))
    root_name = root.name
    deps: set[str] = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            for alias in node.names:
                rel = strip_root(alias.name, root_name)
                if rel is None:
                    continue
                # import helpdesk.a.b -> o componente mais longo que casar
                parts = rel.split(".") if rel else []
                for size in range(len(parts), 0, -1):
                    candidate = ".".join(parts[:size])
                    if candidate in components:
                        deps.add(candidate)
                        break
        elif isinstance(node, ast.ImportFrom):
            names = [a.name for a in node.names]
            if node.level == 0:
                target = strip_root(node.module or "", root_name)
                if target is None:
                    continue
            else:
                package = package_of(name, file, root)
                up = node.level - 1
                if up > len(package):
                    continue
                base = package[:len(package) - up] if up else package
                target = ".".join(base + (node.module.split(".") if node.module else []))
            deps |= resolve(target, names, components)
    deps.discard(name)
    return deps


def base_name(node: ast.expr) -> str:
    if isinstance(node, ast.Subscript):  # Protocol[T]
        node = node.value
    if isinstance(node, ast.Name):
        return node.id
    if isinstance(node, ast.Attribute):
        return f"{base_name(node.value)}.{node.attr}"
    return ""


def abstractness(file: Path) -> float:
    tree = ast.parse(file.read_text(encoding="utf-8"), filename=str(file))
    classes = [n for n in ast.walk(tree) if isinstance(n, ast.ClassDef)]
    if not classes:
        return 0.0
    abstract = [c for c in classes if any(base_name(b) in ABSTRACT_BASES for b in c.bases)]
    return len(abstract) / len(classes)


def measure(root: Path) -> list[dict]:
    components = discover(root)
    efferent = {n: dependencies(n, f, root, components) for n, f in components.items()}
    rows = []
    for n, f in components.items():
        ce = len(efferent[n])
        ca = sum(1 for other, deps in efferent.items() if other != n and n in deps)
        i = ce / (ce + ca) if ce + ca else 0.0
        a = abstractness(f)
        rows.append({"component": n, "ca": ca, "ce": ce, "i": round(i, 2), "a": round(a, 2),
                     "d": round(abs(a + i - 1), 2)})
    return rows


def write_csv(rows: list[dict], path: Path) -> None:
    with path.open("w", newline="", encoding="utf-8") as f:
        writer = csv.writer(f, lineterminator="\n")
        writer.writerow(["component", "ca", "ce", "i", "a", "d"])
        for r in rows:
            writer.writerow([r["component"], r["ca"], r["ce"], f"{r['i']:.2f}", f"{r['a']:.2f}", f"{r['d']:.2f}"])


def plot(rows: list[dict], title: str, path: Path) -> None:
    import matplotlib
    matplotlib.use("Agg")
    import matplotlib.pyplot as plt

    fig, ax = plt.subplots(figsize=(8, 8))
    ax.fill([0, 0.5, 0], [0, 0, 0.5], color="#d9534f", alpha=0.12)
    ax.fill([1, 0.5, 1], [1, 1, 0.5], color="#f0ad4e", alpha=0.12)
    ax.text(0.04, 0.30, "zona de dor", color="#a94442", fontsize=10)
    ax.text(0.72, 0.80, "zona de inutilidade", color="#8a6d3b", fontsize=10)
    ax.plot([0, 1], [1, 0], "--", color="#555", label="Main Sequence (A + I = 1)")

    groups: dict[tuple, list[str]] = {}
    for r in rows:
        groups.setdefault((r["i"], r["a"]), []).append(r["component"])
    previous = None
    below = False
    for (i, a), names in sorted(groups.items()):
        in_pain = a < 0.5 and i < 0.5 and abs(a + i - 1) >= 0.5
        ax.scatter([i], [a], s=70, color="#d9534f" if in_pain else "#337ab7", zorder=3)
        # pontos vizinhos alternam o rótulo entre acima e abaixo para não sobrepor
        below = (not below) if previous and abs(previous[0] - i) < 0.12 and abs(previous[1] - a) < 0.12 else False
        ax.annotate("\n".join(sorted(names)), (i, a), textcoords="offset points",
                    xytext=(6, -8 if below else 6), va="top" if below else "bottom", fontsize=8)
        previous = (i, a)

    ax.set_xlim(-0.05, 1.15)
    ax.set_ylim(-0.05, 1.05)
    ax.set_xlabel("Instabilidade (I)")
    ax.set_ylabel("Abstração (A)")
    ax.set_title(f"A × I — {title}")
    ax.grid(alpha=0.3)
    ax.legend(loc="upper right", bbox_to_anchor=(1, 0.9))
    fig.tight_layout()
    fig.savefig(path, dpi=120)
    plt.close(fig)


def main() -> None:
    if len(sys.argv) != 3:
        sys.exit("uso: python metrics/coupling.py <caminho/para/app/helpdesk> <nome>")
    root = Path(sys.argv[1]).resolve()
    name = sys.argv[2]
    if not root.is_dir():
        sys.exit(f"diretório não encontrado: {root}")
    RESULTS.mkdir(parents=True, exist_ok=True)
    rows = measure(root)
    write_csv(rows, RESULTS / f"{name}.csv")
    plot(rows, name, RESULTS / f"{name}.png")
    print(f"component,ca,ce,i,a,d  ({root})")
    for r in rows:
        print(f"{r['component']},{r['ca']},{r['ce']},{r['i']:.2f},{r['a']:.2f},{r['d']:.2f}")
    print(f"-> {RESULTS / (name + '.csv')} e {name}.png")


if __name__ == "__main__":
    main()
