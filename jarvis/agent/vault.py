"""Vault indexer — recursive md/txt/pdf graph with [[wikilink]] edges."""

from __future__ import annotations

import os
import re
import sys
from collections import defaultdict
from dataclasses import dataclass, field
from pathlib import Path

from agent.data import vault_roots

SKIP_DIR_NAMES = frozenset({"node_modules", ".git"})
INDEX_EXTENSIONS = frozenset({".md", ".txt", ".pdf"})
MAX_FILE_BYTES = 2 * 1024 * 1024  # 2 MB

# [[Note]], [[Note|alias]], [[Note#heading]], [[Note#heading|alias]]
WIKILINK_RE = re.compile(
    r"\[\[([^\]|#]+)(?:#[^\]|]+)?(?:\|[^\]]+)?\]\]"
)


@dataclass
class VaultNode:
    """One indexed vault file."""

    path: Path
    title: str
    file_type: str  # md | txt | pdf
    size_bytes: int
    links_out: set[str] = field(default_factory=set)


@dataclass
class VaultIndex:
    """Indexed vault graph."""

    nodes: dict[str, VaultNode] = field(default_factory=dict)
    # title (normalized) -> node keys that resolve to that title
    by_title: dict[str, list[str]] = field(default_factory=lambda: defaultdict(list))
    edges: list[tuple[str, str]] = field(default_factory=list)

    def counts_by_type(self) -> dict[str, int]:
        counts: dict[str, int] = defaultdict(int)
        for node in self.nodes.values():
            counts[node.file_type] += 1
        return dict(sorted(counts.items()))

    def degree(self, key: str) -> int:
        """Undirected neighbor count for hub ranking."""
        neighbors: set[str] = set()
        for src, dst in self.edges:
            if src == key:
                neighbors.add(dst)
            elif dst == key:
                neighbors.add(src)
        return len(neighbors)

    def top_hubs(self, limit: int = 10) -> list[tuple[str, int, str]]:
        """Return (title, degree, key) for the highest-degree nodes."""
        ranked = sorted(
            (
                (node.title, self.degree(key), key)
                for key, node in self.nodes.items()
            ),
            key=lambda item: (-item[1], item[0].lower()),
        )
        return ranked[:limit]


def _normalize_title(title: str) -> str:
    return " ".join(title.strip().lower().split())


def _title_from_path(path: Path) -> str:
    return path.stem.replace("_", " ").replace("-", " ").strip()


def _should_skip_dir(name: str) -> bool:
    return name in SKIP_DIR_NAMES


def _iter_vault_files(roots: list[Path]) -> list[Path]:
    found: list[Path] = []
    for root in roots:
        if not root.is_dir():
            continue
        for dirpath, dirnames, filenames in os_walk_filtered(root):
            for name in filenames:
                path = Path(dirpath) / name
                if path.suffix.lower() not in INDEX_EXTENSIONS:
                    continue
                try:
                    size = path.stat().st_size
                except OSError:
                    continue
                if size > MAX_FILE_BYTES:
                    continue
                found.append(path)
    return found


def os_walk_filtered(root: Path):
    """os.walk that prunes node_modules and .git in-place."""
    for dirpath, dirnames, filenames in os.walk(root):
        dirnames[:] = [d for d in dirnames if not _should_skip_dir(d)]
        yield dirpath, dirnames, filenames


def _extract_wikilinks(text: str) -> set[str]:
    titles: set[str] = set()
    for match in WIKILINK_RE.finditer(text):
        raw = match.group(1).strip()
        if raw:
            titles.add(raw)
    return titles


def _read_text_file(path: Path) -> str:
    try:
        return path.read_text(encoding="utf-8", errors="replace")
    except OSError:
        return ""


def _node_key(path: Path) -> str:
    return str(path.resolve())


def index_vault(roots: list[Path] | None = None) -> VaultIndex:
    """Index vault roots into a wikilink graph."""
    if roots is None:
        roots = vault_roots()

    index = VaultIndex()
    files = _iter_vault_files(roots)

    # First pass: create nodes
    for path in files:
        key = _node_key(path)
        ext = path.suffix.lower().lstrip(".")
        size = path.stat().st_size
        title = _title_from_path(path)
        links: set[str] = set()
        if ext in {"md", "txt"}:
            text = _read_text_file(path)
            links = _extract_wikilinks(text)
        node = VaultNode(
            path=path,
            title=title,
            file_type=ext,
            size_bytes=size,
            links_out=links,
        )
        index.nodes[key] = node
        index.by_title[_normalize_title(title)].append(key)

    # Second pass: resolve wikilinks to edges
    for src_key, node in index.nodes.items():
        for link_title in node.links_out:
            targets = index.by_title.get(_normalize_title(link_title), [])
            for dst_key in targets:
                if dst_key == src_key:
                    continue
                index.edges.append((src_key, dst_key))

    return index


def index_to_graph(index: VaultIndex) -> dict:
    """Serialize a vault index for the graph UI JSON API."""
    nodes = []
    for key, node in index.nodes.items():
        degree = index.degree(key)
        nodes.append(
            {
                "id": key,
                "title": node.title,
                "type": node.file_type,
                "degree": degree,
                "path": str(node.path),
                "size_bytes": node.size_bytes,
            }
        )
    # Stable order helps deterministic layouts across reloads
    nodes.sort(key=lambda n: (-n["degree"], n["title"].lower(), n["id"]))

    seen_edges: set[tuple[str, str]] = set()
    edges = []
    for src, dst in index.edges:
        a, b = (src, dst) if src <= dst else (dst, src)
        pair = (a, b)
        if pair in seen_edges:
            continue
        seen_edges.add(pair)
        edges.append({"source": src, "target": dst})

    hubs = [
        {"id": key, "title": title, "degree": degree}
        for title, degree, key in index.top_hubs(10)
    ]
    return {
        "nodes": nodes,
        "edges": edges,
        "counts": index.counts_by_type(),
        "hubs": hubs,
        "total": len(nodes),
    }


def format_report(index: VaultIndex) -> str:
    """Human-readable counts-by-type and top-10 hubs."""
    lines: list[str] = []
    lines.append("GILVOR vault index")
    lines.append("=" * 40)

    counts = index.counts_by_type()
    total = sum(counts.values())
    lines.append(f"Total files: {total}")
    lines.append("Counts by type:")
    if counts:
        for file_type, count in counts.items():
            lines.append(f"  {file_type}: {count}")
    else:
        lines.append("  (none)")

    lines.append("")
    lines.append("Top 10 hubs (by undirected degree):")
    hubs = index.top_hubs(10)
    if not hubs:
        lines.append("  (none)")
    else:
        for rank, (title, degree, _key) in enumerate(hubs, start=1):
            lines.append(f"  {rank:2d}. {title}  (degree={degree})")

    return "\n".join(lines)


def main(argv: list[str] | None = None) -> int:
    """CLI: index vault roots and print counts + top hubs."""
    _ = argv  # reserved for future flags
    roots = vault_roots()
    if not roots:
        print(
            "No vault roots found. Run the demo fixture generator or set "
            "GILVOR_VAULT_* env vars (with JARVIS_DEMO=0).",
            file=sys.stderr,
        )
        return 1

    index = index_vault(roots)
    print(format_report(index))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
