#!/usr/bin/env python3
"""Install siboot from the build in this checkout, downloading nothing.

The iOS 15 port lives in a private repo, so the normal install line -- which
fetches ashell/bin/siboot.zip from a public URL (raw.githubusercontent.com /
jsDelivr) -- can't reach it. This installs straight from the local
ashell/bin/siboot.zip instead.

In a-Shell, from the extracted repo (adjust the path to where you put it):

    python3 ashell/local_install.py

It puts the build in Documents/.siboot/app, writes the `siboot` command to
Documents/bin (where a-Shell finds commands), and prints the version. After
that, just type:

    siboot

`siboot update` and About's Check for updates point at the private fork, so
they find nothing and leave the port in place. To move to a new build, run
this script again from an updated checkout.
"""

import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))


def main():
    zip_path = sys.argv[1] if len(sys.argv) > 1 else os.path.join(HERE, "bin", "siboot.zip")
    zip_path = os.path.abspath(zip_path)
    if not os.path.isfile(zip_path):
        sys.exit("no build at %s -- pass the path to siboot.zip" % zip_path)
    # Import siboot from the build itself (same as install.sh's check.py).
    sys.path.insert(0, zip_path)
    try:
        from siboot import update
    except ImportError as e:
        sys.exit("that build doesn't import (%s) -- run this inside a-Shell." % e)
    sha = update.sha256_of(zip_path)
    version = update.place(zip_path, sha)
    print("siboot %s is installed. Now type:  siboot" % version)


if __name__ == "__main__":
    main()
