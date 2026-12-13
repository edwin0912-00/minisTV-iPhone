"""Honest TV model compatibility and capability evidence for tinyTV onboarding.

Separates discovered protocol evidence (DLNA AVTransport, DLNA RenderingControl,
Wake-on-LAN MAC) from family guidance and physical verification records.
Brand names alone never enable commands, and synthetic discovery/tests never
assign a ``physically_verified`` status.
"""
from __future__ import annotations

import re

CATALOG_SNAPSHOT = {
    "date": "2026-11-18",
    "region": "global",
    "note": "Synthetic discovery and tests never assign physically_verified status.",
}

STATE_DOCUMENTED = "documented"
STATE_IMPLEMENTED = "implemented"
STATE_VERIFIED = "physically_verified"
STATE_UNKNOWN = "unknown"
EVIDENCE_STATES = (STATE_DOCUMENTED, STATE_IMPLEMENTED, STATE_VERIFIED, STATE_UNKNOWN)

COMMANDS = ("discover", "pair", "play_video", "volume", "pause", "seek", "wake")

# Only explicit, model+firmware-specific physical test records belong here.
# Never generalize one verified model to an entire series.
VERIFIED_MODELS: tuple[dict, ...] = ()

FAMILIES: dict[str, dict[str, str]] = {
    "hisense_vidaa": {
        "label": "Hisense VIDAA",
        "wizard_guidance": "Локальна мережа, виявлення DLNA, окреме парування брендового пульта.",
        "promise_limit": "Сертифікат і налаштування власника не постачаються іншим людям.",
    },
    "dlna_generic": {
        "label": "DLNA (LG, Samsung, Sony та інші)",
        "wizard_guidance": "Пошук SSDP, введення адреси вручну, окреме читання AVTransport і RenderingControl.",
        "promise_limit": "Транспорт і гучність перевіряються окремо; клавіші меню та пробудження не випливають із DLNA.",
    },
    "airplay": {
        "label": "Apple TV / AirPlay",
        "wizard_guidance": "Системний вибір приймача, код тільки якщо він з'явився на ТВ.",
        "promise_limit": "Передача відео не доводить підтримки універсального пульта.",
    },
    "cast": {
        "label": "Chromecast / Google TV",
        "wizard_guidance": "Перевірка доступу до локальної мережі та ізоляції пристроїв.",
        "promise_limit": "Позначати підтриманим лише після реалізації та фізичної перевірки Cast.",
    },
    "roku": {
        "label": "Roku TV",
        "wizard_guidance": "Окрема перевірка ECP та налаштувань керування мобільними застосунками.",
        "promise_limit": "Не обіцяти адаптер до перевірки правил і пристрою.",
    },
    "unknown": {
        "label": "Невідомий ТВ",
        "wizard_guidance": "Показати знайдені функції, ручну адресу або браузерний приймач minisTV.",
        "promise_limit": "Bluetooth показувати лише для конкретного реалізованого способу парування.",
    },
}

_MAC_RE = re.compile(r"[0-9A-Fa-f]{2}([:-]?[0-9A-Fa-f]{2}){5}")


def _clean(value) -> str:
    return str(value or "").strip()


def _valid_mac(value) -> bool:
    s = _clean(value)
    return bool(s and _MAC_RE.fullmatch(s))


def classify_family(device: dict) -> str:
    """Classify a discovered device into a compatibility family without guessing brand."""
    protocols = {str(p).lower() for p in (device.get("protocols") or ())}
    manufacturer = _clean(device.get("manufacturer")).lower()
    model = _clean(device.get("model")).lower()

    if "hisense_mqtt" in protocols or "hisense" in manufacturer or "vidaa" in f"{manufacturer} {model}":
        return "hisense_vidaa"
    if "roku_ecp" in protocols or "roku" in manufacturer:
        return "roku"
    if "cast" in protocols:
        return "cast"
    if "airplay" in protocols:
        return "airplay"
    if _clean(device.get("control_url")) or _clean(device.get("rendering_url")) or "dlna" in protocols:
        return "dlna_generic"
    return "unknown"


def lookup_verified_model(
    manufacturer: str,
    model: str,
    firmware: str = "",
    verified_models: tuple[dict, ...] = VERIFIED_MODELS,
) -> dict | None:
    """Return a physical verification record only on exact model + firmware match."""
    norm_model = _clean(model).lower()
    norm_fw = _clean(firmware).lower()
    norm_mfr = _clean(manufacturer).lower()
    if not norm_model or not norm_fw:
        return None
    for rec in verified_models:
        if _clean(rec.get("model")).lower() != norm_model:
            continue
        if _clean(rec.get("firmware")).lower() != norm_fw:
            continue
        rec_mfr = _clean(rec.get("manufacturer")).lower()
        if rec_mfr and norm_mfr and rec_mfr != norm_mfr:
            continue
        return rec
    return None


def assess_device(device: dict, *, verified_models: tuple[dict, ...] = VERIFIED_MODELS) -> dict:
    """Build an honest capability and compatibility report for a discovered or saved TV."""
    device = device or {}
    manufacturer = _clean(device.get("manufacturer"))
    model = _clean(device.get("model"))
    firmware = _clean(device.get("firmware"))
    control_url = _clean(device.get("control_url"))
    rendering_url = _clean(device.get("rendering_url"))
    mac = _clean(device.get("wake_mac") or device.get("mac"))

    has_transport = bool(control_url)
    has_volume = bool(rendering_url)
    has_wake = _valid_mac(mac)
    has_discovery = bool(
        _clean(device.get("ip"))
        or _clean(device.get("description_url"))
        or has_transport
        or has_volume
        or device.get("open_ports")
        or device.get("protocols")
    )

    family = classify_family(device)
    fam = FAMILIES[family]

    commands = {
        "discover": STATE_IMPLEMENTED if has_discovery else STATE_UNKNOWN,
        "pair": STATE_DOCUMENTED if family in ("hisense_vidaa", "airplay", "cast", "roku") else STATE_UNKNOWN,
        "play_video": STATE_IMPLEMENTED if has_transport else STATE_UNKNOWN,
        "volume": STATE_IMPLEMENTED if has_volume else STATE_UNKNOWN,
        "pause": STATE_IMPLEMENTED if has_transport else STATE_UNKNOWN,
        "seek": STATE_IMPLEMENTED if has_transport else STATE_UNKNOWN,
        "wake": STATE_IMPLEMENTED if has_wake else STATE_UNKNOWN,
    }

    verified = lookup_verified_model(manufacturer, model, firmware, verified_models=verified_models)
    if verified:
        rec_cmds = verified.get("commands") or {}
        for cmd in COMMANDS:
            if rec_cmds.get(cmd) == STATE_VERIFIED:
                commands[cmd] = STATE_VERIFIED

    return {
        "family": family,
        "family_label": fam["label"],
        "manufacturer": manufacturer,
        "model": model,
        "firmware": firmware,
        "known_model": bool(model),
        "wizard_guidance": fam["wizard_guidance"],
        "promise_limit": fam["promise_limit"],
        "physically_verified": bool(verified),
        "verification_status": STATE_VERIFIED if verified else "unverified",
        "catalog_date": CATALOG_SNAPSHOT["date"],
        "evidence": {
            "dlna_transport": {
                "state": commands["play_video"],
                "available": has_transport,
                "source": "AVTransport" if has_transport else "",
            },
            "dlna_volume": {
                "state": commands["volume"],
                "available": has_volume,
                "source": "RenderingControl" if has_volume else "",
            },
            "wake": {
                "state": commands["wake"],
                "available": has_wake,
                "source": "Wake-on-LAN MAC" if has_wake else "",
            },
        },
        "commands": commands,
    }


def annotate_discovered_devices(
    devices: list[dict],
    saved_tv: dict | None = None,
    *,
    verified_models: tuple[dict, ...] = VERIFIED_MODELS,
) -> list[dict]:
    """Attach compatibility, identical-TV disambiguation, and saved-selection hints."""
    saved = saved_tv or {}
    saved_udn = _clean(saved.get("udn"))
    saved_ip = _clean(saved.get("ip"))
    saved_room = _clean(saved.get("room"))

    counts: dict[tuple[str, str], int] = {}
    for d in devices:
        sig = (_clean(d.get("name")).lower(), _clean(d.get("model")).lower())
        counts[sig] = counts.get(sig, 0) + 1

    out: list[dict] = []
    for d in devices:
        item = dict(d)
        udn = _clean(item.get("udn"))
        ip = _clean(item.get("ip"))
        sig = (_clean(item.get("name")).lower(), _clean(item.get("model")).lower())
        matched_by_udn = bool(saved_udn and udn and udn == saved_udn)
        matched_by_ip = bool(not saved_udn and saved_ip and ip and ip == saved_ip)
        is_saved = matched_by_udn or matched_by_ip
        ip_changed = bool(matched_by_udn and saved_ip and ip and ip != saved_ip)

        item["device_id"] = udn or ip
        item["needs_room_label"] = counts.get(sig, 0) > 1
        item["is_saved_selection"] = is_saved
        item["ip_changed"] = ip_changed
        if not _clean(item.get("room")) and is_saved and saved_room:
            item["room"] = saved_room
        else:
            item["room"] = _clean(item.get("room"))
        item["compatibility"] = assess_device(item, verified_models=verified_models)
        out.append(item)
    return out
