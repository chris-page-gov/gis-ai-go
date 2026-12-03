"""Safe Core 0.3 authoring-root and Reader-route bindings."""
from __future__ import annotations

from pathlib import Path

try:
    from . import model
except ImportError:
    import model


ROOT_NAME = "okf-plus-core03"
READER_PREFIX = "records/core03/"
CORE03_SPEC = "https://github.com/open-knowledge-format/open-knowledge-format/blob/527e81aff55992be21507e97004286789126f88c/SPEC.md"


def _ordinary_inside(root: Path, path: Path) -> None:
    root = root.resolve()
    if path.is_symlink() or not path.resolve().is_relative_to(root):
        raise ValueError("Core 0.3 authoring input must be an ordinary file inside its source root")
    current = root
    for part in path.relative_to(root).parts:
        current = current / part
        if current.is_symlink():
            raise ValueError("Core 0.3 authoring root cannot contain symbolic links")


def load_root(root: Path) -> tuple[dict, list[Path]]:
    """Validate the distinct Core 0.3 bundle root and enumerate authored concepts."""
    root = Path(root).resolve()
    directory = root / ROOT_NAME
    if directory.is_symlink() or not directory.is_dir() or not directory.resolve().is_relative_to(root):
        raise ValueError("Core 0.3 authoring root is missing or unsafe")
    index_path = directory / "index.md"
    _ordinary_inside(root, index_path)
    if not index_path.is_file():
        raise ValueError("Core 0.3 authoring root index is missing")
    index, _ = model.read_markdown(index_path)
    if index.get("okf_version") != "0.3":
        raise ValueError("Core 0.3 authoring root must declare okf_version 0.3")
    if index.get("@context") != model.CONTEXT or index.get("type") != "Knowledge Bundle":
        raise ValueError("Core 0.3 authoring root has an unsupported context or type")
    if index.get("@id") != model.BASE + "core03/catalogue":
        raise ValueError("Core 0.3 authoring root has an unexpected identity")
    conforms = index.get("dcterms:conformsTo")
    if not isinstance(conforms, dict) or conforms.get("@id") != CORE03_SPEC:
        raise ValueError("Core 0.3 authoring root must pin the reviewed Core 0.3 specification")
    if not isinstance(index.get("sources"), list) or not index["sources"]:
        raise ValueError("Core 0.3 authoring root must retain its source references")
    records = directory / "records"
    if records.is_symlink():
        raise ValueError("Core 0.3 records directory cannot be a symbolic link")
    paths = []
    if records.exists():
        if not records.is_dir() or not records.resolve().is_relative_to(directory.resolve()):
            raise ValueError("Core 0.3 records path is unsafe")
        for path in sorted(records.rglob("*.md")):
            _ordinary_inside(root, path)
            if not path.is_file() or path.name.lower() in ("index.md", "log.md"):
                raise ValueError("Core 0.3 concept inputs must be regular, non-reserved Markdown files")
            paths.append(path)
    return index, paths


def route_for_source(root: Path, path: Path) -> str:
    root, path = Path(root).resolve(), Path(path).resolve()
    legacy = root / "okf-plus/records"
    native = root / ROOT_NAME / "records"
    if path.is_relative_to(native):
        route = READER_PREFIX + path.relative_to(native).as_posix()
    elif path.is_relative_to(legacy):
        route = "records/" + path.relative_to(legacy).as_posix()
    else:
        raise ValueError("Record source is outside the supported authoring roots")
    if (not route.startswith("records/") or any(part in ("", ".", "..") for part in route.split("/"))
            or not all(part.isascii() and all(c.isalnum() or c in "._~-" for c in part) for part in route.split("/"))):
        raise ValueError("Record source path cannot form a safe Reader route")
    return route


def source_artifact_for_route(route: str) -> str:
    if not isinstance(route, str) or route.startswith("/") or ".." in route.split("/"):
        raise ValueError("Unsafe retained Reader route")
    if route.startswith(READER_PREFIX) and len(route) > len(READER_PREFIX):
        return ROOT_NAME + "/records/" + route[len(READER_PREFIX):]
    if route.startswith("records/") and not route.startswith(READER_PREFIX):
        return "okf-plus/" + route
    raise ValueError("Reader route does not map to an admitted authored source")
