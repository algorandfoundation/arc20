from typing import TypeAlias

from algopy import Account, Bytes, String, Struct, UInt64, arc4

Timestamp: TypeAlias = UInt64


class AssetConfig(Struct, kw_only=True):
    """Smart ASA Configuration"""

    total: UInt64
    decimals: arc4.UInt32
    default_frozen: bool
    unit_name: String
    name: String
    url: String
    metadata_hash: Bytes
    manager_addr: Account
    reserve_addr: Account
    freeze_addr: Account
    clawback_addr: Account


# ARC-28 Events
class Arc20AssetConfigured(Struct, kw_only=True):
    """Event emitted when the Smart ASA is created or configured"""

    asset_id: UInt64
    round: UInt64
    timestamp: Timestamp
    config: AssetConfig


class Arc20AssetTransferred(Struct, kw_only=True):
    """Event emitted when the Smart ASA is transferred (regular, clawback, issue, redeem)"""

    asset_id: UInt64
    round: UInt64
    timestamp: Timestamp
    kind: arc4.UInt8
    asset_sender: Account
    asset_receiver: Account
    asset_amount: UInt64


class Arc20AssetFrozen(Struct, kw_only=True):
    """Event emitted when the Smart ASA global frozen status is set"""

    asset_id: UInt64
    round: UInt64
    timestamp: Timestamp
    asset_frozen: bool


class Arc20AccountFrozen(Struct, kw_only=True):
    """Event emitted when the Smart ASA frozen status of an account is set"""

    asset_id: UInt64
    round: UInt64
    timestamp: Timestamp
    freeze_account: Account
    asset_frozen: bool


class Arc20AssetDestroyed(Struct, kw_only=True):
    """Event emitted when the Smart ASA is destroyed"""

    asset_id: UInt64
    round: UInt64
    timestamp: Timestamp
