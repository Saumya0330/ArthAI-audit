"""Regenerate the golden Tally exports from ``tests/factories.py``.

    python tests/golden_files/_generate.py

``tests/test_adapters`` fails if the committed files drift from this generator, so edit the
factories and re-run this script instead of hand-editing the XML/JSON.
The ``expected/`` files are hand-verified and are NOT touched by this script.
"""
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent.parent))  # project root

from tests import factories  # noqa: E402


def main() -> None:
    for name, build in factories.VARIANTS.items():
        ds = build()
        (HERE / f"{name}.xml").write_bytes(factories.render_xml(ds))
        if name == "minimal_valid":
            (HERE / f"{name}.json").write_bytes(factories.render_json(ds))
        print("wrote", name)


if __name__ == "__main__":
    main()
