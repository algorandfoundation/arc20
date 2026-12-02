from typing import Final

# Configuration modes: the Smart ASA fields locked after creation, set for good on
# App creation. The locked `decimals` and `total` are mirrored on the Controlled ASA
CONFIG_FLEXIBLE: Final[int] = 0  # Only `default_frozen` is locked
CONFIG_FIXED_DECIMALS: Final[int] = 1  # `decimals` is locked too
CONFIG_ASA_LIKE: Final[int] = 2  # As for native ASA: only the roles are configurable

# Transfer kinds (`Arc20AssetTransferred` event)
TRANSFER_ISSUE: Final[int] = 0
TRANSFER_REGULAR: Final[int] = 1
TRANSFER_REDEEM: Final[int] = 2
TRANSFER_CLAWBACK: Final[int] = 3
