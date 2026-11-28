"""Read privacy declarations and Mach-O code-signature entitlements without executing IPA code."""
import plistlib
import re
import struct


def unpack(fmt, data, offset):
    if offset < 0 or offset + struct.calcsize(fmt) > len(data):
        raise ValueError("Truncated Mach-O or code signature")
    return struct.unpack_from(fmt, data, offset)


def signature_entitlements(signature):
    magic, length, count = unpack(">III", signature, 0)
    if magic != 0xFADE0CC0 or length > len(signature) or 12 + count * 8 > length:
        raise ValueError("Invalid embedded code signature")
    xml = None
    der = False
    for i in range(count):
        slot, offset = unpack(">II", signature, 12 + i * 8)
        if slot not in (5, 7):
            continue
        magic, size = unpack(">II", signature, offset)
        if size < 8 or offset + size > length:
            raise ValueError("Invalid entitlements blob")
        if slot == 5 and magic == 0xFADE7171:
            xml = plistlib.loads(signature[offset + 8:offset + size])
            if not isinstance(xml, dict):
                raise ValueError("Invalid XML entitlements")
        elif slot == 7 and magic == 0xFADE7172:
            der = True
    if xml is None and der:
        raise ValueError("DER-only entitlements cannot be declared reliably")
    return set(xml or {})


def macho_entitlements(data):
    magic = data[:4]
    if magic in (b"\xca\xfe\xba\xbe", b"\xca\xfe\xba\xbf", b"\xbe\xba\xfe\xca", b"\xbf\xba\xfe\xca"):
        endian = ">" if magic[0] == 0xCA else "<"
        is64 = magic in (b"\xca\xfe\xba\xbf", b"\xbf\xba\xfe\xca")
        count, = unpack(endian + "I", data, 4)
        stride = 32 if is64 else 20
        result = set()
        for i in range(count):
            off, size = unpack(endian + ("QQ" if is64 else "II"), data, 8 + i * stride + 8)
            if size <= 0 or off + size > len(data):
                raise ValueError("Invalid Mach-O slice")
            result.update(macho_entitlements(data[off:off + size]))
        return result
    variants = {
        b"\xce\xfa\xed\xfe": ("<", 28), b"\xcf\xfa\xed\xfe": ("<", 32),
        b"\xfe\xed\xfa\xce": (">", 28), b"\xfe\xed\xfa\xcf": (">", 32),
    }
    if magic not in variants:
        raise ValueError("App executable is not a recognized Mach-O")
    endian, start = variants[magic]
    count, total = unpack(endian + "II", data, 16)
    end = start + total
    if end > len(data):
        raise ValueError("Truncated Mach-O load commands")
    result = set()
    pos = start
    for _ in range(count):
        cmd, size = unpack(endian + "II", data, pos)
        if size < 8 or pos + size > end:
            raise ValueError("Invalid Mach-O load command")
        if cmd == 0x1D:
            if size < 16:
                raise ValueError("Truncated LC_CODE_SIGNATURE")
            offset, length = unpack(endian + "II", data, pos + 8)
            if offset + length > len(data):
                raise ValueError("Truncated embedded signature")
            if length:
                result.update(signature_entitlements(data[offset:offset + length]))
        pos += size
    return result


def inspect_permissions(archive, root):
    entitlements = set()
    privacy = {}
    prefixes = [root] + sorted(n for n in archive.namelist()
                               if n.startswith(root.removesuffix("Info.plist"))
                               and re.search(r"\.(appex|app)/Info\.plist$", n) and n != root)
    for path in prefixes:
        info = plistlib.loads(archive.read(path))
        for key, value in info.items():
            if key.endswith("UsageDescription"):
                if not isinstance(value, str) or not value.strip():
                    raise ValueError("Missing usage description for " + key)
                privacy.setdefault(key, value)
        executable = info.get("CFBundleExecutable")
        if not executable or "/" in executable:
            raise ValueError("Missing or invalid CFBundleExecutable in " + path)
        entitlements.update(macho_entitlements(archive.read(path.removesuffix("Info.plist") + executable)))
    entitlements -= {"application-identifier", "com.apple.developer.team-identifier", "com.app.developer.team-identifier"}
    return {"entitlements": sorted(entitlements), "privacy": dict(sorted(privacy.items()))}


def combine_permissions(versions):
    entitlements, privacy = set(), {}
    for version in versions:
        permissions = version["_permissions"]
        entitlements.update(permissions["entitlements"])
        for key, value in permissions["privacy"].items():
            privacy.setdefault(key, value)
    return {"entitlements": sorted(entitlements), "privacy": dict(sorted(privacy.items()))}
