"""Frozen-exe entry point.

PyInstaller runs the entry script as ``__main__`` with no parent package, so the
package's own ``webcast/main.py`` cannot be the entry point (its relative imports
would fail). This thin launcher lives outside the package and imports it
absolutely, which also makes PyInstaller collect ``webcast`` as a proper package.

Running from source still works via ``python -m webcast.main``.
"""

from webcast.main import main

if __name__ == "__main__":
    main()
