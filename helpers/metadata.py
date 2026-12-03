# mypy: ignore-errors

from algokit_utils import (
    AlgoAmount,
    AssetConfigParams,
    CommonAppCallParams,
    SendAtomicTransactionComposerResults,
    SigningAccount,
)
from asa_metadata_registry.generated.asa_metadata_registry_client import (
    AsaMetadataRegistryComposer,
)

from smart_contracts.artifacts.arc89_smart_asa.arc89_smart_asa_client import (
    Arc89SmartAsaClient,
    Arc89SmartAsaComposer,
    AsaMetadataRegistryInitArgs,
)

_FEE_USAGE_SCALE = 1_000_000
_FEE_PROBE_TXNS = 64


def call_asa_metadata_registry(
    *,
    arc89_smart_asa_client: Arc89SmartAsaClient,
    manager: SigningAccount,
    metadata_composer: AsaMetadataRegistryComposer,
    has_mbr_payment: bool = False,
) -> SendAtomicTransactionComposerResults:
    """
    Wrap a registry group in the Smart ASA "flash" Asset Metadata Manager group.

    Build `metadata_composer` with `WriteOptions(fee_pool=0)`: the registry group is not
    valid on its own, so its fees are sized here, on the whole group.
    """
    min_fee = arc89_smart_asa_client.algorand.get_suggested_params().min_fee
    no_fee = AlgoAmount.from_micro_algo(0)
    smart_asa_id = arc89_smart_asa_client.state.global_state.smart_asa_id

    def build(fee_pool: int) -> Arc89SmartAsaComposer:
        ctrl_asa_reconfig = (
            arc89_smart_asa_client.algorand.create_transaction.asset_config(
                AssetConfigParams(
                    sender=manager.address,
                    asset_id=smart_asa_id,
                    manager=arc89_smart_asa_client.app_address,
                    reserve=arc89_smart_asa_client.app_address,
                    freeze=arc89_smart_asa_client.app_address,
                    clawback=arc89_smart_asa_client.app_address,
                    static_fee=no_fee,
                )
            )
        )
        metadata_group = metadata_composer.composer().build().atc.clone().txn_list

        composer = arc89_smart_asa_client.new_group()
        composer.asa_metadata_registry_init(
            args=AsaMetadataRegistryInitArgs(
                asset=smart_asa_id,
                calls=len(metadata_group) - int(has_mbr_payment),
                has_mbr_payment=has_mbr_payment,
            ),
            params=CommonAppCallParams(
                sender=manager.address,
                signer=manager.signer,
                static_fee=AlgoAmount.from_micro_algo(fee_pool),
            ),
        )
        for m in metadata_group:
            composer.add_transaction(m.txn, m.signer)
        composer.add_transaction(ctrl_asa_reconfig, manager.signer)
        return composer

    # Fee pool from simulate `group-usage` (millionths of the min fee), as the SDK does
    probe = build(_FEE_PROBE_TXNS * min_fee)
    response = probe.simulate(
        allow_unnamed_resources=True, skip_signatures=True
    ).simulate_response
    usage = response["txn-groups"][0]["group-usage"]
    return build(-(-min_fee * usage // _FEE_USAGE_SCALE)).send()
