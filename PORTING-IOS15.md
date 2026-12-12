# siboot on iOS 15 (the classic lockdown route)

A port of siboot's a-Shell engine so it runs against **iOS 15 – 17.3**, where
neither of the two things siboot normally relies on exists: the iPhone can't
pair with itself (that's an iOS 27 feature), and there's no RSD tunnel to open
over the loopback (that's iOS 17.4+).

> **Read this first — it does *not* remove the computer.**
>
> siboot's whole point is installing apps with **no PC**, and that depends on
> the iPhone pairing with itself in Settings › Developer Mode — an **iOS 27**
> feature. iOS 15 has no such thing, so **you still need a computer once** to
> make a pairing file. What this port changes is only that siboot's *install
> engine* can then run on an iOS 15 iPhone, using that imported file, instead
> of refusing to start below iOS 27.
>
> If your only goal is "get apps onto an iOS 15 iPhone," **TrollStore is the
> better tool** (one computer step, then permanent on-device installs). This
> port exists for completeness: it makes siboot itself work on iOS 15.

## What it adds

Below iOS 17.4, siboot takes the route libimobiledevice and SideStore's
minimuxer use:

- An **imported classic lockdown pairing file**, made on a computer. Below
  iOS 27 the iPhone can't make its own; you import one (`siboot import FILE`).
- A plain TCP connection to **lockdownd at `10.7.0.1:62078`**, carried back to
  the iPhone by the same loopback (WireGuard) the normal route uses. lockdownd
  answers there below iOS 26.4; from 26.4 on it hangs up on loopback
  connections, which is why this route stops at 17.3.
- **`StartSession`** (then a TLS session, presenting the host certificate/key
  from the pairing file) and **`StartService`** for each service, each on a
  fresh connection to the port lockdownd hands back — in place of the RSD
  tunnel's `RSDCheckin`.

The signing half (your Apple Account, the developer portal, codesign) is
unchanged: it talks to Apple, not to the device, so it never cared about the
iOS version.

## How it's wired in

| File | Change |
|------|--------|
| `siboot/device/lockdown.py` | **New.** `ClassicRecord` (parses a classic pairing file) and `ClassicSession` (the lockdownd-over-loopback protocol). Presents the same `connect(names)` / `properties` / `udid` / `close` interface as `device/session.py`. |
| `siboot/device/services.py` | `ServiceConn.open` skips the `RSDCheckin` exchange for a classic session (`rsd_checkin = False`). |
| `siboot/pairing/flow.py` | `load_record` recognises a classic file and falls back to `ClassicRecord`. |
| `siboot/app.py` | Routes a classic pairing file to `ClassicSession`. |
| `siboot/main.py` | `siboot import FILE` — load a computer-made pairing file. |
| `siboot/handoff.py` | Hands an installed app the classic file (not the RemotePairing marker) on this route. |
| `siboot/__init__.py` | Marks the build `2.3.0-ios15` and points updates at the private fork, so `siboot update` can't pull the official build over the port. |
| `ashell/local_install.py` | **New.** Installs from the local `bin/siboot.zip` with no download — the fork is private, so the usual `curl … \| sh` can't reach it. |
| `ashell/bin/siboot.zip` | Rebuilt from the patched source with `build.py` (which also re-stamps the SHA-256 in `install.sh`). |
| `siboot/catalog.py`, `siboot/app.py` | The **SideInstaller** button installs your own local IPA (`~/Documents/sideinstaller-ios15.ipa`), copied not downloaded, instead of FrizzleM's GitHub release. |

The RemotePairing route (iOS 27) and the RSD route (iOS 17.4+) are untouched:
which route runs is decided by the kind of pairing file, so one build serves
both.

## Installing this build

siboot's normal install is a one-line `curl … | sh` that downloads the build
from a public URL, and `build.py` has stamped this repo's `install.sh` and
`bin/siboot.zip` to match. But the fork is **private**, so a plain `curl` can't
fetch it. Two ways in:

**Local install — keeps the repo private, downloads nothing.**

1. On the iPhone, sign in to GitHub in Safari, open this repo on the
   `port/ios15` branch, and use **Code › Download ZIP** (a private repo
   downloads fine while you're signed in).
2. In the **Files** app, long-press the `.zip` and **Uncompress** it, then move
   the resulting folder into a-Shell's area (**On My iPhone › a-Shell**).
3. In a-Shell, run the local installer (adjust the path to where you put the
   folder):
   ```sh
   python3 ~/Documents/siboot-ios15-port-ios15/ashell/local_install.py
   ```
   It prints `siboot 2.3.0-ios15 is installed`. From then on, just type
   `siboot`.

**Temporarily public — simplest, but the repo is briefly public.** Make the
repo public, paste the normal install line into a-Shell, then set it private
again:
```sh
curl -fsSL https://raw.githubusercontent.com/Leoboi1xD/siboot-ios15/port/ios15/ashell/install.sh | sh
```

Either way, `siboot update` and About's Check for updates point at the private
fork, so they find nothing and leave this build in place — they never pull the
official build over the port.

## Using it on iOS 15

1. **Make a pairing file on a computer** (the one-time computer step). Plug the
   iPhone in, trust the computer, then use any of:
   - `idevice_pair` (its **Lockdown** option),
   - `jitterbugpair`, or
   - `pymobiledevice3 lockdown pair`.
   Copy the resulting `.plist` to the iPhone (AirDrop, Files, iCloud Drive…).
2. **Install a-Shell and WireGuard** (both free on the App Store) and turn on
   **Loopback** in WireGuard, as siboot's normal setup describes.
3. **Install this build** — see *Installing this build* above; the one-line
   install can't reach a private repo. Then import your file:
   ```sh
   siboot import ~/Documents/pairingfile.plist
   ```
4. **Run `siboot`**, pick an app on the Install tab, and tap **Install**. There
   is no "Start pairing" step on this route — the imported file is the pairing.

## Installing SideInstaller itself

On this port the **SideInstaller** button installs *your own* iOS 15 build, not
FrizzleM's GitHub release — its licence forbids publishing a derivative IPA, and
the official build doesn't run on iOS 15. Put your `sideinstaller-ios15` IPA at
the top of a-Shell's folder, named exactly `sideinstaller-ios15.ipa`:

    ~/Documents/sideinstaller-ios15.ipa

(in Files, *On My iPhone › a-Shell*). Then tap **SideInstaller** on the Install
tab: siboot copies that local IPA, signs it with your Apple Account and installs
it — nothing is downloaded. If the file isn't there, siboot tells you where to
put it instead of fetching the official build. SideStore, LiveContainer, Madeira
and AltStore still come from their normal sources, and the generic **Custom
.ipa** option still installs any IPA you point it at.

## What's verified, and what isn't

- **Verified here:** the pure logic — classic-file detection and parsing, the
  route split (classic file → `ClassicSession`, RemotePairing file → the normal
  `Session`), the RSD→classic service-name mapping, PEM handling, and the local
  SideInstaller catalog path (resolve, the `file://` copy, the missing-file
  message) — is unit tested (44 checks, all passing), and the whole package
  byte-compiles.
- **Not verified:** it has **never run on an iOS 15 device.** The real risks are
  all in the one path a unit test can't reach:
  1. **lockdownd's TLS session** negotiating with a-Shell's OpenSSL (old TLS,
     the device's certificate). This is the most likely thing to need
     adjusting.
  2. Whether lockdownd actually answers over the loopback on your exact build
     (it should below 26.4, but this is unconfirmed on 15.8.x here).
  3. Per-service SSL (`EnableServiceSSL`) behaving as assumed.

## Limits

- **Still needs a computer once**, for the pairing file (see the top).
- **JIT is not supported** on this route (it uses RSD/CoreDevice services that
  don't exist below iOS 17). Installing apps does not need it.
- **iOS 26.4 – 26.x is not covered:** lockdownd hangs up on loopback
  connections there, and the iPhone can't self-pair until 27.
- Self-pairing remains **iOS 27+** — nothing here changes that.

## Attribution

siboot is **by FrizzleM** (<https://github.com/FrizzleM/siboot>). This is a
personal-use derivative that adds an iOS 15 route; follow siboot's own licence,
keep this attribution, and don't redistribute built copies.
