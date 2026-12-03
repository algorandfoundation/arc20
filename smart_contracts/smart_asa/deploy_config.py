# mypy: ignore-errors

import logging
from typing import Final

from algokit_utils import (
    AlgoAmount,
    AlgorandClient,
    CommonAppCallParams,
    OnSchemaBreak,
    OnUpdate,
)
from algokit_utils.config import config

import smart_contracts.enums as enums

logger = logging.getLogger(__name__)

APP_FUNDS: Final[AlgoAmount] = AlgoAmount(micro_algo=100_000)

# ==============================================================================
# ASSET CREATION PARAMETERS
# ==============================================================================

CONFIG_MODE: Final[int] = enums.CONFIG_FLEXIBLE
ASA_TOTAL: Final[int] = 420
ASA_DECIMALS: Final[int] = 1
ASA_DEFAULT_FROZEN: Final[bool] = False
ASA_UNIT_NAME: Final[str] = "ARC-20"
ASA_NAME: Final[str] = "Smart ASA"
ASA_URL_PREFIX: Final[str] = "smart-asa-app-id:"  # Followed by the Smart ASA App ID
ASA_METADATA_HASH: Final[bytes] = 32 * b"\x00"

# ==============================================================================
# SMART ASA DEPLOYMENT
# ==============================================================================


def deploy() -> None:
    from smart_contracts.artifacts.smart_asa.smart_asa_client import (
        AppCreateArgs,
        AssetCreateArgs,
        SmartAsaFactory,
        SmartAsaMethodCallCreateParams,
    )

    config.configure(debug=False)

    algorand = AlgorandClient.from_environment()
    deployer = algorand.account.from_environment("DEPLOYER")
    logger.info(f"Deployer address: {deployer.address}")

    factory = algorand.client.get_typed_app_factory(
        SmartAsaFactory,
        default_sender=deployer.address,
    )

    smart_asa_app_client, _ = factory.deploy(
        on_schema_break=OnSchemaBreak.AppendApp,
        on_update=OnUpdate.AppendApp,
        # The mode is part of the deployment identity: a new mode is a new App
        app_name=f"{factory.app_name}-config-mode-{CONFIG_MODE}",
        create_params=SmartAsaMethodCallCreateParams(
            args=AppCreateArgs(config_mode=CONFIG_MODE)
        ),
    )
    logger.info(f"Smart ASA Application ID: {smart_asa_app_client.app_id}")

    smart_asa_id = smart_asa_app_client.state.global_state.smart_asa_id

    if not smart_asa_id:
        algorand.account.ensure_funded_from_environment(
            account_to_fund=smart_asa_app_client.app_address,
            min_spending_balance=APP_FUNDS,
        )

        sp = smart_asa_app_client.algorand.client.algod.suggested_params()
        sp.flat_fee = True
        sp.fee = sp.min_fee * 2  # type: ignore

        smart_asa_id = smart_asa_app_client.send.asset_create(
            AssetCreateArgs(
                total=ASA_TOTAL,
                decimals=ASA_DECIMALS,
                default_frozen=ASA_DEFAULT_FROZEN,
                unit_name=ASA_UNIT_NAME,
                name=ASA_NAME,
                metadata_hash=ASA_METADATA_HASH,
                url=f"{ASA_URL_PREFIX}{smart_asa_app_client.app_id}",
                manager_addr=deployer.address,
                reserve_addr=deployer.address,
                clawback_addr=deployer.address,
                freeze_addr=deployer.address,
            ),
            params=CommonAppCallParams(static_fee=AlgoAmount.from_micro_algo(sp.fee)),
        ).abi_return
        logger.info(f"Smart ASA ID: {smart_asa_id}")
        logger.warning(
            "The Smart ASA App ID is declared in the Controlled ASA URL only: "
            "no ARC-3 metadata or ASA Metadata Registry record is published"
        )
