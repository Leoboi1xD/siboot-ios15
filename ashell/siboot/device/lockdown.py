"""iOS 15 port: the classic lockdown route.

siboot's own route pairs the iPhone with itself (iOS 27, pairing/) and reaches
every service through the RSD tunnel (iOS 17.4+, session.py). Below iOS 17.4
neither exists: there is no RSD tunnel to open over the loopback, and the
iPhone cannot pair with itself. This module adds the route iOS 15-17.3 use
instead -- the one libimobiledevice and SideStore's minimuxer use:

* an imported *classic* lockdown pairing file, made on a computer
  (``idevice_pair`` "Lockdown", jitterbugpair, ``pymobiledevice3 lockdown
  pair``): a host certificate and key, the device and root certificates, a
  ``HostID`` and a ``SystemBUID``. Below iOS 27 the iPhone can't make this
  itself; siboot imports it (``siboot import FILE``, see main.py).
* a plain TCP connection to lockdownd itself at 10.7.0.1:62078, carried back
  to the iPhone by the same loopback (WireGuard) the RSD route uses. lockdownd
  answers there below iOS 26.4; from 26.4 on it hangs up on loopback
  connections (SideInstaller's NOTES, SideStore#1532), so this route is for
  iOS 15-17.3.
* a fresh ``StartSession`` (then, when lockdownd asks for it, a TLS session
  presenting the host certificate and key) and ``StartService`` for each
  service -- on its own lockdown connection, then a connection to the port
  lockdownd hands back -- in place of RSD's ``RSDCheckin``. A session per
  service, not one held open for the whole run, so the ~15-20 s of Apple-ID
  signing before an install can't leave a kept session stale under it.

``ClassicSession`` presents the same interface as ``session.Session``
(``connect(names)``, ``properties``, ``udid``, ``close``), so services.py,
install.py and the rest work unchanged; ``services.ServiceConn.open`` skips the
``RSDCheckin`` exchange for it (``rsd_checkin = False``). The service names the
rest of siboot passes are RSD's ``*.shim.remote`` names; here each maps back to
its classic lockdown name.

Not verified on a device (no iOS 15 hardware here): see PORTING-IOS15.md.
"""

import os
import plistlib
import socket
import ssl
import struct
import tempfile
import threading

from ..log import line as log
from ..pairing.identity import Peer
from . import session

LOCKDOWN_PORT = 62078
LABEL = "siboot"

# The two names services.py uses for the lockdown "service"; on the classic
# route GetValue is spoken to lockdownd directly, not through StartService.
LOCKDOWN_NAMES = ("com.apple.mobile.lockdown.remote.trusted",
                  "com.apple.mobile.lockdown.remote.untrusted")

# RSD service name (what the rest of siboot passes) -> classic lockdown name.
CLASSIC_NAMES = {
    "com.apple.afc.shim.remote": "com.apple.afc",
    "com.apple.mobile.installation_proxy.shim.remote": "com.apple.mobile.installation_proxy",
    "com.apple.mobile.house_arrest.shim.remote": "com.apple.mobile.house_arrest",
    "com.apple.misagent.shim.remote": "com.apple.misagent",
    "com.apple.amfi.lockdown.shim.remote": "com.apple.amfi.lockdown",
}


class ClassicError(session.OpenError):
    """A classic-route failure that isn't "not paired" or "no route"."""


def _classic_name(names):
    """The classic lockdown service name for the RSD names the rest of siboot
    passes. Falls back to stripping ``.shim.remote`` for any not listed."""
    for n in names:
        if n in CLASSIC_NAMES:
            return CLASSIC_NAMES[n]
    n = names[0]
    return n[:-len(".shim.remote")] if n.endswith(".shim.remote") else n


class _SockConn:
    """A connection with the interface services.py expects (``write_all`` /
    ``read_exact`` / ``close``), over a plain or TLS socket to the loopback.

    iOS 15 port: a traced TLS connection (``_wrap_tls`` with a label) keeps the
    TLS messages seen since its handshake in ``trace``; when it fails they go
    to the log, so it says how the device ended it (which alert, or none)."""

    def __init__(self, sock, trace=None, label=None):
        self.sock = sock
        self.trace = trace
        self.label = label

    def _note(self, what):
        if self.trace is not None:
            seen = " ".join(self.trace) or "nothing"
            # Only "<" is the iPhone. On a bare TCP close OpenSSL 3 notes its own
            # ">alert(fatal DECODE_ERROR)" (its reaction to the early end).
            if not any(t.startswith("<") for t in self.trace):
                seen += " (the iPhone sent no TLS alert: it just closed TCP)"
            log("device: %s: %s; TLS since the handshake: %s" % (self.label, what, seen))

    def write_all(self, data, timeout=120):
        self.sock.settimeout(timeout)
        try:
            self.sock.sendall(data)
        except OSError as e:
            self._note("sending failed (%s)" % e)
            raise

    def read_exact(self, n, timeout=60):
        self.sock.settimeout(timeout)
        out = bytearray()
        while len(out) < n:
            try:
                chunk = self.sock.recv(n - len(out))
            except socket.timeout as e:
                self._note("the device stopped answering")
                raise ClassicError("the device stopped answering") from e
            except OSError as e:
                self._note("reading failed (%s)" % e)
                raise
            if not chunk:
                self._note("the device closed the connection")
                raise ClassicError("the device closed the connection")
            out += chunk
        return bytes(out)

    def close(self):
        try:
            self.sock.close()
        except OSError:
            pass


def _dial(host, port):
    try:
        sock = socket.create_connection((host, port), timeout=15)
    except OSError as e:
        raise session.NoRoute(session.NO_ROUTE) from e
    sock.setsockopt(socket.IPPROTO_TCP, socket.TCP_NODELAY, 1)
    return _SockConn(sock)


def _send_plist(conn, value):
    body = plistlib.dumps(value, fmt=plistlib.FMT_XML)
    conn.write_all(struct.pack(">I", len(body)) + body)


def _recv_plist(conn, timeout=60):
    n = struct.unpack(">I", conn.read_exact(4, timeout))[0]
    if n == 0 or n > 64 << 20:
        raise ClassicError("bad lockdown plist length %d" % n)
    try:
        d = plistlib.loads(conn.read_exact(n, timeout))
    except plistlib.InvalidFileException as e:
        raise ClassicError("lockdownd sent a bad plist: %s" % e) from e
    if not isinstance(d, dict):
        raise ClassicError("lockdownd answered with a non-dictionary")
    return d


def _request(conn, value, timeout=60):
    _send_plist(conn, value)
    return _recv_plist(conn, timeout)


def _pem(data):
    """A certificate or key from the pairing file as PEM bytes. Classic files
    from idevice_pair, jitterbugpair and pymobiledevice3 store PEM already."""
    data = bytes(data)
    if b"-----BEGIN" not in data:
        raise ClassicError("the pairing file's certificates aren't in PEM form; make it with idevice_pair, "
                           "jitterbugpair or pymobiledevice3")
    return data if data.endswith(b"\n") else data + b"\n"


def _tracer(trace):
    """A TLS message callback (CPython's SSLContext._msg_callback debugging
    hook) noting each handshake message and alert, never application data:
    ">" sent, "<" received, with sizes. iOS 15 port: shows whether the device
    asked for our certificate and got it (an empty Certificate is 7 bytes),
    and what TLS said when the device dropped a service connection."""
    def callback(conn, direction, version, content_type, msg_type, data):
        try:
            kind = getattr(content_type, "name", content_type)
            if kind in ("HEADER", "INNER_CONTENT_TYPE", "APPLICATION_DATA"):
                return
            arrow = ">" if direction == "write" else "<"
            name = getattr(msg_type, "name", msg_type)
            if kind == "ALERT":
                level = {1: "warning", 2: "fatal"}.get(data[0] if data else None, "?")
                trace.append("%salert(%s %s)" % (arrow, level, name))
            elif kind == "CHANGE_CIPHER_SPEC":
                trace.append("%sCCS" % arrow)
            else:
                trace.append("%s%s(%d)" % (arrow, name, len(data)))
        except Exception:
            pass
    return callback


def _device_cert_check(tls, record):
    """Whether the certificate the device presented is the pairing file's
    DeviceCertificate. They match when the file is the record the device
    keeps for this HostID; a mismatch means the file is stale (the iPhone was
    paired again since it was made)."""
    try:
        peer = tls.getpeercert(binary_form=True)
    except (ValueError, ssl.SSLError):
        peer = None
    if not peer:
        return "no certificate"
    try:
        mine = ssl.PEM_cert_to_DER_cert(bytes(record.device_cert).decode("ascii", "replace").strip())
    except Exception:
        mine = None
    if not mine:
        return "a certificate (the pairing file has no DeviceCertificate to compare)"
    if peer == mine:
        return "the pairing file's DeviceCertificate (the file matches the iPhone's record)"
    return "a certificate that is NOT the pairing file's DeviceCertificate (the file may be stale)"


def _wrap_tls(conn, record, label=None):
    """Upgrade a lockdown connection to TLS, presenting the host certificate
    and key from the pairing file. The device verifies us against the record
    it kept at pairing; we don't verify the device (the loopback already
    reaches our own iPhone), so CERT_NONE.

    iOS 15 port: one handshake for lockdownd's session and every service, as
    the working references do it: pymobiledevice3's (Python, this same ssl
    module) cipher list "ALL:!aNULL:!eNULL" at SECLEVEL 0 and
    OP_LEGACY_SERVER_CONNECT, and idevice's SNI server name "Device". iOS 15
    is not "legacy" to idevice (only iOS < 5 is), so there's no version cap.

    With ``label`` the handshake's messages and the device's certificate are
    logged, and the connection keeps noting TLS messages for the log in case
    it fails later (``_SockConn._note``)."""
    tmp = None
    trace = [] if label else None
    try:
        fd, tmp = tempfile.mkstemp(prefix="siboot-lockdown-", suffix=".pem")
        with os.fdopen(fd, "wb") as f:
            f.write(_pem(record.host_cert))
            f.write(_pem(record.host_key))
        ctx = ssl.SSLContext(ssl.PROTOCOL_TLS_CLIENT)
        ctx.check_hostname = False
        ctx.verify_mode = ssl.CERT_NONE
        try:
            ctx.minimum_version = ssl.TLSVersion.TLSv1
        except (ValueError, AttributeError):
            pass
        for ciphers in ("ALL:!aNULL:!eNULL:@SECLEVEL=0", "ALL:!aNULL:!eNULL"):
            try:
                ctx.set_ciphers(ciphers)
                break
            except ssl.SSLError:
                pass
        ctx.options |= getattr(ssl, "OP_LEGACY_SERVER_CONNECT", 0x4)
        ctx.load_cert_chain(tmp)
        if trace is not None:
            try:
                ctx._msg_callback = _tracer(trace)
            except (AttributeError, TypeError, NotImplementedError):
                trace = None
        tls = ctx.wrap_socket(conn.sock, server_side=False, server_hostname="Device")
        if trace is not None:
            log("device: %s TLS handshake (> siboot, < iPhone): %s" % (label, " ".join(trace) or "(nothing traced)"))
            del trace[:]
        if label:
            log("device: %s presented %s" % (label, _device_cert_check(tls, record)))
        return _SockConn(tls, trace, label)
    except (ssl.SSLError, OSError) as e:
        if trace:
            log("device: %s TLS handshake failed after: %s" % (label, " ".join(trace)))
        conn.close()
        raise ClassicError("the lockdown TLS session failed: %s" % e) from e
    finally:
        if tmp:
            try:
                os.remove(tmp)
            except OSError:
                pass


class ClassicRecord:
    """A classic lockdown pairing file, made on a computer. ``classic = True``
    tells app.py to take the lockdown route (device.py). The object keeps the
    file as imported (``raw``), which is also what an installed app is handed
    below iOS 17.4 (handoff.py)."""

    classic = True

    def __init__(self, raw, host_id, system_buid, host_cert, host_key, device_cert, root_cert, escrow_bag, udid):
        self.raw = raw
        self.host_id = host_id
        self.system_buid = system_buid
        self.host_cert = host_cert
        self.host_key = host_key
        self.device_cert = device_cert
        self.root_cert = root_cert
        self.escrow_bag = escrow_bag
        self.udid = udid
        self.peer = Peer(udid=udid)

    @classmethod
    def from_bytes(cls, data):
        """A ClassicRecord, or None when ``data`` isn't a classic lockdown
        pairing file (so flow.load_record can try the RemotePairing layout)."""
        try:
            d = plistlib.loads(data)
        except Exception:
            return None
        if not isinstance(d, dict):
            return None
        host_id, host_cert, host_key = d.get("HostID"), d.get("HostCertificate"), d.get("HostPrivateKey")
        if not (isinstance(host_id, str) and host_id
                and isinstance(host_cert, (bytes, bytearray))
                and isinstance(host_key, (bytes, bytearray))):
            return None
        raw_bytes = lambda k: bytes(d[k]) if isinstance(d.get(k), (bytes, bytearray)) else b""
        system_buid = d.get("SystemBUID") if isinstance(d.get("SystemBUID"), str) else ""
        udid = d.get("UDID") if isinstance(d.get("UDID"), str) else ""
        return cls(bytes(data), host_id, system_buid, bytes(host_cert), bytes(host_key),
                   raw_bytes("DeviceCertificate"), raw_bytes("RootCertificate"), raw_bytes("EscrowBag"), udid)

    def remote_only_xml(self):
        """What an installed app is handed. Below iOS 17.4 the apps read a
        classic pairing file, so hand the imported file over as it is."""
        return self.raw

    def to_xml(self):
        return self.raw


class ClassicSession:
    """One live connection to lockdownd over the loopback, below iOS 17.4.
    Same interface as session.Session: ``connect(names)``, ``properties``,
    ``udid``, ``close``. ``rsd_checkin = False`` has services.ServiceConn.open
    skip the RSDCheckin exchange, since StartService is done here in
    ``connect``."""

    rsd_checkin = False

    def __init__(self, record):
        self.record = record
        self.properties = {}
        self.services = {}  # RSD-only service map; JIT reads it, and isn't on this route
        self.lock = threading.Lock()
        self.host = (session.override_endpoint() or (session.LOOPBACK, LOCKDOWN_PORT))[0]
        self.port = (session.override_endpoint() or (session.LOOPBACK, LOCKDOWN_PORT))[1]
        # Validate the pairing with a throwaway session, then close it. iOS 15
        # port: the reference (idevice) keeps no lockdown session open while a
        # service is used -- AfcClient::new_afc2 drops its LockdownClient as
        # soon as the service is up -- so connect() opens a fresh session per
        # service and closes it, and nothing lingers here either.
        conn = _dial(self.host, self.port)
        try:
            self._query_type(conn)
            if self._start_session(conn):
                conn = _wrap_tls(conn, record, label="lockdownd")
        except BaseException:
            conn.close()
            raise
        conn.close()
        self.udid = record.udid or self._read_udid()
        log("device: classic lockdown session up (iOS 15 route)")

    def _query_type(self, conn):
        t = _request(conn, {"Label": LABEL, "Request": "QueryType"}).get("Type")
        if t and t != "com.apple.mobile.lockdown":
            raise ClassicError("%s:%d isn't lockdownd (QueryType said %r)" % (self.host, self.port, t))

    def _start_session(self, conn):
        """StartSession with the imported record; whether lockdownd wants TLS."""
        reply = _request(conn, {"Label": LABEL, "Request": "StartSession",
                                "HostID": self.record.host_id, "SystemBUID": self.record.system_buid})
        if "Error" in reply:
            err = reply["Error"]
            if err in ("InvalidHostID", "InvalidPairRecord", "PasswordProtected",
                       "PairingProhibitedOverThisConnection"):
                raise session.NotPaired()
            raise ClassicError("StartSession refused: %r" % err)
        self.session_id = reply.get("SessionID")
        return bool(reply.get("EnableSessionSSL"))

    def _read_udid(self):
        try:
            conn = _dial(self.host, self.port)
        except session.OpenError:
            return ""
        try:
            v = _request(conn, {"Label": LABEL, "Request": "GetValue", "Key": "UniqueDeviceID"}).get("Value")
            return v if isinstance(v, str) else ""
        except (session.OpenError, OSError):
            return ""
        finally:
            conn.close()

    def connect(self, names):
        """A ready connection to a service. For lockdown GetValue (the
        LOCKDOWN names) a fresh plain connection to lockdownd, which the caller
        closes. For any other service, iOS 15 port: a fresh lockdown session
        (QueryType, StartSession, TLS), StartService, a connection to the port
        lockdownd hands back (TLS when it asks), and then the lockdown session
        is closed -- the reference (idevice ``AfcClient::new_afc2``) drops its
        LockdownClient as soon as the service is up, and the device drops the
        service if the session that started it stays open. Opening the session
        a fraction of a second before StartService also means the ~15-20 s of
        Apple-ID signing before an install can't leave a kept session stale."""
        if names and names[0] in LOCKDOWN_NAMES:
            return _dial(self.host, self.port)
        service = _classic_name(names)
        with self.lock:
            lock_conn = _dial(self.host, self.port)
            try:
                self._query_type(lock_conn)
                if self._start_session(lock_conn):
                    lock_conn = _wrap_tls(lock_conn, self.record)
                reply = _request(lock_conn, {"Label": LABEL, "Request": "StartService", "Service": service})
                if "Error" in reply:
                    raise session.OpenError("the device refused %s: %r (Developer Mode off, or an iOS the "
                                            "classic route doesn't cover?)" % (service, reply["Error"]))
                port = reply.get("Port")
                if not isinstance(port, int):
                    raise session.OpenError("lockdownd gave no port for %s" % service)
                ssl_on = bool(reply.get("EnableServiceSSL"))
                conn = _dial(self.host, port)
                svc = _wrap_tls(conn, self.record, label=service) if ssl_on else conn
            finally:
                lock_conn.close()
        log("device: %s up on port %d (service TLS %s)" % (
            service, port, "on, %s %s" % (svc.sock.version(), (svc.sock.cipher() or ("?",))[0]) if ssl_on else "off"))
        return svc

    def port(self, names):
        raise session.OpenError("this service isn't available on the iOS 15 (classic lockdown) route")

    def close(self):
        # Nothing persistent to close: each service opened its own lockdown
        # session and closed it in connect(), and the service connections are
        # closed by their callers.
        pass
