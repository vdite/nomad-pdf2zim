"""Fix nautilus 1.2.1's init.js template: title and description are pasted into
JavaScript string literals unescaped, so a quote (e.g. `Monitor 27"`) breaks the
ZIM's document list. tojson renders a properly escaped JS string instead.

Fails the Docker build if the template no longer looks as expected.
Usage: python patch_nautilus.py [path/to/init.js]   (default: the installed nautiluszim)
"""

import sys
from pathlib import Path


def patch(text: str) -> str:
    for field in ("title", "description"):
        old = f'"{{{{ {field}|safe }}}}"'
        if text.count(old) != 1:
            raise ValueError(f"expected exactly one {old} in init.js, upstream template changed?")
        text = text.replace(old, f"{{{{ {field}|tojson }}}}")
    return text


def main() -> None:
    if len(sys.argv) > 1:
        init_js = Path(sys.argv[1])
    else:
        import nautiluszim

        init_js = Path(nautiluszim.__file__).parent / "templates" / "init.js"
    try:
        init_js.write_text(patch(init_js.read_text(encoding="utf-8")), encoding="utf-8")
    except ValueError as exc:
        sys.exit(f"patch_nautilus: {exc} ({init_js})")
    print(f"patch_nautilus: patched {init_js}")


if __name__ == "__main__":
    main()
