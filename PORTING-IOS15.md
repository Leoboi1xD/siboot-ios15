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

The RemotePairing route (iOS 27) and the RSD route (iOS 17.4+) are untouched:
which route runs is decided by the kind of pairing file, so one build serves
both.

## Using it on iOS 15

1. **Make a pairing file on a computer** (the one-time computer step). Plug the
   iPhone in, trust the computer, then use any of:
   - `idevice_pair` (its **Lockdown** option),
   - `jitterbugpair`, or
   - `pymobiledevice3 lockdown pair`.
   Copy the resulting `.plist` to the iPhone (AirDrop, Files, iCloud Drive…).
2. **Install a-Shell and WireGuard** (both free on the App Store) and turn on
   **Loopback** in WireGuard, as siboot's normal setup describes.
3. **Install siboot** with its install line, then import your file:
   ```sh
   siboot import ~/Documents/pairingfile.plist
   ```
4. **Run `siboot`**, pick an app on the Install tab, and tap **Install**. There
   is no "Start pairing" step on this route — the imported file is the pairing.

## What's verified, and what isn't

- **Verified here:** the pure logic — classic-file detection and parsing, the
  route split (classic file → `ClassicSession`, RemotePairing file → the normal
  `Session`), the RSD→classic service-name mapping, and PEM handling — is unit
  tested (31 checks, all passing), and the whole package byte-compiles.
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
