from __future__ import annotations

from .bitaxe import BitaxeDevice


class BitaxeBonanzaDevice(BitaxeDevice):
    """ESP-Miner/AxeOS profile for board 1002 and 1004 Bitaxe Bonanza devices."""

    device_label = "Bitaxe Bonanza"
    board_prefix = "1002"
    board_prefixes = ("1002", "1004")
    asic_model = "BZM"


__all__ = ["BitaxeBonanzaDevice"]
