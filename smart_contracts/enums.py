from typing import Final

# Transfer kinds (`Arc20AssetTransferred` event)
TRANSFER_ISSUE: Final[int] = 0
TRANSFER_REGULAR: Final[int] = 1
TRANSFER_REDEEM: Final[int] = 2
TRANSFER_CLAWBACK: Final[int] = 3
