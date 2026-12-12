"""siboot for a-Shell: SideInstaller, from a terminal. It installs
SideInstaller, SideStore, LiveContainer + SideStore, Madeira, AltStore or any
IPA onto the iPhone it runs on, signed with your Apple Account, with no
computer, and has SideInstaller's tools. Python 3 as a-Shell has it, on
BariStore's a-Shell engine (MIT; THIRD_PARTY_NOTICES.md)."""

VERSION = "2.3.0-ios15"

# Where siboot is published: install.sh and `siboot update` read
# ashell/install.sh and ashell/bin/siboot.zip from this branch.
# iOS 15 port: point at the private fork so `siboot update` and About's
# Check for updates don't pull the official build over the port. The fork is
# private, so those checks simply find nothing and the port stays in place.
REPOSITORY = "Leoboi1xD/siboot-ios15"
BRANCH = "port/ios15"
